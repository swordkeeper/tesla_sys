"""只读连接本机通达信。目录来自 TQ 的用户板块接口，绝不枚举目录里的孤立文件。"""

import importlib.util
import re
from contextlib import contextmanager, suppress
from pathlib import Path

from app.providers.tdx_quotes import read_quotes
from app.schemas.sector import Sector, SectorMember, SectorQuotes


class SectorUnavailable(RuntimeError):
    """可向本机用户展示的连接提示。"""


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

    @contextmanager
    def _session(self):
        if not self.root:
            raise SectorUnavailable("请在 backend/.env 中配置 TESLA_TDX_DIR，重启项目后重试。")
        try:
            if self._client is None:
                self._client = _load_client(self.root)
                self._client.initialize(__file__)
            yield self._client
        except (Exception, SystemExit) as exc:
            # 本机 TQ 对 ErrorId=20 会主动抛出 SystemExit，不能让它终止后端。
            client, self._client = self._client, None
            self._limit_cache.clear()
            if client is not None:
                with suppress(Exception, SystemExit):
                    client.close()
            if isinstance(exc, SectorUnavailable):
                raise
            raise SectorUnavailable("无法同步，请确认通达信已启动、已登录，且 TQ 接口可用。") from exc

    def quotes(self, symbols: list[str], *, include_speed: bool = True,
               include_intraday: bool = False) -> SectorQuotes:
        with self._session() as client:
            speed_3m = include_speed and _three_minute_speed(self.root)
            return read_quotes(client, symbols, self._limit_cache, speed_3m=speed_3m,
                               include_intraday=include_intraday)

    def read(self) -> list[Sector]:
        """每次刷新完整读取自定义目录及成员，快照由服务层保存。"""
        with self._session():
            return self._read_sectors(self.root)

    def _read_sectors(self, root: Path) -> list[Sector]:
        directory = root / "T0002" / "blocknew"
        boards = self._client.get_user_sector()
        # TQ 连接失败也可能返回 []，只在本机目录文件确实为空时接受空目录。
        catalog = directory / "blocknew.cfg"
        if not isinstance(boards, list) or (
            not boards and (not catalog.is_file() or catalog.stat().st_size)
        ):
            raise SectorUnavailable("未能读取自定义板块，请检查通达信登录状态。")

        result = []
        seen = set()
        for board in boards:
            code = board["Code"]
            if code in seen or not re.fullmatch(r"[\w-]+", code):
                raise SectorUnavailable("通达信返回了不支持的板块代码。")
            seen.add(code)
            records = self._client.get_stock_list_in_sector(code, block_type=1, list_type=1)
            if not isinstance(records, list):
                raise SectorUnavailable("通达信未能读取板块成员，请稍后刷新。")
            members = [SectorMember(symbol=item["Code"], name=item.get("Name") or "") for item in records]
            path = directory / (code + ".blk")
            if path.is_file():
                raw = path.read_bytes()
                # 未读到普通成分时不能仅靠补齐跨市场行就认定刷新成功。
                if not members and any(
                    line.strip() and not re.fullmatch(rb"\d+#.+", line.strip()) for line in raw.splitlines()
                ):
                    raise SectorUnavailable("通达信未能读全板块成员，请稍后刷新。")
                _extended_members(raw, members, root)
            result.append(Sector(code=code, name=board["Name"], members=members))
        return result
