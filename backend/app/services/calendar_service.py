"""交易日历库构建：市场交易日（TQ）+ 个股日历（个股日K × 市场日历）。"""

from __future__ import annotations

from datetime import date, datetime

from app.core.config import get_settings
from app.db import MarketStore
from app.db.calendar_store import CalendarStore
from app.providers.tdx_tq import TdxTqProvider, TqUnavailable

# A 股最早的交易日（上交所 1990-12-19 开市）
MARKET_START = date(1990, 12, 19)


class CalendarService:
    """把"哪天开盘"落成 data/calendar/ 下的小库。"""

    def __init__(
        self,
        calendar: CalendarStore | None = None,
        store: MarketStore | None = None,
        provider: TdxTqProvider | None = None,
    ) -> None:
        self.calendar = calendar or CalendarStore()
        self.store = store or MarketStore()
        self.provider = provider or TdxTqProvider()

    # ---- 构建 ----

    def build(
        self,
        symbols: list[str] | None = None,
        start: date = MARKET_START,
        end: date | None = None,
        include_market: bool = True,
    ) -> dict:
        """一次性构建：市场交易日 + 指定的每只个股日历。"""
        probe = self.provider.probe()
        if not probe["available"]:
            raise TqUnavailable(str(probe["message"]))

        yesterday = end or date.today()
        result: dict = {"market": None, "symbols": []}
        self.calendar.initialize()

        if include_market:
            days = self.provider.trading_days(start, yesterday)
            added = self.calendar.write_market_days(days, source="tdx_tq")
            result["market"] = {"fetched": len(days), "added": added}

        targets = symbols or self._symbols_with_bars()
        for symbol in targets:
            try:
                result["symbols"].append(self.build_symbol(symbol, yesterday))
            except Exception as exc:  # noqa: BLE001
                result["symbols"].append({"symbol": symbol, "status": "failed", "message": str(exc)[:200]})
        return result

    def build_symbol(self, symbol: str, end: date | None = None) -> dict:
        """构建单只个股的日历：以个股日K与市场交易日对比得出停牌/复牌。"""
        today = end or date.today()
        bars = self.provider.fetch_bars("1d", [symbol], start=MARKET_START, end=today)
        source = "tdx_tq+bars"
        if not bars:
            # TQ 没给全历史时退回本地库的日K
            table = self.store.read_bars("1d", symbol)
            bars = [
                {"ts": row["ts"], "close": row["close"]}
                for row in table.to_pylist()
            ]
            source = "local_bars"

        if not bars:
            raise ValueError(f"{symbol} 没有任何日K数据，无法建立日历")

        bar_days = sorted({row["ts"].date() if isinstance(row["ts"], datetime) else row["ts"] for row in bars})
        list_date = bar_days[0]
        last_trade_date = bar_days[-1]

        info = self.provider.stock_info(symbol)
        name = str(info.get("Name") or "")
        is_st = str(info.get("IsSTGP") or "0") == "1"
        is_quit = str(info.get("IsQuitGP") or "0") == "1"
        delist_date = last_trade_date if is_quit else None

        market_days = self.calendar.trading_days(list_date, delist_date or today)
        if not market_days:
            raise ValueError(f"市场交易日历尚未覆盖 {list_date} ~ {delist_date or today}")

        # 记录本次观测到的 ST / 退市状态（状态不变不重复写）
        changed = self.calendar.record_state(
            symbol, name, is_st, is_quit, observed_on=market_days[-1], source="tdx_tq"
        )
        st_start = self.calendar.st_start(symbol)
        states = self.calendar.state_history(symbol).to_pylist()
        st_end = None
        for prev, cur in zip(states, states[1:]):
            if prev["is_st"] and not cur["is_st"]:
                st_end = cur["observed_on"]

        bar_set = set(bar_days)
        rows: list[dict] = []
        prev_open: bool | None = None
        suspension_days = 0

        for index, day in enumerate(market_days):
            is_open = day in bar_set
            event = None
            note = None
            if index == 0:
                event = "listing"
                note = "本地日K最早一天（上市日以现有数据为准）"
            elif not is_open and prev_open is not False:
                event = "suspended"
                note = "市场开盘但该股无K线（停牌/无成交/数据未下载）"
                suspension_days += 1
            elif not is_open:
                suspension_days += 1
            elif prev_open is False:
                event = "resume"
                note = "停牌后首个有K线的交易日"
            if delist_date and day == delist_date and event is None:
                event = "delist"
                note = "已退市（TQ 标志 IsQuitGP=1，退市日取最后一根K线）"
            if st_start and day == st_start and event is None:
                event = "st"
                note = "首次观测到 ST（TQ 仅给当前状态，实际起始日未知）"
            if st_end and day == st_end and event is None:
                event = "st_end"
                note = "观测到已取消 ST"
            rows.append(
                {
                    "trade_date": day,
                    "is_open": is_open,
                    "event": event,
                    "note": note,
                    "source": source,
                }
            )
            prev_open = is_open

        summary = {
            "name": name,
            "list_date": list_date,
            "delist_date": delist_date,
            "last_trade_date": last_trade_date,
            "is_st": is_st,
            "is_quit": is_quit,
            "st_start_date": st_start,
            "market_days": len(market_days),
            "suspension_days": suspension_days,
        }
        written = self.calendar.write_symbol_calendar(symbol, rows, summary, source=source)
        return {
            "symbol": symbol,
            "status": "success",
            "rows": written,
            "list_date": str(list_date),
            "last_trade_date": str(last_trade_date),
            "suspension_days": suspension_days,
            "is_st": is_st,
            "st_start_date": str(st_start) if st_start else None,
            "state_changed": changed,
        }

    # ---- 查询 ----

    def overview(self) -> dict:
        """日历库现状（市场覆盖 + 个股汇总）。"""
        return {
            "calendar_dir": str(self.calendar.root),
            "market": self.calendar.coverage(),
            "symbols": self.calendar.symbol_summaries().to_pylist(),
        }

    def _symbols_with_bars(self) -> list[str]:
        table = self.store.coverage("bars_1d")
        if table.num_rows:
            return sorted({row["symbol"] for row in table.to_pylist()})
        return list(get_settings().focus_symbols)
