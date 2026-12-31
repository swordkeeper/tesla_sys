"""只读通达信的本机板块文件，不初始化 TQ 或请求客户端。"""

import re
from pathlib import Path

from app.providers.tdx_sectors import SectorUnavailable
from app.schemas.sector import WATCHLIST_CODE, Sector, SectorMember

_MARKETS = {"0": "SZ", "1": "SH", "2": "BJ", "74": "US", "31": "HK", "27": "HI"}


def _field(raw: bytes) -> str:
    return raw.partition(b"\0")[0].decode("gb18030").strip()


def _catalog(raw: bytes):
    # blocknew.cfg 每条 120 字节，两个定长字符串后面是板块属性。
    if len(raw) % 120:
        raise SectorUnavailable("本机板块目录不完整，请稍后重试。")
    seen = set()
    yield WATCHLIST_CODE, "自选股"
    for pos in range(0, len(raw), 120):
        name = _field(raw[pos:pos + 50])
        code = _field(raw[pos + 50:pos + 100])
        if not name or not re.fullmatch(r"[\w-]+", code) or code.casefold() in seen:
            raise SectorUnavailable("本机板块目录存在无效或重复的板块代码。")
        seen.add(code.casefold())
        if code.upper() != WATCHLIST_CODE:
            yield code, name


def _symbol(line: str, known: set[str]) -> str:
    if re.fullmatch(r"[012][0-9]{6}", line):
        return line[1:] + "." + _MARKETS[line[0]]
    match = re.fullmatch(r"([0-9]+)#([^\s#\x00]+)", line)
    if not match:
        raise SectorUnavailable("本机板块成员格式异常，请稍后重试。")
    market, code = match.groups()
    if market in _MARKETS:
        return code + "." + _MARKETS[market]
    # 部分合约在旧 TQ 快照中记为 .OT，无法确认的市场保留文件中的标识。
    return code + ".OT" if code + ".OT" in known else line


def _fill_names(folder: Path, missing: set[str], names: dict[str, str]) -> None:
    # 名称缓存可缺省。只在有新成员时读取对应市场，不扫描其他板块或载入客户端。
    for suffix in ("SH", "SZ", "BJ"):
        wanted = {s[:-3].encode("ascii"): s for s in missing if re.fullmatch(r"[0-9]{6}\." + suffix, s)}
        if not wanted:
            continue
        try:
            raw = (folder / (suffix.lower() + "s.tnf")).read_bytes()
        except OSError:
            continue
        # 本机 .tnf 为 50 字节头、360 字节记录。未知版本不猜测名称。
        if (len(raw) - 50) % 360:
            continue
        for pos in range(50, len(raw), 360):
            symbol = wanted.get(raw[pos:pos + 6])
            if symbol:
                try:
                    names[symbol] = _field(raw[pos + 31:pos + 76])
                except UnicodeError:
                    continue
    if any(s.endswith(".US") for s in missing):
        try:
            lines = (folder / "tdxmgag.cfg").read_text(encoding="gb18030", errors="replace").splitlines()
        except OSError:
            return
        for line in lines:
            fields = line.split("|")
            if len(fields) >= 2 and fields[0] + ".US" in missing:
                names[fields[0] + ".US"] = fields[1]


def read_local_sectors(root: Path, previous: list[Sector]) -> list[Sector]:
    """按本机目录和成员顺序构造完整快照，任何必需文件读取失败则交由调用方保留旧快照。"""
    if not root:
        raise SectorUnavailable("未配置通达信安装目录。")
    folder = root / "T0002" / "blocknew"
    catalog = folder / "blocknew.cfg"
    names = {m.symbol: m.name for board in previous for m in board.members if m.name}
    known = {m.symbol for board in previous for m in board.members}
    rows = []
    try:
        raw = catalog.read_bytes()
        for code, name in _catalog(raw):
            lines = (folder / (code + ".blk")).read_text(encoding="gb18030").splitlines()
            symbols = [_symbol(line.strip(), known) for line in lines if line.strip()]
            rows.append((code, name, symbols))
        if catalog.read_bytes() != raw:
            raise SectorUnavailable("读取期间通达信板块目录已变化，请稍后重试。")
    except (OSError, UnicodeError) as exc:
        raise SectorUnavailable("无法完整读取通达信本机板块文件，请稍后重试。") from exc
    missing = {s for _, _, symbols in rows for s in symbols if s not in names}
    if missing:
        _fill_names(folder.parent / "hq_cache", missing, names)
    return [
        Sector(code=code, name=name, members=[SectorMember(symbol=s, name=names.get(s, "")) for s in symbols])
        for code, name, symbols in rows
    ]
