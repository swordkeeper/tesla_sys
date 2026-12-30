"""板块内容取自通达信，展示顺序单独保存在本机。报价不改动两者。"""

from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock

from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.providers.tdx_sectors import SectorUnavailable, TdxSectorProvider
from app.schemas.sector import SectorOrder, SectorQuotes, SectorSnapshot


def _save(path: Path, data: SectorSnapshot | SectorOrder) -> None:
    # 临时文件和目标在同一目录。只在写入和关闭都成功后替换上次数据。
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = NamedTemporaryFile(dir=path.parent, prefix="tdx_sectors_", delete=False)
    pending = Path(tmp.name)
    try:
        with tmp:
            tmp.write(data.model_dump_json().encode("utf-8"))
        pending.replace(path)
    finally:
        pending.unlink(missing_ok=True)


def _ordered(snapshot: SectorSnapshot, order: SectorOrder) -> SectorSnapshot:
    # 只从本次有效目录取值。已删除的代码自然消失，新板块按来源顺序追加。
    remaining = {board.code: board for board in snapshot.sectors}
    pinned = set(order.pinned)
    rows = [remaining.pop(code) for code in order.codes if code in remaining]
    pinned_count = sum(row.code in pinned for row in rows)
    rows.extend(remaining.values())
    return snapshot.model_copy(update={
        "sectors": rows, "pinned_count": pinned_count, "locked": order.locked,
    })


class SectorService:
    def __init__(self, settings: Settings | None = None):
        settings = settings or get_settings()
        self._provider = TdxSectorProvider(settings.tdx_dir)
        self._client_lock = Lock()
        self._state_lock = Lock()
        self._path = settings.data_dir / "tdx_sectors.json"
        self._order_path = settings.data_dir / "tdx_sector_order.json"
        try:
            self._order = SectorOrder.model_validate_json(self._order_path.read_bytes())
        except (OSError, ValidationError):
            self._order = SectorOrder(codes=[])
        try:
            snapshot = SectorSnapshot.model_validate_json(self._path.read_bytes())
            self._snapshot = _ordered(snapshot, self._order)
        except (OSError, ValidationError):
            self._snapshot = None

    def cached(self) -> SectorSnapshot | None:
        return self._snapshot

    def refresh(self) -> SectorSnapshot:
        previous = self._snapshot
        if not self._client_lock.acquire(timeout=10):
            raise SectorUnavailable("通达信正在读取板块，请稍后再试。")
        try:
            # 服务器启动与多个标签页同时刷新时，共用已经完成的那次读取。
            latest = self._snapshot
            if latest and (not previous or latest.updated_at != previous.updated_at):
                return latest
            sectors = self._provider.read()
            source = SectorSnapshot(updated_at=datetime.now(timezone.utc), sectors=sectors)
            with self._state_lock:
                current = _ordered(source, self._order)
                codes = [board.code for board in current.sectors]
                order = SectorOrder(codes=codes, pinned=codes[:current.pinned_count], locked=current.locked)
                try:
                    _save(self._path, source)
                    if order != self._order or (latest and not latest.saved) or not self._order_path.exists():
                        _save(self._order_path, order)
                except OSError:
                    current.saved = False
                self._order = order
                self._snapshot = current
                return current
        finally:
            self._client_lock.release()

    def reorder(self, order: SectorOrder) -> SectorSnapshot:
        with self._state_lock:
            current = self._snapshot
            if current is None or len(order.codes) != len(current.sectors) or (
                set(order.codes) != {board.code for board in current.sectors}
            ):
                raise ValueError("板块目录已变化，请刷新后重新排序。")
            if order.pinned != order.codes[:len(order.pinned)]:
                raise ValueError("置顶板块必须按当前顺序连续排在目录最前面。")
            if current.locked:
                codes = [board.code for board in current.sectors]
                if (order.locked or "locked" not in order.model_fields_set or
                        order.codes != codes or order.pinned != codes[:current.pinned_count]):
                    raise ValueError("板块顺序已锁定，请先解锁再调整。")
            # 写入成功后才改变内存中的顺序。此处绝不修改内容快照及其时间。
            _save(self._order_path, order)
            self._order = order.model_copy(deep=True)
            self._snapshot = _ordered(current, self._order)
            return self._snapshot

    def quotes(self, symbols: list[str], *, include_speed: bool = True,
               include_intraday: bool = False) -> SectorQuotes:
        snapshot = self._snapshot
        allowed = {m.symbol for b in snapshot.sectors for m in b.members} if snapshot else set()
        requested = [s for s in dict.fromkeys(symbols) if s in allowed]
        if not requested:
            return SectorQuotes(quotes={}, updated_at=None, live=False)
        if not self._client_lock.acquire(timeout=5):
            raise SectorUnavailable("通达信正忙，请稍后重试。")
        try:
            return self._provider.quotes(requested, include_speed=include_speed, include_intraday=include_intraday)
        finally:
            self._client_lock.release()
