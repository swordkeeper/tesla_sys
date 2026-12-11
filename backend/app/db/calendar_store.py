"""交易日历库（独立数据库）：data/calendar.duckdb。

只负责结构和读写，不预置具体日期；以后可通过 upsert_days 动态写入某年/某段日历。

表：
- calendar_days：逐日记录，day_type = trading / holiday / weekend / unknown
- calendar_years：按年汇总，记录覆盖范围和各类型天数
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Iterable

import duckdb
import pyarrow as pa

from app.core.config import get_settings

_DAY_SCHEMA = pa.schema(
    [
        pa.field("market", pa.string(), nullable=False),
        pa.field("trade_date", pa.date32(), nullable=False),
        pa.field("year", pa.int32(), nullable=False),
        pa.field("month", pa.int32(), nullable=False),
        pa.field("weekday", pa.int32(), nullable=False),  # 1=周一 ... 7=周日
        pa.field("is_open", pa.bool_()),
        pa.field("day_type", pa.string(), nullable=False),
        pa.field("holiday_name", pa.string()),
        pa.field("source", pa.string()),
    ]
)

_DDL = [
    """
    CREATE TABLE IF NOT EXISTS calendar_days (
        market VARCHAR NOT NULL DEFAULT 'CN',
        trade_date DATE NOT NULL,
        year INTEGER NOT NULL,
        month INTEGER NOT NULL,
        weekday INTEGER NOT NULL,             -- 1=周一 ... 7=周日
        is_open BOOLEAN,                      -- true 交易 / false 休市 / NULL 未知
        day_type VARCHAR NOT NULL DEFAULT 'unknown',
        holiday_name VARCHAR,
        source VARCHAR,
        updated_at TIMESTAMP DEFAULT current_timestamp,
        PRIMARY KEY (market, trade_date)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS calendar_years (
        market VARCHAR NOT NULL DEFAULT 'CN',
        year INTEGER NOT NULL,
        coverage_start DATE,
        coverage_end DATE,
        trading_days INTEGER NOT NULL DEFAULT 0,
        holiday_days INTEGER NOT NULL DEFAULT 0,
        weekend_days INTEGER NOT NULL DEFAULT 0,
        unknown_days INTEGER NOT NULL DEFAULT 0,
        source VARCHAR,
        fetched_at TIMESTAMP,
        PRIMARY KEY (market, year)
    )
    """,
]

_VALID_DAY_TYPES = {"trading", "holiday", "weekend", "unknown"}


def _to_date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip().replace("-", "")
    if len(text) != 8 or not text.isdigit():
        raise ValueError(f"无法识别的日期：{value!r}，请使用 YYYY-MM-DD 或 YYYYMMDD")
    return date(int(text[:4]), int(text[4:6]), int(text[6:8]))


def _infer_day_type(is_open: bool | None, weekday: int) -> str:
    if is_open is None:
        return "unknown"
    if is_open:
        return "trading"
    return "weekend" if weekday >= 6 else "holiday"


def _normalize_rows(rows: Iterable[dict]) -> list[dict]:
    normalized: list[dict] = []
    for row in rows:
        trade_date = _to_date(row["trade_date"])
        weekday = trade_date.isoweekday()
        is_open = row.get("is_open")
        day_type = row.get("day_type") or _infer_day_type(is_open, weekday)
        if day_type not in _VALID_DAY_TYPES:
            raise ValueError(
                f"day_type={day_type!r} 不合法，可选：{sorted(_VALID_DAY_TYPES)}"
            )
        normalized.append(
            {
                "market": row.get("market") or "CN",
                "trade_date": trade_date,
                "year": trade_date.year,
                "month": trade_date.month,
                "weekday": weekday,
                "is_open": is_open,
                "day_type": day_type,
                "holiday_name": row.get("holiday_name"),
                "source": row.get("source"),
            }
        )
    return normalized


class CalendarStore:
    """本地交易日历库。"""

    def __init__(self, db_path: Path | str | None = None) -> None:
        if db_path is None:
            db_path = Path(get_settings().data_dir) / "calendar.duckdb"
        self.db_path = Path(db_path).resolve()
        self._ready = False

    def initialize(self) -> dict[str, object]:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        con = duckdb.connect(str(self.db_path))
        try:
            for ddl in _DDL:
                con.execute(ddl)
        finally:
            con.close()
        self._ready = True
        return {
            "calendar_db": str(self.db_path),
            "tables": ["calendar_days", "calendar_years"],
        }

    def _ensure_initialized(self) -> None:
        if not self._ready:
            self.initialize()

    def _connect(self, read_only: bool = False) -> duckdb.DuckDBPyConnection:
        self._ensure_initialized()
        return duckdb.connect(str(self.db_path), read_only=read_only)

    # ---- 写入 ----

    def upsert_days(self, rows: Iterable[dict]) -> int:
        """动态写入/更新日历记录。

        必需字段：trade_date；可选：market、is_open、day_type、holiday_name、source。
        - is_open=True  → day_type 默认 trading
        - is_open=False → 周一至周五默认 holiday，周六周日默认 weekend
        - 不传 is_open  → day_type 默认 unknown（表示该日尚未确认）
        """
        normalized = _normalize_rows(rows)
        if not normalized:
            return 0

        data = pa.Table.from_pylist(normalized, schema=_DAY_SCHEMA)
        con = self._connect()
        try:
            con.register("_calendar_rows", data)
            try:
                con.execute(
                    "INSERT OR REPLACE INTO calendar_days "
                    "(market, trade_date, year, month, weekday, is_open, day_type, "
                    "holiday_name, source, updated_at) "
                    "SELECT market, trade_date, year, month, weekday, is_open, day_type, "
                    "holiday_name, source, current_timestamp FROM _calendar_rows"
                )
            finally:
                con.unregister("_calendar_rows")

            pairs = sorted({(row["market"], row["year"]) for row in normalized})
            for market, year in pairs:
                self._refresh_year_summary(con, market, year)
        finally:
            con.close()
        return len(normalized)

    def _refresh_year_summary(
        self, con: duckdb.DuckDBPyConnection, market: str, year: int
    ) -> None:
        con.execute(
            "DELETE FROM calendar_years WHERE market = ? AND year = ?", [market, year]
        )
        con.execute(
            "INSERT INTO calendar_years "
            "(market, year, coverage_start, coverage_end, trading_days, holiday_days, "
            "weekend_days, unknown_days, source, fetched_at) "
            "SELECT market, year, "
            "min(trade_date) FILTER (WHERE day_type <> 'unknown'), "
            "max(trade_date) FILTER (WHERE day_type <> 'unknown'), "
            "count(*) FILTER (WHERE day_type = 'trading'), "
            "count(*) FILTER (WHERE day_type = 'holiday'), "
            "count(*) FILTER (WHERE day_type = 'weekend'), "
            "count(*) FILTER (WHERE day_type = 'unknown'), "
            "max(source), current_timestamp "
            "FROM calendar_days WHERE market = ? AND year = ? GROUP BY market, year",
            [market, year],
        )

    # ---- 查询 ----

    def get_years(self, market: str = "CN") -> pa.Table:
        con = self._connect(read_only=True)
        try:
            return con.sql(
                "SELECT * FROM calendar_years WHERE market = ? ORDER BY year", params=[market]
            ).to_arrow_table()
        finally:
            con.close()

    def get_days(
        self,
        year: int | None = None,
        market: str = "CN",
    ) -> pa.Table:
        con = self._connect(read_only=True)
        try:
            sql = "SELECT * FROM calendar_days WHERE market = ?"
            params: list[object] = [market]
            if year is not None:
                sql += " AND year = ?"
                params.append(year)
            sql += " ORDER BY trade_date"
            return con.sql(sql, params=params).to_arrow_table()
        finally:
            con.close()

    def get_day(self, trade_date: date | datetime | str, market: str = "CN") -> dict | None:
        day = _to_date(trade_date)
        con = self._connect(read_only=True)
        try:
            row = con.execute(
                "SELECT market, trade_date, year, month, weekday, is_open, day_type, "
                "holiday_name, source, updated_at FROM calendar_days "
                "WHERE market = ? AND trade_date = ?",
                [market, day],
            ).fetchone()
        finally:
            con.close()
        if row is None:
            return None
        keys = [
            "market", "trade_date", "year", "month", "weekday",
            "is_open", "day_type", "holiday_name", "source", "updated_at",
        ]
        return dict(zip(keys, row))

    def is_trading_day(
        self, trade_date: date | datetime | str, market: str = "CN"
    ) -> bool | None:
        """True=交易日，False=休市日，None=库里没有该日或尚未确认。"""
        row = self.get_day(trade_date, market)
        return None if row is None else row["is_open"]

    def get_trading_days(
        self,
        start: date | datetime | str,
        end: date | datetime | str,
        market: str = "CN",
    ) -> pa.Table:
        return self._range_query("is_open = true", start, end, market)

    def get_non_trading_days(
        self,
        start: date | datetime | str,
        end: date | datetime | str,
        market: str = "CN",
        include_unknown: bool = False,
    ) -> pa.Table:
        condition = "is_open = false"
        if include_unknown:
            condition = "(is_open = false OR day_type = 'unknown')"
        return self._range_query(condition, start, end, market)

    def get_holidays(self, year: int, market: str = "CN") -> pa.Table:
        con = self._connect(read_only=True)
        try:
            return con.sql(
                "SELECT * FROM calendar_days WHERE market = ? AND year = ? "
                "AND day_type = 'holiday' ORDER BY trade_date",
                params=[market, year],
            ).to_arrow_table()
        finally:
            con.close()

    def get_weekends(self, year: int, market: str = "CN") -> pa.Table:
        con = self._connect(read_only=True)
        try:
            return con.sql(
                "SELECT * FROM calendar_days WHERE market = ? AND year = ? "
                "AND day_type = 'weekend' ORDER BY trade_date",
                params=[market, year],
            ).to_arrow_table()
        finally:
            con.close()

    def _range_query(
        self,
        condition: str,
        start: date | datetime | str,
        end: date | datetime | str,
        market: str,
    ) -> pa.Table:
        start_date = _to_date(start)
        end_date = _to_date(end)
        con = self._connect(read_only=True)
        try:
            return con.sql(
                f"SELECT * FROM calendar_days WHERE market = ? AND {condition} "
                "AND trade_date BETWEEN ? AND ? ORDER BY trade_date",
                params=[market, start_date, end_date],
            ).to_arrow_table()
        finally:
            con.close()
