"""被动读取通达信已经写到磁盘的行情，不连接客户端或触发下载。"""

import re
import struct
from datetime import datetime, timedelta
from functools import lru_cache
from math import isfinite
from pathlib import Path

_MINUTES = (*range(570, 690), *range(780, 900))
_SERIES_SIZE = 240 * 26


def _digits(symbol):
    # 本机日线整数单位按品种不同。仅采用已与分钟线核对过的股票、指数和 ETF。
    if re.fullmatch(r"(?:(?:51|56|58)\d{4}\.SH|15\d{4}\.SZ)", symbol):
        return 3
    if re.fullmatch(r"(?:(?:6\d{5}|000\d{3}|88\d{4}|999999)\.SH|(?:00|30|39)\d{4}\.SZ|[489]\d{5}\.BJ)", symbol):
        return 2
    return None


def _symbols(symbols):
    for symbol in dict.fromkeys(symbols):
        if re.fullmatch(r"[0-9]{6}\.(SH|SZ|BJ)", symbol):
            # 本机上证指数在两个位置都有名称，分时通常落在 999999。
            codes = ("999999", "000001") if symbol == "000001.SH" else (symbol[:6],)
            yield symbol, symbol[-2:].lower(), codes


@lru_cache(maxsize=6)
def _positions(path: Path, size: int, mtime_ns: int, today: int) -> dict[str, int]:
    # 以名称文件的时间、大小为缓存键。只读本机已核实的 50 字节头 + 360 字节记录。
    raw = path.read_bytes()
    if len(raw) != size or path.stat().st_mtime_ns != mtime_ns or struct.unpack_from("<I", raw, 42)[0] != today:
        return {}
    return {
        raw[pos:pos + 6].decode("ascii"): (pos - 50) // 360
        for pos in range(50, size, 360) if raw[pos:pos + 6].isdigit() and raw[pos + 6] == 0
    }


def _series(raw, offset, cutoff, digits):
    line = [None] * 241
    # TFZ 标的是分钟起点。09:30 这条到 09:31 方可用，不是独立开盘价。
    for slot, expected in enumerate(_MINUTES, 1):
        minute, price = struct.unpack_from("<Hf", raw, offset + (slot - 1) * 26)
        if not isfinite(price) or price <= 0:
            continue
        # 没有逐股日期。若出现未来分钟的价格，不能证明该记录属于今天。
        if minute != expected or minute > cutoff:
            return None
        if minute < cutoff:
            value = round(price, digits) if digits is not None else price
            if value > 0:
                line[slot] = value
    return line if any(line) else None


def read_minutes(root: Path, symbols: list[str], now: datetime) -> dict[str, list[float | None]]:
    """仅读取当日 TFZ 中已经结束的分钟，缺失的证券和分钟不补值。"""
    if not root or now.weekday() >= 5 or (now.hour, now.minute) < (9, 31):
        return {}
    folder = root / "T0002" / "hq_cache"
    requests = {}
    for symbol, market, codes in _symbols(symbols):
        requests.setdefault(market, []).append((symbol, codes))
    result = {}
    for market, items in requests.items():
        tnf = folder / (market + "s.tnf")
        tfz = folder / (market + ".tfz")
        try:
            index = tnf.stat()
            data = tfz.stat()
            written = datetime.fromtimestamp(data.st_mtime, now.tzinfo)
            if (written.date() != now.date() or written > now
                    or datetime.fromtimestamp(index.st_mtime, now.tzinfo).date() != now.date()
                    or index.st_mtime_ns > data.st_mtime_ns or index.st_size <= 50 or (index.st_size - 50) % 360):
                continue
            # 每只股票对应 1 字节存在标志和 4 字节小端偏移，随后为定长分钟序列。
            start = (index.st_size - 50) // 360 * 5
            if data.st_size <= start or (data.st_size - start) % _SERIES_SIZE:
                continue
            positions = _positions(tnf, index.st_size, index.st_mtime_ns, int(now.strftime("%Y%m%d")))
            if not positions:
                continue
            raw = tfz.read_bytes()
            if (len(raw) != data.st_size or tfz.stat().st_mtime_ns != data.st_mtime_ns
                    or tnf.stat().st_mtime_ns != index.st_mtime_ns):
                continue
        except OSError:
            continue
        cutoff = written.hour * 60 + written.minute
        for symbol, codes in items:
            for code in codes:
                pos = positions.get(code)
                if pos is None:
                    continue
                flag, offset = struct.unpack_from("<BI", raw, pos * 5)
                if (flag != 1 or offset < start or (offset - start) % _SERIES_SIZE
                        or offset + _SERIES_SIZE > len(raw)):
                    continue
                line = _series(raw, offset, cutoff, _digits(symbol))
                if line:
                    result[symbol] = line
                    break
    return result


def _auction_sample(path: Path, digits: int, now: datetime) -> tuple[float, datetime] | None:
    # 本机 AUC2 为 4 字节日期和 16 字节一条的竞价记录，时间精度为秒。
    meta = path.stat()
    written = datetime.fromtimestamp(meta.st_mtime, now.tzinfo)
    if (written.date() != now.date() or written > now or not 4 < meta.st_size <= 4 + 600 * 16
            or (meta.st_size - 4) % 16):
        return None
    raw = path.read_bytes()
    if (len(raw) != meta.st_size or path.stat().st_mtime_ns != meta.st_mtime_ns
            or struct.unpack_from("<I", raw)[0] != int(now.strftime("%Y%m%d"))):
        return None
    last = None
    for minute, price, quantity, _, flag, second in struct.iter_unpack("<HfiiBB", raw[4:]):
        # 只认本机有数量的竞价参考价，不用零数量的指数记录或竞价结束后的未知格式。
        if (not 555 <= minute < 565 or second >= 60 or flag != 8 or quantity <= 0
                or not isfinite(price) or price <= 0):
            return None
        stamp = now.replace(hour=9, minute=minute % 60, second=second, microsecond=0)
        if stamp > written or (last and stamp <= last[1]):
            return None
        value = round(price, digits)
        if value <= 0:
            return None
        last = value, stamp
    return last


def read_auction(root: Path, symbols: list[str], now: datetime) -> dict[str, tuple[float, datetime]]:
    """09:15 至 09:30 前返回最后可核实的竞价参考价及其原始时刻，不能当作开盘成交价。"""
    if not root or now.weekday() >= 5 or not (9, 15) <= (now.hour, now.minute) < (9, 30):
        return {}
    folder = root / "T0002" / "zst_cache"
    wanted = set(symbols)
    try:
        paths = list(folder.glob("*.auc2"))
    except OSError:
        return {}
    result = {}
    for path in paths:
        match = re.fullmatch(r"(sh|sz|bj)([0-9]{6})", path.stem.lower())
        if not match:
            continue
        symbol = match[2] + "." + match[1].upper()
        if symbol not in wanted:
            continue
        digits = _digits(symbol)
        if digits is None:
            continue
        try:
            sample = _auction_sample(path, digits, now)
        except OSError:
            continue
        if sample:
            result[symbol] = sample
    return result


def read_previous(root: Path, symbols: list[str], now: datetime) -> dict[str, float]:
    """只取可确认的前一工作日收盘价。遇休假日或停牌缺行，不退回更早的记录。"""
    if not root:
        return {}
    prior = now.date() - timedelta(days=1)
    while prior.weekday() >= 5:
        prior -= timedelta(days=1)
    target = int(prior.strftime("%Y%m%d"))
    today = int(now.strftime("%Y%m%d"))
    result = {}
    for symbol, market, codes in _symbols(symbols):
        digits = _digits(symbol)
        if digits is None:
            continue
        scale = 10 ** digits
        for code in codes:
            path = root / "vipdoc" / market / "lday" / (market + code + ".day")
            try:
                with path.open("rb") as source:
                    size = source.seek(0, 2)
                    if size < 32 or size % 32:
                        continue
                    source.seek(max(0, size - 64))
                    tail = source.read()
            except OSError:
                continue
            if len(tail) != min(64, size):
                continue
            stamp, close = struct.unpack_from("<I12xi", tail, len(tail) - 32)
            if stamp == today and len(tail) == 64:
                stamp, close = struct.unpack_from("<I12xi", tail)
            if stamp == target and close > 0:
                result[symbol] = close / scale
                break
    return result
