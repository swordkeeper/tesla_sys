"""行情下载：从通达信 TQ 取数并写入本地库（历史全量 + 每日增量）。

规则：
- 日/周/月 K：库里没有的证券从最早可见日期（2000-01-04）全量拉取；
  已有的只从"最后一根 K 线"那天起补，不重复下载旧数据。
- 分钟 K / 分时：从"最后一次入库日期"或最近 N 个交易日起补，未入库的按 N 天回补。
- 盘中运行时，当天数据必然不完整，写入后标 ``partial``；收盘后再次运行会补全并改 ``complete``。
- 写入统一走 MarketStore（双份冗余：by_symbol + by_date），按时间升序去重合并。
"""

from __future__ import annotations

import math
from datetime import date, datetime, time, timedelta

from app.core.config import get_settings
from app.db import MarketStore
from app.db.day_status import DayStatusStore
from app.db.datasets import DATASETS
from app.providers.tdx_tq import TdxTqProvider, TqUnavailable, bars_to_ticks

# 数据集 → TQ 周期（ticks 由 1 分钟 K 线还原）
DATASET_PERIODS = {
    "bars_1d": "1d",
    "bars_1w": "1w",
    "bars_1mo": "1M",
    "bars_1m": "1m",
    "bars_5m": "5m",
    "bars_30m": "30m",
    "ticks": "1m",
}

DOWNLOAD_ORDER = ("bars_1d", "bars_1w", "bars_1mo", "bars_1m", "bars_5m", "bars_30m", "ticks")
HISTORY_DATASETS = {"bars_1d", "bars_1w", "bars_1mo"}
INTRADAY_DATASETS = {"bars_1m", "bars_5m", "bars_30m", "ticks"}

# TQ 日 K 最早可见日期
HISTORY_START = date(2000, 1, 4)
# 收盘时间（A 股 15:00）
MARKET_CLOSE = time(15, 0)


class DownloadService:
    """下载程序（CLI 入口见 app.tasks.download）。"""

    def __init__(
        self,
        store: MarketStore | None = None,
        provider: TdxTqProvider | None = None,
        status: DayStatusStore | None = None,
    ) -> None:
        self.store = store or MarketStore()
        self.provider = provider or TdxTqProvider()
        self.status = status or DayStatusStore()

    # ---- 主流程 ----

    def run(
        self,
        symbols: list[str] | None = None,
        timeframes: list[str] | None = None,
        limit: int | None = None,
        history_start: date = HISTORY_START,
        intraday_days: int = 3,
        batch_size: int = 50,
        include_today: bool | None = None,
        progress=None,
    ) -> dict:
        probe = self.provider.probe()
        if not probe["available"]:
            raise TqUnavailable(str(probe["message"]))

        session = self.session_state()
        if include_today is None:
            include_today = session["is_trading_day"]
        if not include_today:
            session["partial_today"] = False

        targets = [name for name in (timeframes or DOWNLOAD_ORDER) if name in DATASET_PERIODS]
        if not targets:
            raise ValueError(f"没有可下载的数据集，可选：{', '.join(DOWNLOAD_ORDER)}")

        pool = self._resolve_symbols(symbols, limit)
        if not pool:
            raise ValueError("没有可下载的证券：TQ 未返回股票列表")

        coverage = self._coverage_map()
        end = session["end_date"]
        started = datetime.now()
        summaries: list[dict] = []

        for index, name in enumerate(targets, 1):
            reporter = None
            if progress is not None:
                reporter = (
                    lambda done, total, _i=index, _n=len(targets), _d=name: progress(
                        _d, done, total, _i, _n
                    )
                )
            if name in HISTORY_DATASETS:
                summary = self._download_history(
                    name, pool, coverage, history_start, end, session, batch_size, reporter
                )
            else:
                summary = self._download_intraday(
                    name, pool, coverage, intraday_days, end, session, batch_size, reporter
                )
            if reporter is not None:
                reporter(len(pool), len(pool))
            summaries.append(summary)

        self._save_names(pool)
        return {
            "session": session,
            "symbols": len(pool),
            "started_at": started.strftime("%Y-%m-%d %H:%M:%S"),
            "finished_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "datasets": summaries,
        }

    # ---- 会话状态 ----

    def session_state(self) -> dict:
        """判断今天是否交易日、是否已收盘、要下载到哪一天。"""
        now = datetime.now()
        today = now.date()
        try:
            trading = self.provider.trading_days(today, today)
        except Exception:  # noqa: BLE001
            trading = []
        is_trading_day = bool(trading)
        closed = now.time() >= MARKET_CLOSE
        end = today if is_trading_day else self._prev_trading_day(today)

        if is_trading_day and not closed:
            phase = "盘中（当天数据不完整，标记 partial）"
            partial = True
        elif is_trading_day:
            phase = "已收盘（当天可完整下载）"
            partial = False
        else:
            phase = "休市（下载到最近一个交易日）"
            partial = False
        return {
            "now": now.strftime("%Y-%m-%d %H:%M:%S"),
            "today": today,
            "is_trading_day": is_trading_day,
            "closed": closed,
            "phase": phase,
            "end_date": end,
            "partial_today": partial,
        }

    def _prev_trading_day(self, day: date) -> date:
        for _ in range(15):
            day -= timedelta(days=1)
            try:
                if self.provider.trading_days(day, day):
                    return day
            except Exception:  # noqa: BLE001
                continue
        return day

    # ---- 历史 K 线 ----

    def _download_history(
        self,
        name: str,
        pool: list[str],
        coverage: dict[str, dict[str, dict]],
        history_start: date,
        end: date,
        session: dict,
        batch_size: int,
        reporter=None,
    ) -> dict:
        period = DATASET_PERIODS[name]
        stored = coverage.get(name, {})
        fresh = [symbol for symbol in pool if symbol not in stored]
        incremental = [symbol for symbol in pool if symbol in stored]

        rows_total = 0
        done = 0
        errors: list[str] = []
        touched: set[str] = set()

        for chunk in _chunks(fresh, batch_size):
            try:
                rows = self.provider.fetch_bars(period, chunk, start=history_start, end=end)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"全量 {chunk[0]}…{chunk[-1]}: {str(exc)[:120]}")
                continue
            if rows:
                written = self._write(name, rows)
                rows_total += written
                touched.update(row["symbol"] for row in rows)
            done += len(chunk)
            if reporter is not None:
                reporter(done, len(pool))

        # 已有数据的按"库内最后一根"起补，不重复下载历史
        for chunk in _chunks(incremental, batch_size):
            starts = []
            for symbol in chunk:
                last = stored[symbol].get("end_ts")
                starts.append(last.date() if last else history_start)
            start = min(starts)
            try:
                rows = self.provider.fetch_bars(period, chunk, start=start, end=end)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"增量 {chunk[0]}…{chunk[-1]}: {str(exc)[:120]}")
                continue
            if rows:
                written = self._write(name, rows)
                rows_total += written
                touched.update(row["symbol"] for row in rows)
            done += len(chunk)

        self._mark_days(name, session, rows_total, len(touched))
        return {
            "dataset": name,
            "period": period,
            "mode": "历史全量+增量",
            "symbols": done,
            "fresh": len(fresh),
            "incremental": len(incremental),
            "rows": rows_total,
            "errors": errors[:5],
            "error_count": len(errors),
        }

    # ---- 分钟 K / 分时 ----

    def _download_intraday(
        self,
        name: str,
        pool: list[str],
        coverage: dict[str, dict[str, dict]],
        intraday_days: int,
        end: date,
        session: dict,
        batch_size: int,
        reporter=None,
    ) -> dict:
        period = DATASET_PERIODS[name]
        stored = coverage.get(name, {})
        fallback = end - timedelta(days=max(1, int(intraday_days)) * 2)

        starts: dict[str, date] = {}
        for symbol in pool:
            last = stored.get(symbol, {}).get("end_ts")
            # 有入库记录的从最后一天补起（顺带补断档），没有的按 recent 窗口回补
            starts[symbol] = last.date() if last else fallback

        rows_total = 0
        errors: list[str] = []
        touched: set[str] = set()

        ordered = sorted(pool, key=lambda symbol: starts[symbol])
        done = 0
        for chunk in _chunks(ordered, batch_size):
            start = min(starts[symbol] for symbol in chunk)
            try:
                rows = self.provider.fetch_bars(period, chunk, start=start, end=end)
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{chunk[0]}…{chunk[-1]}: {str(exc)[:120]}")
                done += len(chunk)
                if reporter is not None:
                    reporter(done, len(pool))
                continue
            if rows:
                written = self._write(name, rows)
                rows_total += written
                touched.update(row["symbol"] for row in rows)
            done += len(chunk)
            if reporter is not None:
                reporter(done, len(pool))

        self._mark_days(name, session, rows_total, len(touched))
        return {
            "dataset": name,
            "period": period,
            "mode": f"最近 {intraday_days} 天窗口 + 断档回补",
            "symbols": len(pool),
            "fresh": len(pool) - len(stored),
            "incremental": len(stored),
            "rows": rows_total,
            "errors": errors[:5],
            "error_count": len(errors),
        }

    # ---- 写入与状态 ----

    def _write(self, name: str, rows: list[dict]) -> int:
        if name == "ticks":
            written = self.store.write_ticks(bars_to_ticks(rows))
            return written.rows
        return self.store.write_bars(DATASET_PERIODS[name], rows).rows

    def _mark_days(self, name: str, session: dict, rows: int, symbols: int) -> None:
        """给本次涉及的最新交易日打状态：盘中 partial，收盘后 complete。"""
        end: date = session["end_date"]
        if session["partial_today"]:
            self.status.mark(
                name,
                end,
                "partial",
                rows=rows,
                symbols=symbols,
                note="盘中运行，当天数据未走完；收盘后重新运行本程序即可补全",
            )
        else:
            self.status.mark(
                name,
                end,
                "complete" if rows else "empty",
                rows=rows,
                symbols=symbols,
                note="收盘后下载" if rows else "数据源当天无数据（可能停牌）",
            )

    # ---- 辅助 ----

    def _coverage_map(self) -> dict[str, dict[str, dict]]:
        grouped: dict[str, dict[str, dict]] = {}
        for row in self.store.coverage().to_pylist():
            grouped.setdefault(row["dataset"], {})[row["symbol"]] = row
        return grouped

    def _resolve_symbols(self, symbols: list[str] | None, limit: int | None) -> list[str]:
        if symbols:
            pool = [_normalize(symbol) for symbol in symbols if symbol.strip()]
        else:
            pool = list(self.provider.list_symbols())
        if limit:
            pool = pool[: max(1, int(limit))]
        return sorted(set(pool))

    def _save_names(self, symbols: list[str]) -> None:
        names = self.provider.symbol_names(symbols[:200])
        if not names:
            return
        rows = [
            {
                "symbol": symbol,
                "name": value or symbol,
                "sec_type": "stock",
                "exchange": symbol.split(".")[-1],
                "board": None,
                "industry": None,
                "list_date": None,
                "delist_date": None,
                "is_active": True,
                "extras": None,
            }
            for symbol, value in names.items()
        ]
        try:
            self.store.upsert_securities(rows)
        except Exception:  # noqa: BLE001
            pass  # 名称只是辅助信息


def _chunks(items: list[str], size: int) -> list[list[str]]:
    size = max(1, int(size))
    return [items[index : index + size] for index in range(0, len(items), size)]


def _normalize(symbol: str) -> str:
    value = symbol.strip().upper()
    if "." in value:
        return value
    if not value.isdigit() or len(value) != 6:
        return value
    if value[0] in "69":
        return f"{value}.SH"
    if value[0] in "48":
        return f"{value}.BJ"
    return f"{value}.SZ"


def estimate_calls(symbols: int, batch: int) -> int:
    return math.ceil(symbols / max(1, batch))


__all__ = ["DownloadService", "DATASET_PERIODS", "DOWNLOAD_ORDER", "HISTORY_START", "estimate_calls"]
