"""从本机 TQ 读取板块成员涨跌幅、3 分钟涨速和日内走势，独立于自定义板块快照。"""

from dataclasses import dataclass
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


def _batch_rows(client, method, symbols, **options):
    """None 表示旧版 SDK 没有此方法，空字典表示本次批量查询未取得数据。"""
    if not symbols:
        return {}
    if method not in dir(client) or not callable(getattr(client, method)):
        return None
    try:
        result = getattr(client, method)(stock_list=symbols, **options)
    except (AttributeError, RuntimeError, OSError, ValueError, TypeError):
        return {}
    if not isinstance(result, dict):
        return {}
    return {s: row for s in symbols if isinstance(row := result.get(s), dict) and row}


def _fill_rows(client, method, symbols, fields, records, *, required=()):
    # 旧版 SDK 保留逐只读取。新版整批失败不逐只重试，部分成功时每批最多补查 3 只。
    if records is None:
        records = {}
        missing = symbols
    elif not records:
        return {}
    else:
        missing = [s for s in symbols if s not in records or any(k not in records[s] for k in required)][:3]
    failures = 0
    for symbol in missing:
        try:
            row = getattr(client, method)(symbol, fields)
        except (AttributeError, RuntimeError, OSError, ValueError, TypeError):
            row = None
        if not isinstance(row, dict) or not row:
            failures += 1
            if failures >= 5:
                break
            continue
        failures = 0
        records[symbol] = {**row, **records.get(symbol, {})}
    return records


def _auction_price(snapshot, clock):
    def best(key):
        levels = snapshot.get(key)
        return _valid_price(levels[0]) if isinstance(levels, (list, tuple)) and levels else None

    bid, ask = best("Buyp"), best("Sellp")
    matched = bid if bid and bid == ask else None
    current = _valid_price(snapshot.get("Now"))
    if clock >= time(9, 25):
        return current or _valid_price(snapshot.get("Open")) or matched
    return matched or current


def _snapshots(client, symbols, quotes, closes=None, *, batch=False, speeds=None, opens=None, auction_at=None):
    if closes is not None:
        symbols = [s for s in symbols if s in closes]
    fields = ["Now", "LastClose", "Zangsu"]
    if opens is not None and speeds is not None:
        fields.append("Open")  # 可选字段，不因缺少开盘价而补查
    required = ["LastClose"] if closes is not None else ["Now", "LastClose"]
    if speeds is not None:
        required.append("Zangsu")
    if auction_at:
        fields.extend(["Buyp", "Sellp"])
        if "Open" not in fields:
            fields.append("Open")
        records = _batch_rows(client, "get_market_snapshot_batch", symbols, field_list=fields)
    elif batch and speeds is None:
        records = _batch_rows(client, "get_pricevol", symbols)
    else:
        records = _batch_rows(client, "get_market_snapshot_batch", symbols, field_list=fields)
    records = _fill_rows(client, "get_market_snapshot", symbols, fields, records, required=required)
    if batch and speeds is not None and not auction_at:
        # 快照缺失时，境内可再用一次批量价量补报价。该接口不能提供原生涨速。
        price_fields = ("LastClose",) if closes is not None else ("Now", "LastClose")
        missing = [s for s in symbols if s not in records
                   or any(_valid_price(records[s].get(key)) is None for key in price_fields)]
        if missing:
            for symbol, row in (_batch_rows(client, "get_pricevol", missing) or {}).items():
                snapshot = records.get(symbol, {}).copy()
                for key in price_fields:
                    if _valid_price(snapshot.get(key)) is None:
                        snapshot[key] = row.get(key)
                records[symbol] = snapshot
    prices = {}
    previous = {}
    for symbol in symbols:
        snapshot = records.get(symbol)
        if not snapshot:
            continue
        price = snapshot.get("Now") if closes is None else closes[symbol]
        if auction_at:
            price = _auction_price(snapshot, auction_at)
        pct = _change(price, snapshot.get("LastClose"))
        if pct is not None:
            quotes[symbol] = pct
            prices[symbol] = price
            previous[symbol] = snapshot["LastClose"]
            if speeds is not None:
                _read_speed(snapshot, speeds, symbol)
                if opens is not None and (opening := _valid_price(snapshot.get("Open"))) is not None:
                    opens[symbol] = opening
    return prices, previous


@dataclass(slots=True)
class _DailyLimit:
    day: str
    upper: float | None
    lower: float | None
    retry_at: datetime | None = None


def _limits(client, day, prices, quotes, cache, now, *, fetch=True):
    """只缓存当日限价。每次重新对比成交价，开板后立即撤掉标记。"""
    missing = []
    if fetch:
        for s in prices:
            item = cache.get(s)
            if quotes.get(s) and (not item or item.day != day or (item.retry_at and now >= item.retry_at)):
                missing.append(s)
    if missing:
        fields = ["HqDate", "ZTPrice", "DTPrice"]
        records = _batch_rows(client, "get_more_info_batch", missing, field_list=fields)
        rows = _fill_rows(client, "get_more_info", missing, fields, records)
        for symbol in missing:
            info = rows.get(symbol, {})
            if str(info.get("HqDate")) != day:
                info = {}
            upper, lower = _valid_price(info.get("ZTPrice")), _valid_price(info.get("DTPrice"))
            # 缺日期、日期不符或没有可用限价时不作推断，一分钟后再查。换日立即失效。
            retry = None if upper or lower else now + timedelta(minutes=1)
            cache[symbol] = _DailyLimit(day, upper, lower, retry)
    limits = {}
    for symbol, price in prices.items():
        item = cache.get(symbol)
        if not quotes.get(symbol) or not item or item.day != day:
            continue
        try:
            rising = quotes[symbol] > 0
            boundary = item.upper if rising else item.lower
            if boundary is not None and abs(Decimal(str(price)) - Decimal(str(boundary))) <= _PRICE_EPSILON:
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


def _intraday(client, symbols, day, now, *, end_time=None):
    """TQ 的分钟线标注结束时刻。第 0 点为今开，其余点按交易分钟定位，午休不占宽度。"""
    if not symbols:
        return {}
    try:
        bars = client.get_market_data(
            field_list=["Open", "Close"], stock_list=symbols, period="1m", count=240, fill_data=False,
            **({"end_time": end_time} if end_time else {}),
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


@dataclass(slots=True)
class _Quote:
    at: datetime
    wait: int
    change: float | None
    limit: int | None
    speed_requested: bool
    speed: float | None
    price: float | None
    previous: float | None
    opening: float | None


class QuoteCache:
    """同一 TQ 会话下按代码共享短期行情。由服务层串行访问，不在后台轮询。"""

    def __init__(self, interval=1):
        self.interval = interval
        self.prices: dict[str, _Quote] = {}
        self.days: list[str] = []
        self.calendar_at: datetime | None = None
        self.minute: datetime | None = None
        self.lines: dict[str, list | None] = {}

    def calendar(self, client, now):
        at = self.calendar_at
        if at is None or at.date() != now.date() or not 0 <= (now - at).total_seconds() < 300:
            start = (now - timedelta(days=30)).strftime("%Y%m%d")
            today = now.strftime("%Y%m%d")
            days = client.get_trading_calendar("SH", start, today) or []
            self.days = sorted({d for d in days if isinstance(d, str) and start <= d <= today})
            self.calendar_at = now if self.days else None
        return self.days

    def lookup(self, code, now, speed, chart):
        item = self.prices.get(code)
        if not item or (speed and not item.speed_requested) or (chart and code not in self.lines and self.interval == 1):
            return None
        age = (now - item.at).total_seconds()
        # 在同一刷新周期中复用，不越过开盘、午休和收盘边界。
        ttl = min(120, item.wait) if item.wait else self.interval
        if not 0 <= age < ttl or now.date() != item.at.date():
            return None
        # 开盘前最后不足一秒的等待会被取整到一秒，不能跨过开盘边界。
        if now.minute != item.at.minute and (item.wait == 1 or self.interval == 1 or
                (now.hour, now.minute) in {(9, 15), (9, 25), (9, 30), (11, 30), (13, 0), (15, 0), (16, 0)}):
            return None
        return item


def _domestic(client, symbols, now, quotes, limits, cache, speeds, shared, opens):
    today = now.strftime("%Y%m%d")
    days = shared.calendar(client, now)
    if not days:
        raise RuntimeError("未取得交易日历")
    trading = bool(days and days[-1] == today and now.weekday() < 5)
    wait = _next_session(now, [(time(9, 15), time(11, 30)), (time(13), time(15))], trading)
    if trading and time(9, 15) <= now.time() < time(9, 30):
        prices, previous = _snapshots(client, symbols, quotes, batch=True, speeds=speeds,
                                      opens=opens, auction_at=now.time())
        # 通达信行业与全 A 指数竞价时可能只发布原生涨幅，不能用它反推点位。
        sectors = [s for s in symbols if s.startswith("88") and s.endswith(".SH") and s not in quotes]
        for s, row in (_batch_rows(client, "get_pricevol", sectors) or {}).items():
            try:
                change = float(row["Zaf"])
            except (KeyError, ValueError, TypeError):
                continue
            if isfinite(change):
                quotes[s] = change
        limits.update(_limits(client, today, prices, quotes, cache, now))
        return 0, None, prices, previous
    if trading and time(9, 30) <= now.time() < time(15):
        # 午间休市也取上午的最新价，下午开盘再更新。
        prices, previous = _snapshots(client, symbols, quotes, batch=True, speeds=speeds, opens=opens)
        limits.update(_limits(client, today, prices, quotes, cache, now))
        return wait, today, prices, previous

    preopen = trading and now.time() < time(9, 30)
    if preopen:
        # 开盘前快照昨收可能已切日，改用前两个交易日的前复权日线。
        days = days[:-1]
    if not days or (preopen and len(days) < 2):
        return wait, None, {}, {}
    options = dict(count=2, end_time=days[-1] + "235959", dividend_type="front") if preopen else dict(count=1)
    data = client.get_market_data(
        field_list=["Close"], stock_list=symbols, period="1d", fill_data=False, **options
    )
    frame = data.get("Close") if isinstance(data, dict) else None
    if frame is None or frame.empty:
        return wait, None, {}, {}
    # 使用行情自身日期，拒绝用停牌前、尚未更新或补齐的旧价冒充收盘。
    rows = {stamp.strftime("%Y%m%d"): row for stamp, row in frame.iterrows()}
    closes = rows.get(days[-1])
    if closes is None:
        return wait, None, {}, {}
    if preopen:
        prior = rows.get(days[-2])
        prices = {}
        previous = {}
        if prior is not None:
            for symbol in symbols:
                pct = _change(closes.get(symbol), prior.get(symbol))
                if pct is not None:
                    quotes[symbol] = pct
                    prices[symbol] = closes.get(symbol)
                    previous[symbol] = prior.get(symbol)
    else:
        prices, previous = _snapshots(client, symbols, quotes, closes.dropna(), batch=True, speeds=speeds)
    # 盘前的实时接口可能已切换到今天。前一日只复用此前已核实的限价。
    limits.update(_limits(client, days[-1], prices, quotes, cache, now, fetch=not preopen))
    return wait, days[-1], prices, previous


def read_quotes(client, symbols: list[str], limit_cache: dict | None = None,
                *, speed_3m: bool = True, include_intraday: bool = False,
                shared: QuoteCache | None = None, force: bool = False) -> SectorQuotes:
    now = market_now()
    shared = shared or QuoteCache()
    minute = now.replace(second=0, microsecond=0)
    if minute != shared.minute:
        shared.minute = minute
        shared.lines.clear()
    quotes = {}
    prices = {}
    previous = {}
    opens = {}
    limits = {}
    speeds = {} if speed_3m else None
    intraday = {}
    waits = []
    codes = []
    markets = {("CN" if s.endswith((".SH", ".SZ", ".BJ")) else "HK" if s.endswith((".HK", ".HI"))
                else "US") for s in symbols}
    updated = now
    today = now.strftime("%Y%m%d")
    needs_chart = include_intraday and not (
        time(9, 15) <= now.time() < time(9, 30) and shared.days and shared.days[-1] == today
    )
    for s in dict.fromkeys(symbols):
        if "#" in s:
            continue
        item = shared.lookup(s, now, speed_3m, needs_chart) if not force and len(markets) == 1 else None
        if item is None:
            codes.append(s)
            continue
        waits.append(max(1, item.wait - int((now - item.at).total_seconds())) if item.wait else 0)
        if item.change is None:
            continue
        updated = min(updated, item.at)
        quotes[s] = item.change
        if item.price is not None and item.previous is not None:
            prices[s] = item.price
            previous[s] = item.previous
        if item.opening is not None:
            opens[s] = item.opening
        if item.limit is not None:
            limits[s] = item.limit
        if speeds is not None and item.speed is not None:
            speeds[s] = item.speed
        if include_intraday and shared.lines.get(s):
            intraday[s] = shared.lines[s]
    domestic = [s for s in codes if s.endswith((".SH", ".SZ", ".BJ"))]
    if domestic:
        try:
            wait, day, current, prior = _domestic(
                client, domestic, now, quotes, limits, limit_cache if limit_cache is not None else {}, speeds, shared,
                opens,
            )
            waits.append(wait)
            # 与涨跌幅共用同一对原始价格。限价比较完成后才转为接口返回的浮点数。
            for symbol, value in current.items():
                price = _valid_price(value)
                reference = _valid_price(prior[symbol])
                if price is not None and reference is not None:
                    prices[symbol] = price
                    previous[symbol] = reference
            if include_intraday and day:
                missing = [s for s in domestic if s in quotes and s not in shared.lines]
                end = day + "235959" if day < now.strftime("%Y%m%d") else None
                lines = _intraday(client, missing, day, now, end_time=end)
                shared.lines.update((s, lines.get(s)) for s in missing)
                intraday.update((s, shared.lines[s]) for s in domestic if s in quotes and shared.lines.get(s))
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
    auction = ("CN" in markets and wait == 0 and time(9, 15) <= now.time() < time(9, 30)
               and bool(shared.days) and shared.days[-1] == now.strftime("%Y%m%d"))
    # 混合市场的休市时间不同。仅复用交易时段一致的批次，避免跨市场沿用错误时钟。
    if wait is not None and len(markets) == 1:
        for s in codes:
            if s in quotes:
                shared.prices[s] = _Quote(now, wait, quotes[s], limits.get(s), speed_3m,
                                          speeds.get(s) if speeds is not None else None,
                                          prices.get(s), previous.get(s), opens.get(s))
            elif shared.interval > 1:
                # 无有效报价的标的也计入本轮，避免其他标签页持续补查。
                shared.prices[s] = _Quote(now, wait, None, None, speed_3m, None, None, None, None)
    return SectorQuotes(
        quotes=quotes, prices=prices, previous=previous, opens=opens, speed_3m=speeds or {},
        intraday=intraday, limits=limits, updated_at=updated if quotes else None,
        # 盘中整批空结果交给调用方退避，不能表示为一次成功的实时更新。
        auction=auction, live=wait == 0 and (bool(quotes) or auction), next_refresh_in=wait or None,
    )
