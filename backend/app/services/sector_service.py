"""板块内容取自通达信，展示顺序单独保存在本机。报价不改动两者。"""

import re
from datetime import datetime, timezone
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from time import monotonic

from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.providers.tdx_independent import IndependentProvider, MarketPaused
from app.providers.tdx_sectors import SectorUnavailable
from app.schemas.sector import (
    WATCHLIST_CODE, IndexSnapshot, OverviewStock, Sector, SectorOrder, SectorQuotes, SectorSnapshot,
)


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
    # 旧快照没有自选股时先保留空入口，首次成功读取后用通达信的名单替换。
    fixed = remaining.pop(WATCHLIST_CODE, None) or Sector(code=WATCHLIST_CODE, name="自选股", members=[])
    pinned = set(order.pinned)
    rows = [remaining.pop(code) for code in order.codes if code in remaining]
    pinned_count = 1 + sum(row.code in pinned for row in rows)
    rows.extend(remaining.values())
    return snapshot.model_copy(update={
        "sectors": [fixed, *rows], "pinned_count": pinned_count, "locked": order.locked,
    })


class SectorService:
    def __init__(self, settings: Settings | None = None):
        settings = settings or get_settings()
        self._provider = IndependentProvider(settings.tdx_dir, data_dir=settings.data_dir)
        self._client_lock = Lock()
        self._state_lock = Lock()
        self._last_sync = -float("inf")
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

    def close(self):
        with self._client_lock:
            self._provider.close()

    def remove_stock(self, block_code: str, symbol: str, *, block_name: str | None = None) -> SectorSnapshot:
        if not self._client_lock.acquire(timeout=5):
            raise SectorUnavailable("通达信正忙，未提交删除。")
        try:
            snapshot = self._snapshot
            matches = [b for b in snapshot.sectors if b.code == block_code] if snapshot else []
            if (len(matches) != 1 or (block_name is not None and matches[0].name != block_name)
                    or sum(m.symbol == symbol for m in matches[0].members) != 1):
                raise ValueError("股票或板块已变化，请刷新后重新选择。")
            self._last_sync = -float("inf")
            replacement = self._provider.remove_stock(matches[0], symbol)
            with self._state_lock:
                # 等待客户端回读期间可能发生本机排序，保留最新顺序和锁定状态。
                current = self._snapshot
                updated = current.model_copy(update={
                    "updated_at": datetime.now(timezone.utc),
                    "sectors": [replacement if b.code == block_code else b for b in current.sectors],
                })
                try:
                    _save(self._path, updated)
                except OSError:
                    # 通达信已经生效。即使本机快照保存失败也不能再次发送删除。
                    updated.saved = False
                self._snapshot = updated
                return updated
        finally:
            self._client_lock.release()

    def refresh(self, *, automatic: bool = False) -> SectorSnapshot:
        previous = self._snapshot
        if not self._client_lock.acquire(timeout=10):
            raise SectorUnavailable("通达信正在读取板块，请稍后再试。")
        try:
            # 服务器启动与多个标签页同时刷新时，共用已经完成的那次读取。
            latest = self._snapshot
            if latest and (not previous or latest.updated_at != previous.updated_at):
                return latest
            # 合并启动和标签切换引起的重复全目录读取。手动刷新始终直接核对。
            if automatic and latest and latest.saved and monotonic() - self._last_sync < 30:
                return latest
            sectors = self._provider.read(previous=latest.sectors if latest else [])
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
                self._last_sync = monotonic()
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
            if not order.pinned or order.pinned[0] != WATCHLIST_CODE:
                raise ValueError("自选股必须固定在第一位。")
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

    def indices(self, *, force=False) -> IndexSnapshot:
        # 多个标签页共用行情缓存，避免并行重复读取。
        if not self._client_lock.acquire(timeout=12):
            raise SectorUnavailable("通达信正忙，请稍后重试。")
        try:
            return self._provider.indices(force=force)
        finally:
            self._client_lock.release()

    def overview_stocks(self, *, force=False) -> list[OverviewStock]:
        snapshot = self.cached() or self.refresh(automatic=True)
        # 排除指数、基金、可转债等，仅统计板块中有实际报价的沪深北 A 股。
        pool = {}
        for board in snapshot.sectors:
            for m in board.members:
                if re.fullmatch(r"(?:6\d{5}\.SH|(?:00|30)\d{4}\.SZ|[489]\d{5}\.BJ)", m.symbol):
                    pool.setdefault(m.symbol, m.name)
        symbols = list(pool)
        rows = []
        local_cache = False
        for start in range(0, len(symbols), 400):
            batch = symbols[start:start + 400]
            result = self.quotes(batch, include_speed=False, shared=True, force=force)
            local_cache = result.local_cache
            if not result.quotes and not local_cache:
                raise SectorUnavailable("未能取得通达信个股报价。")
            rows.extend(
                OverviewStock(symbol=s, name=pool[s], price=result.prices[s],
                              previous=result.previous[s], change_pct=result.quotes[s],
                              as_of=result.as_of.get(s))
                for s in batch if s in result.quotes and s in result.prices and s in result.previous
            )
        if symbols and not rows and not local_cache:
            raise SectorUnavailable("未能取得完整的通达信个股报价。")
        return rows

    def quotes(self, symbols: list[str], *, include_speed: bool = True,
               include_intraday: bool = False, shared: bool = False, force: bool = False) -> SectorQuotes:
        if not self._client_lock.acquire(timeout=12):
            raise SectorUnavailable("通达信正忙，请稍后重试。")
        try:
            # 排队期间目录可能改变，实际读取前再次按最新名单过滤。
            snapshot = self._snapshot
            allowed = {m.symbol for b in snapshot.sectors for m in b.members} if snapshot else set()
            requested = [s for s in dict.fromkeys(symbols) if s in allowed]
            if not requested:
                return SectorQuotes(quotes={}, updated_at=None, live=False)
            return self._provider.quotes(requested, include_speed=include_speed,
                                         include_intraday=include_intraday, shared=shared, force=force)
        finally:
            self._client_lock.release()
