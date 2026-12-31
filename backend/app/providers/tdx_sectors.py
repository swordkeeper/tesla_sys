"""本机通达信行情会话与板块操作。仅确认移除时调用 TQ 单只写入接口。"""

import importlib.util
import re
from contextlib import contextmanager, suppress
from pathlib import Path
from time import sleep

from app.providers.tdx_indices import IndexReader
from app.providers.tdx_quotes import QuoteCache, read_quotes
from app.schemas.sector import WATCHLIST_CODE, IndexSnapshot, Sector, SectorMember, SectorQuotes


class SectorUnavailable(RuntimeError):
    """可向本机用户展示的连接提示。"""


class SectorConflict(ValueError):
    """网页快照与通达信不一致或无法唯一定位目标。"""


def _load_client(root: Path):
    plugin = root / "PYPlugins"
    sdk = plugin / "sys" / "tqcenter.py"
    if not sdk.is_file() or not (plugin / "TPythClient.dll").is_file():
        raise SectorUnavailable("未找到通达信 TQ 组件，请检查 backend/.env 中的 TESLA_TDX_DIR。")
    spec = importlib.util.spec_from_file_location("tesla_tqcenter", sdk)
    if not spec or not spec.loader:
        raise SectorUnavailable("无法读取通达信 TQ 组件。")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.tq


def _extended_members(raw: bytes, members: list[SectorMember], root: Path) -> None:
    """TQ 可能略过 74#TSLA 等跨市场行。只补缺项，未知市场保留通达信原始标识。"""
    if b"#" not in raw:
        return
    names = {}
    source = root / "T0002" / "hq_cache" / "tdxmgag.cfg"
    if source.is_file():
        for line in source.read_text(encoding="gb18030", errors="replace").splitlines():
            fields = line.split("|")
            if len(fields) >= 2 and fields[0]:
                names[fields[0] + ".US"] = fields[1]
    suffixes = {"0": "SZ", "1": "SH", "2": "BJ", "74": "US", "31": "HK", "27": "HI"}
    existing = {m.symbol for m in members}
    lines = raw.decode("gb18030", errors="replace").splitlines()
    for pos, line in enumerate(filter(None, map(str.strip, lines))):
        market, separator, code = line.partition("#")
        if not separator or not code or not market.isdigit():
            continue
        symbol = code + "." + suffixes[market] if market in suffixes else line
        # 同一跨市场代码在文件中可能是 12#NK0Y，TQ 则提供带名称的 NK0Y.OT。
        if market not in suffixes and code + ".OT" in existing:
            continue
        if symbol not in existing and line not in existing:
            members.insert(pos, SectorMember(symbol=symbol, name=names.get(symbol, "")))
            existing.add(symbol)


def _three_minute_speed(root: Path) -> bool:
    # TQ 的 Zangsu 随本机涨速周期变化。只核对精确的 ZFPeriod，绝不写回客户端设置。
    try:
        with (root / "T0002" / "user.ini").open("rb") as config:
            for line in config:
                key, _, value = line.partition(b"=")
                if key.strip().lower() == b"zfperiod":
                    return value.strip() == b"3"
    except OSError:
        pass
    return False


class TdxSectorProvider:
    def __init__(self, root: Path | None):
        self.root = root
        self._client = None
        self._limit_cache = {}
        self._quotes = QuoteCache()
        self._indices = IndexReader()

    def close(self):
        client, self._client = self._client, None
        if client is not None:
            with suppress(Exception, SystemExit):
                client.close()

    @contextmanager
    def _session(self):
        if not self.root:
            raise SectorUnavailable("请在 backend/.env 中配置 TESLA_TDX_DIR，重启项目后重试。")
        try:
            if self._client is None:
                self._client = _load_client(self.root)
                self._client.initialize(__file__)
            yield self._client
        except SectorConflict:
            raise
        except (Exception, SystemExit) as exc:
            # 本机 TQ 对 ErrorId=20 会主动抛出 SystemExit，不能让它终止后端。
            self.close()
            self._limit_cache.clear()
            self._quotes = QuoteCache()
            self._indices = IndexReader()
            if isinstance(exc, SectorUnavailable):
                raise
            raise SectorUnavailable("无法同步，请确认通达信已启动、已登录，且 TQ 接口可用。") from exc

    def quotes(self, symbols: list[str], *, include_speed: bool = True,
               include_intraday: bool = False, shared: bool = False, force: bool = False) -> SectorQuotes:
        with self._session() as client:
            speed_3m = include_speed and _three_minute_speed(self.root)
            return read_quotes(client, symbols, self._limit_cache, speed_3m=speed_3m,
                               include_intraday=include_intraday, shared=self._quotes if shared else None, force=force)

    def indices(self, *, force=False) -> IndexSnapshot:
        with self._session() as client:
            return self._indices.read(client, force=force)

    def read(self, *, previous: list[Sector] | None = None) -> list[Sector]:
        """每次刷新完整读取自定义目录及成员，快照由服务层保存。"""
        with self._session():
            return self._read_sectors(self.root)

    def _members(self, code: str, path: Path) -> tuple[list[SectorMember], set[str]]:
        records = self._client.get_stock_list_in_sector(code, block_type=1, list_type=1)
        if not isinstance(records, list):
            raise SectorUnavailable("通达信未能读取板块成员，请稍后刷新。")
        members = [SectorMember(symbol=item["Code"], name=item.get("Name") or "") for item in records]
        native = {m.symbol for m in members}
        if path.is_file():
            raw = path.read_bytes()
            # 未读到普通成分时不能仅靠补齐跨市场行就认定刷新成功。
            if not members and any(
                line.strip() and not re.fullmatch(rb"\d+#.+", line.strip()) for line in raw.splitlines()
            ):
                raise SectorUnavailable("通达信未能读全板块成员，请稍后刷新。")
            _extended_members(raw, members, self.root)
        return members, native

    def remove_stock(self, board: Sector, symbol: str) -> Sector:
        """锁内核实目标，只发一次删除。TQ 返回值不能单独证明客户端已更新。"""
        code = board.code
        if not re.fullmatch(r"[\w-]+", code) or not re.fullmatch(
            r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(SH|SZ|BJ|HK|HI|US)", symbol
        ):
            raise SectorConflict("无法唯一识别板块或股票，请在通达信中处理。")
        with self._session() as client:
            boards = self._catalog(self.root / "T0002" / "blocknew")
            matches = [b for b in boards if b["Code"].casefold() == code.casefold()]
            if code == WATCHLIST_CODE and not matches:
                matches = [{"Code": WATCHLIST_CODE, "Name": "自选股"}]
            if len(matches) != 1 or matches[0]["Code"] != code or matches[0]["Name"] != board.name:
                raise SectorConflict("通达信板块已变化或代码有歧义，请先刷新。")
            path = self.root / "T0002" / "blocknew" / (code + ".blk")
            before, native = self._members(code, path)
            symbols = [m.symbol for m in before]
            if symbols != [m.symbol for m in board.members] or len(set(symbols)) != len(symbols):
                raise SectorConflict("通达信名单与页面不一致或有重复，请先刷新。")
            if symbol not in native:
                raise SectorConflict("通达信接口未能确认该成员，请在通达信中处理。")
            expected = [s for s in symbols if s != symbol]
            if not expected and (not path.is_file() or not path.read_bytes().strip()):
                raise SectorUnavailable("无法核实清空后的名单，请在通达信中移除最后一只股票。")
            try:
                client.del_user_block(block_code=code, stock_list=[symbol], show=False, block_bond=0)
            except (Exception, SystemExit):
                # 接口可能在客户端写入后断开。只回读核实，绝不自动重试写入。
                pass
            for delay in (0, 0.12, 0.35):
                if delay:
                    sleep(delay)
                try:
                    after, remaining = self._members(code, path)
                except SectorUnavailable:
                    continue
                if [m.symbol for m in after] == expected and remaining == native - {symbol}:
                    # SDK 失败时也可能返回 []，去掉最后一只还要确认本机文件为空。
                    if expected or (path.is_file() and not path.read_bytes().strip()):
                        return Sector(code=code, name=board.name, members=after)
            raise SectorUnavailable("未能核实通达信删除结果，请刷新并检查原板块，勿重复提交。")

    def _catalog(self, directory: Path) -> list[dict]:
        boards = self._client.get_user_sector()
        # TQ 连接失败也可能返回 []，只在本机目录文件确实为空时接受空目录。
        catalog = directory / "blocknew.cfg"
        if not isinstance(boards, list) or (
            not boards and (not catalog.is_file() or catalog.stat().st_size)
        ):
            raise SectorUnavailable("未能读取自定义板块，请检查通达信登录状态。")
        return boards

    def _read_sectors(self, root: Path) -> list[Sector]:
        directory = root / "T0002" / "blocknew"
        boards = self._catalog(directory)
        # TQ 通常不把内置自选股列入自定义目录。单独读取一次，保留客户端的成员顺序。
        boards = [{"Code": WATCHLIST_CODE, "Name": "自选股"}] + [
            board for board in boards if board["Code"].upper() != WATCHLIST_CODE
        ]
        result = []
        seen = set()
        for board in boards:
            code = board["Code"]
            if code in seen or not re.fullmatch(r"[\w-]+", code):
                raise SectorUnavailable("通达信返回了不支持的板块代码。")
            seen.add(code)
            members, _ = self._members(code, directory / (code + ".blk"))
            result.append(Sector(code=code, name=board["Name"], members=members))
        return result
