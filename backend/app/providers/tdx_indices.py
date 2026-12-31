"""五个主要指数共用通达信批量快照、交易日历及按分钟读取的分时线。"""

from datetime import date, datetime, time, timedelta
from math import ceil, isfinite

from app.providers.tdx_quotes import _batch_rows, _change, _intraday, _next_session, _valid_price, market_now
from app.schemas.sector import IndexQuote, IndexSnapshot

_INDICES = {
    "880008.SH": "全A等权",
    "000001.SH": "上证指数",
    "399001.SZ": "深证成指",
    "399006.SZ": "创业板指",
    "000688.SH": "科创50",
}
_SESSIONS = [(time(9, 15), time(11, 30)), (time(13), time(15))]


def _last_bar(day: str, now: datetime) -> tuple[int, datetime]:
    """取已结束的交易分钟。午休和 13:00 对应第 120 点，已收盘日对应第 240 点。"""
    opening = datetime.combine(date.fromisoformat(day), time(9, 30), now.tzinfo)
    elapsed = max(0, (now - opening) // timedelta(minutes=1))
    slot = min(120, elapsed) + min(120, max(0, elapsed - 210))
    return slot, opening + timedelta(minutes=slot + (90 if slot > 120 else 0))


def _auction_change(client, symbol: str) -> float | None:
    # 全A等权可能先发布竞价涨跌幅，稍后才有点位。直接取原生百分数，不反推点位。
    rows = _batch_rows(client, "get_pricevol", [symbol]) or {}
    try:
        value = float(rows.get(symbol, {}).get("Zaf"))
    except (ValueError, TypeError, OverflowError):
        return None
    return value if isfinite(value) else None


def _daily(client, day: str, previous: str | None) -> dict:
    # 盘前快照的昨收可能已切日。只认指定交易日的日线，并严格核对前一交易日。
    fields = {"Open": "Open", "Close": "Now", "High": "Max", "Low": "Min"}
    data = client.get_market_data(
        field_list=list(fields), stock_list=list(_INDICES), period="1d", count=2,
        end_time=day + "235959", fill_data=False,
    )
    rows = {symbol: {} for symbol in _INDICES}
    for field, key in fields.items():
        frame = data.get(field) if isinstance(data, dict) else None
        if frame is None:
            continue
        for stamp, row in frame.iterrows():
            label = stamp.strftime("%Y%m%d")
            if label == day:
                target = key
            elif label == previous and field == "Close":
                target = "LastClose"
            else:
                continue
            for symbol in _INDICES:
                rows[symbol][target] = row.get(symbol)
    return rows


class IndexReader:
    """由调用方持有 TQ 客户端锁，同一实例供多个页面复用。"""

    def __init__(self, interval=1):
        self._interval = interval
        self._calendar_at: datetime | None = None
        self._days: list[str] = []
        self._verified: set[str] = set()
        self._verification_at: datetime | None = None
        self._bar: datetime | None = None
        self._retry_at: datetime | None = None
        self._lines: dict[str, list[float | None]] = {}
        self._snapshot: IndexSnapshot | None = None
        self._session = None

    def _calendar(self, client, now: datetime) -> list[str]:
        last = self._calendar_at
        if last and last.date() == now.date() and 0 <= (now - last).total_seconds() < 300:
            return self._days
        start = (now - timedelta(days=30)).strftime("%Y%m%d")
        today = now.strftime("%Y%m%d")
        dates = client.get_trading_calendar("SH", start, today) or []
        days = sorted({s for s in dates if isinstance(s, str) and len(s) == 8 and start <= s <= today
                       and s.isdigit() and date.fromisoformat(s).weekday() < 5})
        if not days:
            raise RuntimeError("未取得指数交易日历")
        self._days, self._calendar_at = days, now
        return days

    def _snapshots(self, client, now: datetime) -> dict:
        # 快照的日期由扩展行情核实。已核实的代码当日复用，其余只隔一段时间补查。
        last = self._verification_at
        if not last or last.date() != now.date() or now < last:
            self._verified.clear()
            last = None
        missing = [s for s in _INDICES if s not in self._verified]
        # 集合竞价中各指数的首笔发布时间不同，未发布的代码随快照批次核对。
        # 切到 09:30 时立即复核，避免沿用开盘前最后一次的未发布结果。
        if last and last.time() < time(9, 30) <= now.time():
            last = None
        interval = 1 if now.time() < time(9, 30) else 15
        if missing and (not last or (now - last).total_seconds() >= interval):
            info = _batch_rows(client, "get_more_info_batch", missing, field_list=["HqDate"]) or {}
            today = now.strftime("%Y%m%d")
            self._verified.update(s for s, row in info.items() if str(row.get("HqDate")) == today)
            self._verification_at = now
        symbols = [s for s in _INDICES if s in self._verified]
        return _batch_rows(client, "get_market_snapshot_batch", symbols,
                           field_list=["Now", "LastClose", "Open", "Max", "Min"]) or {}

    def _read_lines(self, client, day: str, now: datetime, in_session: bool, live: bool) -> None:
        slot, bar = _last_bar(day, now)
        if live and self._bar == bar and (self._retry_at is None or now < self._retry_at):
            return
        if not self._bar or self._bar.date() != bar.date() or bar < self._bar:
            self._lines.clear()
        self._bar, self._retry_at = bar, None
        if slot == 0:  # 09:30 尚无已完成的分钟线，今开取自已核实日期的快照。
            return

        lines = _intraday(client, list(_INDICES), day, now,
                          end_time=None if in_session else day + "235959")
        for symbol, prices in lines.items():
            # SDK 偶尔只返回部分数据。保留本交易日已读到的真实点，空白处不插值。
            if previous := self._lines.get(symbol):
                prices = [old if new is None else new for old, new in zip(previous, prices)]
            self._lines[symbol] = prices

        if any(s not in self._lines or self._lines[s][slot] is None for s in _INDICES):
            # 只补查刚刚结束的一根。用下一次页面请求触发，不在 TQ 锁内等待。
            for seconds in (3, 15):
                due = bar + timedelta(seconds=seconds)
                if due > now:
                    self._retry_at = due
                    break

    def _next_refresh(self, now: datetime, wait: int) -> int | None:
        if wait and self._retry_at:
            return min(wait, max(1, ceil((self._retry_at - now).total_seconds())))
        return wait or None

    def invalidate_snapshot(self):
        self._snapshot = None

    def read(self, client, *, force=False) -> IndexSnapshot:
        try:
            if force:
                self._snapshot = None
            return self._read(client, market_now())
        except RuntimeError:
            raise
        except (Exception, SystemExit) as exc:
            # TQ 断开时也可能抛出 SystemExit。
            raise RuntimeError("未能读取通达信指数行情") from exc

    def _read(self, client, now: datetime) -> IndexSnapshot:
        days = self._calendar(client, now)
        trading = days[-1] == now.strftime("%Y%m%d")
        wait = _next_session(now, _SESSIONS, trading)
        in_session = trading and _SESSIONS[0][0] <= now.time() < time(15)
        auction = in_session and now.time() < time(9, 30)
        if trading and now.time() < _SESSIONS[0][0]:
            days = days[:-1]
        if not days:
            raise RuntimeError("未取得上一个已收盘交易日")
        day = days[-1]
        live = wait == 0
        minute = now.replace(second=0, microsecond=0)
        session = (day, in_session, live, auction, minute if live and self._interval == 1 else None)
        cached = self._snapshot
        if cached and self._session == session:
            age = (now - cached.updated_at).total_seconds()
            retry_due = self._retry_at and now >= self._retry_at
            if 0 <= age < (self._interval if live else 180) and (live or not retry_due):
                return cached.model_copy(update={"next_refresh_in": self._next_refresh(now, wait)})

        # 午休沿用当日上午的快照和分时。其余非交易时段固定到已收盘日。
        rows = self._snapshots(client, now) if in_session else _daily(
            client, day, days[-2] if len(days) >= 2 else None,
        )
        if not auction and not any(_valid_price(row.get("Now")) for row in rows.values()):
            raise RuntimeError("未取得对应交易日的指数点位")
        self._read_lines(client, day, now, in_session, live)

        indices = []
        for symbol, name in _INDICES.items():
            row = rows.get(symbol, {})
            point = _valid_price(row.get("Now"))
            previous = _valid_price(row.get("LastClose"))
            opening = _valid_price(row.get("Open"))
            high, low = _valid_price(row.get("Max")), _valid_price(row.get("Min"))
            if auction and point == previous and not (opening or high or low):
                # 行情日期已切换，但尚未开出价格时，部分指数以昨收占位。
                point = None
            change = _change(point, previous)
            if auction and symbol == "880008.SH" and symbol in self._verified and point is None:
                change = _auction_change(client, symbol)
            prices = self._lines.get(symbol, [None] * 241).copy()
            if not auction and prices[0] is None:
                prices[0] = opening
            # 实时点位单独返回，不能用它覆盖已完成的分钟收盘价或补齐缺口。
            indices.append(IndexQuote(
                symbol=symbol, name=name, point=point, previous=previous, change_pct=change,
                open=opening, high=high, low=low, prices=prices,
            ))
        result = IndexSnapshot(trade_date=date.fromisoformat(day).isoformat(), updated_at=now,
                               live=live, auction=auction,
                               next_refresh_in=self._next_refresh(now, wait), indices=indices)
        self._snapshot, self._session = result, session
        return result
