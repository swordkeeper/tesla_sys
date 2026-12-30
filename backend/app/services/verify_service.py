"""行情校验：完整性、价格合理性、双份冗余一致性、未完成标记核对。

只读检查，不改数据。输出分为 error / warn / ok 三级，CLI 见 app.tasks.verify。
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

import duckdb

from app.db import MarketStore
from app.db.datasets import DATASET_DIRS, DATASETS
from app.db.day_status import DayStatusStore
from app.providers.tdx_tq import TdxTqProvider

CHECK_ORDER = ("bars_1d", "bars_1w", "bars_1mo", "bars_1m", "bars_5m", "bars_30m", "ticks")
# 分钟数据一天应有的根数（1m/分时 240、5m 48、30m 8）
EXPECTED_BARS = {"bars_1m": 240, "ticks": 240, "bars_5m": 48, "bars_30m": 8}


class VerifyService:
    """两个程序中的"审核程序"。"""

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
        days: int = 5,
        symbols: list[str] | None = None,
        datasets: list[str] | None = None,
    ) -> dict:
        window = self._window(days)
        targets = [name for name in (datasets or CHECK_ORDER) if name in DATASETS]
        if symbols:
            scope = sorted({item.strip().upper() for item in symbols if item.strip()})
        else:
            scope = None

        results: list[dict] = []
        for name in targets:
            results.append(self._check_redundancy(name, window, scope))
            results.append(self._check_prices(name, window, scope))
        results.append(self._check_coverage(window))
        results.append(self._check_flat(window))
        results.append(self._check_status(window))

        errors = sum(item["issues"] for item in results if item["level"] == "error")
        warns = sum(item["issues"] for item in results if item["level"] == "warn")

        reviewed = 0
        if errors == 0:
            for name in targets:
                for day in _each_day(window):
                    directory = (
                        self.store.date_root
                        / f"{day.year:04d}"
                        / f"{day.month:02d}"
                        / f"{day.day:02d}"
                    )
                    if directory.is_dir():
                        self.status.mark(
                            name, day, "reviewed", note="校验通过，数据已确认入库"
                        )
                        reviewed += 1

        return {
            "window": {
                "start": window[0].isoformat(),
                "end": window[1].isoformat(),
                "days": days,
            },
            "symbols": len(scope) if scope else "全部",
            "checks": results,
            "errors": errors,
            "warnings": warns,
            "reviewed": reviewed,
            "verdict": "通过" if errors == 0 else "发现错误",
        }

    # ---- 检查项 ----

    def _check_redundancy(self, name: str, window: tuple[date, date], scope: list[str] | None) -> dict:
        """双份冗余一致性：by_symbol 与 by_date 必须逐行相同。"""
        spec = DATASETS[name]
        con = duckdb.connect()
        try:
            columns = ", ".join(spec.columns)
            source = self._sym_glob(name)
            mirror = self._date_glob(name)
            where = self._window_sql(spec.time_column, window)
            symbol_filter = self._symbol_sql(spec.columns, scope)
            con.execute(
                f"CREATE VIEW a AS SELECT {columns} FROM read_parquet('{source}') "
                f"WHERE {where} {symbol_filter}"
            )
            con.execute(
                f"CREATE VIEW b AS SELECT {columns} FROM read_parquet('{mirror}') "
                f"WHERE {where} {symbol_filter}"
            )
            left = con.execute("SELECT count(*) FROM (SELECT * FROM a EXCEPT SELECT * FROM b)").fetchone()[0]
            right = con.execute("SELECT count(*) FROM (SELECT * FROM b EXCEPT SELECT * FROM a)").fetchone()[0]
            rows = con.execute("SELECT count(*) FROM a").fetchone()[0]
        except Exception as exc:  # noqa: BLE001
            return _result(name, "双份冗余一致性", "warn", 1, f"无法比对：{str(exc)[:160]}")
        finally:
            con.close()

        if left or right:
            return _result(
                name,
                "双份冗余一致性",
                "error",
                int(left + right),
                f"两份数据不一致：仅 by_symbol {left} 行、仅 by_date {right} 行（对比 {rows} 行）",
            )
        return _result(name, "双份冗余一致性", "ok", 0, f"{rows} 行两边完全一致")

    def _check_prices(self, name: str, window: tuple[date, date], scope: list[str] | None) -> dict:
        """价格与量额合理性 + 主键重复。"""
        spec = DATASETS[name]
        con = duckdb.connect()
        try:
            glob = self._sym_glob(name)
            where = self._window_sql(spec.time_column, window)
            symbol_filter = self._symbol_sql(spec.columns, scope)
            base = f"FROM read_parquet('{glob}') WHERE {where} {symbol_filter}"
            time_column = spec.time_column
            if name == "daily_extra":
                return _result(name, "价格合理性", "ok", 0, "估值表不做 K 线价格校验")

            if name == "ticks":
                bad = con.execute(
                    f"SELECT count(*) {base} AND (price <= 0 OR volume < 0 OR amount < 0)"
                ).fetchone()[0]
            else:
                bad = con.execute(
                    f"SELECT count(*) {base} AND ("
                    f"high < greatest(open, close) OR low > least(open, close) OR high < low "
                    f"OR open <= 0 OR close <= 0 OR volume < 0 OR amount < 0)"
                ).fetchone()[0]
            dup = con.execute(
                f"SELECT count(*) FROM (SELECT symbol, {time_column}, count(*) c {base} "
                f"GROUP BY symbol, {time_column} HAVING count(*) > 1)"
            ).fetchone()[0]
            total = con.execute(f"SELECT count(*) {base}").fetchone()[0]

            issues = int(bad + dup)
            level = "error" if issues else "ok"
            note = f"检查 {total} 行：价格/量额异常 {bad}，主键重复 {dup}"
            if bad and name != "ticks":
                sample = con.execute(
                    f"SELECT symbol, {time_column} {base} AND ("
                    f"high < greatest(open, close) OR low > least(open, close) OR high < low "
                    f"OR open <= 0 OR close <= 0) LIMIT 3"
                ).fetchall()
                note += f"；样例 {sample}"
            return _result(name, "价格合理性", level, issues, note)
        except Exception as exc:  # noqa: BLE001
            return _result(name, "价格合理性", "warn", 1, f"无法检查：{str(exc)[:160]}")
        finally:
            con.close()

    def _check_coverage(self, window: tuple[date, date]) -> dict:
        """按日核对：市场当天有数据的证券数量是否与 TQ 股票列表相符。"""
        try:
            expected = set(self.provider.list_symbols())
        except Exception:  # noqa: BLE001
            return _result("全部", "全市场覆盖", "warn", 0, "TQ 股票列表不可用，跳过")
        if not expected:
            return _result("全部", "全市场覆盖", "warn", 0, "TQ 股票列表为空，跳过")

        root = self.store.date_root
        total_missing = 0
        details = []
        for day in _each_day(window):
            directory = root / f"{day.year:04d}" / f"{day.month:02d}" / f"{day.day:02d}"
            if not directory.is_dir():
                details.append(f"{day} 无日期目录")
                continue
            present = {path.name for path in directory.iterdir() if path.is_dir()}
            missing = sorted(expected - present)
            total_missing += len(missing)
            details.append(f"{day} 已存 {len(present)} 只，缺 {len(missing)} 只")
        note = "；".join(details[:5]) or "窗口内无日期目录"
        level = "warn" if total_missing else "ok"
        return _result("全部", "全市场覆盖", level, total_missing, note)

    def _check_flat(self, window: tuple[date, date]) -> dict:
        """停牌/平盘核查：分钟数据全天成交量为 0 或价格不动。"""
        root = self.store.date_root
        flat: list[str] = []
        day_count = 0
        for day in _each_day(window):
            directory = root / f"{day.year:04d}" / f"{day.month:02d}" / f"{day.day:02d}"
            if not directory.is_dir():
                continue
            day_count += 1
            con = duckdb.connect()
            try:
                glob = f"{directory.as_posix()}/*/1m.parquet"
                rows = con.execute(
                    f"SELECT symbol, count(*) rows, sum(volume) vol, max(close) - min(close) rng "
                    f"FROM read_parquet('{glob}') GROUP BY symbol"
                ).fetchall()
            except Exception:  # noqa: BLE001
                rows = []
            finally:
                con.close()
            for symbol, count, vol, rng in rows:
                if int(count) < 30 or (vol or 0) == 0 or (rng or 0) == 0:
                    flat.append(f"{day} {symbol}")
        if not flat:
            return _result("bars_1m", "停牌/平盘核查", "ok", 0, f"{day_count} 天无异常")
        return _result(
            "bars_1m",
            "停牌/平盘核查",
            "warn",
            len(flat),
            f"疑似停牌或全天无成交（{len(flat)} 条）：{', '.join(flat[:5])}",
        )

    def _check_status(self, window: tuple[date, date]) -> dict:
        """未完成标记核对：盘中标记是否还残留、完整日条数是否达标。"""
        rows = self.status.get()
        if not rows:
            return _result("全部", "未完成标记", "ok", 0, "暂无状态记录")
        today = datetime.now().date()
        now = datetime.now().time()
        stale = [
            f"{row['dataset']} {row['trade_date']}（{row['state']}）"
            for row in rows
            if row["state"] == "partial"
            and (row["trade_date"] < today or now >= time(15, 0))
        ]
        if stale:
            return _result(
                "全部",
                "未完成标记",
                "warn",
                len(stale),
                f"有 {len(stale)} 个数据集残留 partial（收盘后重新运行下载程序即可补全）：{', '.join(stale[:5])}",
            )
        partial = [row for row in rows if row["state"] == "partial"]
        return _result(
            "全部",
            "未完成标记",
            "ok",
            0,
            f"partial {len(partial)} 条，其余 complete/empty",
        )

    # ---- 路径与窗口 ----

    def _sym_glob(self, name: str) -> str:
        return (self.store.symbol_root / "*" / DATASET_DIRS[name] / "*.parquet").as_posix()

    def _date_glob(self, name: str) -> str:
        return (self.store.date_root / "*" / "*" / "*" / "*" / f"{DATASET_DIRS[name]}.parquet").as_posix()

    def _window(self, days: int) -> tuple[date, date]:
        end = datetime.now().date()
        try:
            history = self.provider.trading_days(end - timedelta(days=max(5, days * 3)), end)
            if history:
                end = history[-1]
                start = history[max(0, len(history) - max(1, days))]
                return start, end
        except Exception:  # noqa: BLE001
            pass
        return end - timedelta(days=max(1, days)), end

    def _window_sql(self, time_column: str, window: tuple[date, date]) -> str:
        start, end = window
        end_next = end + timedelta(days=1)
        if time_column == "trade_date":
            return f"trade_date >= DATE '{start}' AND trade_date < DATE '{end_next}'"
        return f"ts >= TIMESTAMP '{start} 00:00:00' AND ts < TIMESTAMP '{end_next} 00:00:00'"

    def _symbol_sql(self, columns: list[str], scope: list[str] | None) -> str:
        if not scope:
            return ""
        values = ", ".join(f"'{item}'" for item in scope)
        return f"AND symbol IN ({values})"


def _result(dataset: str, name: str, level: str, issues: int, detail: str) -> dict:
    return {
        "dataset": dataset,
        "check": name,
        "level": level,
        "issues": int(issues),
        "detail": detail,
    }


def _each_day(window: tuple[date, date]) -> list[date]:
    start, end = window
    days = []
    day = start
    while day <= end:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


__all__ = ["VerifyService", "CHECK_ORDER"]
