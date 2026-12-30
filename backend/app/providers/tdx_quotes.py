"""从本机 TQ 读取板块成员涨跌幅、3 分钟涨速和日内走势，独立于自定义板块快照。"""

from datetime import datetime, time, timedelta, timezone
from decimal import Decimal, DecimalException, ROUND_HALF_UP
from math import isfinite
from zoneinfo import ZoneInfo

from app.schemas.sector import SectorQuotes

# 只消除日线浮点数转换的尾差，不能把差一档的报价视作封板。单位为元。
_PRICE_EPSILON = Decimal("0.000001")


def market_now() -> datetime:
    return datetime.now(timezone(timedelta(hours=8)))


def _change(price, reference) -> float | None:
    try:
        price, reference = Decimal(str(price)), Decimal(str(reference))
        if not price.is_finite() or not reference.is_finite() or price <= 0 or reference <= 0:
            return None
        pct = (price - reference) * 100 / reference
        return float(pct.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))
    except DecimalException:
        return None


def _next_session(now: datetime, sessions, trading_day: bool = True) -> int:
    """交易时段返回 0，午休等待下午开盘，休市后于下一工作日再次核对日历。"""
    if trading_day and now.weekday() < 5:
        for start, end in sessions:
            if now.time() < start:
                opening = datetime.combine(now.date(), start, now.tzinfo)
                return max(1, int((opening - now).total_seconds()))
            if now.time() < end:
                return 0
    day = now.date() + timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    opening = datetime.combine(day, sessions[0][0], now.tzinfo)
    return int(opening.timestamp() - now.timestamp())


def _read_speed(snapshot, speeds, symbol):
    # Zangsu 已经是通达信显示的百分数。零有效，缺失和非法值均不视作平盘。
    try:
        speed = float(snapshot["Zangsu"])
    except (KeyError, TypeError, ValueError, OverflowError):
        return
    if isfinite(speed):
        speeds[symbol] = speed


def _snapshots(client, symbols, quotes, closes=None, *, batch=False, speeds=None):
    # 批量价量没有 Zangsu。开启三分钟涨速时，一次快照同时读取现价、昨收和涨速。
    records = {}
    if batch and speeds is None:
        try:
            result = client.get_pricevol(stock_list=symbols)
            if isinstance(result, dict):
                records = result
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError):
            pass
    prices = {}
    failures = 0
    for symbol in symbols:
        if closes is not None and symbol not in closes:
            continue
        snapshot = records.get(symbol)
        if not snapshot and failures < 5:
            try:
                snapshot = client.get_market_snapshot(symbol, ["Now", "LastClose", "Zangsu"])
            except Exception:
                snapshot = None
        if not snapshot or not isinstance(snapshot, dict):
            # 断开后 SDK 可能连续返回空字典，每次均有超时成本。
            failures += 1
            continue
        failures = 0
        price = snapshot.get("Now") if closes is None else closes[symbol]
        pct = _change(price, snapshot.get("LastClose"))
        if pct is not None:
            quotes[symbol] = pct
            prices[symbol] = price
            if speeds is not None:
                _read_speed(snapshot, speeds, symbol)
    return prices


def _limits(client, day, prices, quotes, cache):
    """只缓存当日限价。每次重新对比成交价，开板后立即撤掉标记。"""
    limits = {}
    for symbol, price in prices.items():
        if symbol not in quotes or not quotes[symbol]:
            continue
        try:
            if symbol not in cache or cache[symbol][0] != day:
                info = client.get_more_info(symbol, ["HqDate", "ZTPrice", "DTPrice"])
                if not isinstance(info, dict) or str(info.get("HqDate")) != day:
                    continue
                cache[symbol] = (day, info.get("ZTPrice"), info.get("DTPrice"))
            _, upper, lower = cache[symbol]
            rising = quotes[symbol] > 0
            boundary = Decimal(str(upper if rising else lower))
            if boundary.is_finite() and boundary > 0 and abs(Decimal(str(price)) - boundary) <= _PRICE_EPSILON:
                limits[symbol] = 1 if rising else -1
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError, DecimalException):
            # 缺限价时仍保留正常涨跌幅，不能按固定百分比推断涨跌停。
            continue
    return limits


def _valid_price(value):
    try:
        price = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return price if isfinite(price) and price > 0 else None


def _intraday(client, symbols, day, now):
    """TQ 的分钟线标注结束时刻。第 0 点为今开，其余点按交易分钟定位，午休不占宽度。"""
    if not symbols:
        return {}
    try:
        bars = client.get_market_data(
            field_list=["Open", "Close"], stock_list=symbols, period="1m", count=240, fill_data=False,
        )
        frame = bars.get("Close") if isinstance(bars, dict) else None
        if frame is None or frame.empty:
            return {}
        slots = {}
        opening = {}
        for i, stamp in enumerate(frame.index):
            if stamp.strftime("%Y%m%d") != day or stamp.replace(tzinfo=None) > now.replace(tzinfo=None):
                continue
            minute = stamp.hour * 60 + stamp.minute
            if 570 < minute <= 690:  # 09:31 至 11:30
                slots[minute - 570] = i
                if minute == 571 and bars.get("Open") is not None and stamp in bars["Open"].index:
                    opening = bars["Open"].loc[stamp]
            elif 780 < minute <= 900:  # 13:01 至 15:00
                slots[120 + minute - 780] = i
        result = {}
        for symbol in symbols:
            if symbol not in frame:
                continue
            closes = frame[symbol].tolist()
            values = [None] * 241
            values[0] = _valid_price(opening.get(symbol))
            for slot, i in slots.items():
                values[slot] = _valid_price(closes[i])
            if any(values):
                result[symbol] = values
        return result
    except (RuntimeError, OSError, ValueError, TypeError, KeyError, IndexError, AttributeError):
        # 分钟线缺失或读取失败时，涨跌幅、涨速和封板提示仍可正常显示。
        return {}


def _domestic(client, symbols, now, quotes, limits, cache, speeds):
    today = now.strftime("%Y%m%d")
    start = (now - timedelta(days=30)).strftime("%Y%m%d")
    calendar = client.get_trading_calendar("SH", start, today) or []
    days = sorted({d for d in calendar if isinstance(d, str) and d <= today})
    trading = bool(days and days[-1] == today and now.weekday() < 5)
    wait = _next_session(now, [(time(9, 30), time(11, 30)), (time(13), time(15))], trading)
    if trading and time(9, 30) <= now.time() < time(15):
        # 午间休市也取上午的最新价，下午开盘再更新。
        prices = _snapshots(client, symbols, quotes, batch=True, speeds=speeds)
        limits.update(_limits(client, today, prices, quotes, cache))
        return wait, today

    preopen = trading and now.time() < time(9, 30)
    if preopen:
        # 开盘前快照昨收可能已切日，改用前两个交易日的前复权日线。
        days.pop()
    if not days or (preopen and len(days) < 2):
        return wait, None
    options = dict(count=2, end_time=days[-1] + "235959", dividend_type="front") if preopen else dict(count=1)
    data = client.get_market_data(
        field_list=["Close"], stock_list=symbols, period="1d", fill_data=False, **options
    )
    frame = data.get("Close") if isinstance(data, dict) else None
    if frame is None or frame.empty:
        return wait, None
    # 使用行情自身日期，拒绝用停牌前、尚未更新或补齐的旧价冒充收盘。
    rows = {stamp.strftime("%Y%m%d"): row for stamp, row in frame.iterrows()}
    closes = rows.get(days[-1])
    if closes is None:
        return wait, None
    if preopen:
        previous = rows.get(days[-2])
        prices = {}
        if previous is not None:
            for symbol in symbols:
                pct = _change(closes.get(symbol), previous.get(symbol))
                if pct is not None:
                    quotes[symbol] = pct
                    prices[symbol] = closes.get(symbol)
    else:
        prices = _snapshots(client, symbols, quotes, closes.dropna(), batch=True, speeds=speeds)
    limits.update(_limits(client, days[-1], prices, quotes, cache))
    return wait, days[-1]


def read_quotes(client, symbols: list[str], limit_cache: dict | None = None,
                *, speed_3m: bool = True, include_intraday: bool = False) -> SectorQuotes:
    now = market_now()
    quotes = {}
    limits = {}
    speeds = {} if speed_3m else None
    intraday = {}
    waits = []
    codes = [s for s in dict.fromkeys(symbols) if "#" not in s]
    domestic = [s for s in codes if s.endswith((".SH", ".SZ", ".BJ"))]
    if domestic:
        try:
            wait, day = _domestic(client, domestic, now, quotes, limits,
                                  limit_cache if limit_cache is not None else {}, speeds)
            waits.append(wait)
            if include_intraday and day:
                intraday = _intraday(client, [s for s in domestic if s in quotes], day, now)
        except (RuntimeError, OSError, ValueError, TypeError):
            # 一个市场缺交易日历或日线时，其他市场仍可按快照展示。
            pass
    hk = [s for s in codes if s.endswith((".HK", ".HI"))]
    if hk:
        _snapshots(client, hk, quotes, speeds=speeds)
        waits.append(_next_session(now, [(time(9, 30), time(12)), (time(13), time(16))]))
    us = [s for s in codes if s.endswith(".US")]
    if us:
        _snapshots(client, us, quotes, speeds=speeds)
        local = now.astimezone(ZoneInfo("America/New_York"))
        waits.append(_next_session(local, [(time(9, 30), time(16))]))
    wait = min(waits, default=None)
    return SectorQuotes(
        quotes=quotes, speed_3m=speeds or {}, intraday=intraday, limits=limits, updated_at=now if quotes else None,
        live=wait == 0, next_refresh_in=wait or None,
    )
