"""交易日历库（独立小库）：data/calendar/。

与行情库、复盘库完全独立，只存"哪天开盘"这件事：

- ``market_calendar.parquet``：全市场交易日，串行编号并记录前后交易日；
- ``symbols/<代码>.parquet``：每只个股一份，按市场交易日展开，记录该股当天是否开盘，
  以及上市、停牌、复牌、ST、退市等事件；
- ``symbols/_index.parquet``：个股日历的汇总（上市日、退市日、停牌天数等）。

休市日不写入，凡不在表里的日期即视为不开盘。
"""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime
from pathlib import Path
from typing import Iterable

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from app.core.config import get_settings

TS_TYPE = pa.timestamp("ms")

MARKET_SCHEMA = pa.schema(
    [
        pa.field("market", pa.string(), nullable=False),
        pa.field("trade_date", pa.date32(), nullable=False),
        pa.field("seq", pa.int32(), nullable=False),  # 第几个交易日，从 1 开始
        pa.field("prev_trade_date", pa.date32()),
        pa.field("next_trade_date", pa.date32()),
        pa.field("source", pa.string()),
        pa.field("updated_at", TS_TYPE),
    ]
)

SYMBOL_SCHEMA = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("trade_date", pa.date32(), nullable=False),
        pa.field("is_open", pa.bool_(), nullable=False),
        pa.field("event", pa.string()),  # listing / suspension / resume / st / delist
        pa.field("note", pa.string()),
        pa.field("source", pa.string()),
        pa.field("updated_at", TS_TYPE),
    ]
)

INDEX_SCHEMA = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("name", pa.string()),
        pa.field("list_date", pa.date32()),
        pa.field("delist_date", pa.date32()),
        pa.field("last_trade_date", pa.date32()),
        pa.field("is_st", pa.bool_()),
        pa.field("is_quit", pa.bool_()),
        pa.field("st_start_date", pa.date32()),
        pa.field("market_days", pa.int32()),
        pa.field("suspension_days", pa.int32()),
        pa.field("source", pa.string()),
        pa.field("updated_at", TS_TYPE),
    ]
)

# 个股状态观测日志：每次构建时对比 TQ 快照，状态有变化才追加一行
STATE_SCHEMA = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("observed_on", pa.date32(), nullable=False),
        pa.field("name", pa.string()),
        pa.field("is_st", pa.bool_()),
        pa.field("is_quit", pa.bool_()),
        pa.field("source", pa.string()),
        pa.field("updated_at", TS_TYPE),
    ]
)

INDEX_NAME = "_index.parquet"
STATE_NAME = "symbol_states.parquet"


def _to_date(value: date | datetime | str) -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip().replace("-", "")
    if len(text) != 8 or not text.isdigit():
        raise ValueError(f"无法识别的日期：{value!r}，请使用 YYYY-MM-DD 或 YYYYMMDD")
    return date(int(text[:4]), int(text[4:6]), int(text[6:8]))


def _atomic_write(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    pq.write_table(table, temp, compression="zstd")
    os.replace(temp, path)


def _read(path: Path, schema: pa.Schema) -> pa.Table:
    if not path.is_file():
        return schema.empty_table()
    table = pq.read_table(path)
    if set(table.column_names) != set(schema.names):
        # 结构升级：缺的列补空，多余的列丢弃
        for field in schema:
            if field.name not in table.column_names:
                table = table.append_column(
                    field.name, pa.nulls(table.num_rows, type=field.type)
                )
    return table.select(schema.names).cast(schema)


class CalendarStore:
    """交易日历库（文件形式，体积很小）。"""

    def __init__(self, root: Path | str | None = None) -> None:
        self.root = Path(root) if root is not None else Path(get_settings().data_dir) / "calendar"
        self.root = self.root.resolve()
        self.market_path = self.root / "market_calendar.parquet"
        self.symbol_dir = self.root / "symbols"
        self.index_path = self.symbol_dir / INDEX_NAME
        self.state_path = self.symbol_dir / STATE_NAME
        self._ready = False

    def initialize(self) -> dict[str, object]:
        self.symbol_dir.mkdir(parents=True, exist_ok=True)
        self._ready = True
        return {"calendar_dir": str(self.root), "market_file": str(self.market_path)}

    def _ensure_initialized(self) -> None:
        if not self._ready:
            self.initialize()

    # ---- 市场交易日 ----

    def write_market_days(
        self,
        days: Iterable[date | datetime | str],
        market: str = "CN",
        source: str = "tdx_tq",
    ) -> int:
        """写入/补齐市场交易日，自动重排串行序号与前后交易日。"""
        self._ensure_initialized()
        new_days = {_to_date(day) for day in days}
        if not new_days:
            return 0

        existing = _read(self.market_path, MARKET_SCHEMA)
        old_days = {row for row in existing.column("trade_date").to_pylist()}
        merged = sorted(old_days | new_days)
        now = datetime.now()

        table = pa.Table.from_pylist(
            [
                {
                    "market": market,
                    "trade_date": day,
                    "seq": index + 1,
                    "prev_trade_date": merged[index - 1] if index else None,
                    "next_trade_date": merged[index + 1] if index + 1 < len(merged) else None,
                    "source": source,
                    "updated_at": now,
                }
                for index, day in enumerate(merged)
            ],
            schema=MARKET_SCHEMA,
        )
        _atomic_write(table, self.market_path)
        return len(new_days - old_days)

    def market_days(
        self,
        start: date | datetime | str | None = None,
        end: date | datetime | str | None = None,
        market: str = "CN",
    ) -> pa.Table:
        self._ensure_initialized()
        table = _read(self.market_path, MARKET_SCHEMA)
        if table.num_rows == 0:
            return table
        mask = pc.equal(table.column("market"), pa.scalar(market))
        if start is not None:
            mask = pc.and_(mask, pc.greater_equal(table.column("trade_date"), pa.scalar(_to_date(start), pa.date32())))
        if end is not None:
            mask = pc.and_(mask, pc.less_equal(table.column("trade_date"), pa.scalar(_to_date(end), pa.date32())))
        return table.filter(mask)

    def trading_days(self, start, end, market: str = "CN") -> list[date]:
        return self.market_days(start, end, market).column("trade_date").to_pylist()

    def next_trading_day(self, day: date | datetime | str, market: str = "CN") -> date | None:
        days = self.trading_days(day, date(2100, 12, 31), market)
        target = _to_date(day)
        for value in days:
            if value > target:
                return value
        return None

    def prev_trading_day(self, day: date | datetime | str, market: str = "CN") -> date | None:
        days = self.trading_days(date(1990, 1, 1), day, market)
        target = _to_date(day)
        for value in reversed(days):
            if value < target:
                return value
        return None

    def is_trading_day(self, day: date | datetime | str, market: str = "CN") -> bool:
        target = _to_date(day)
        return target in set(self.trading_days(target, target, market))

    def coverage(self, market: str = "CN") -> dict:
        table = self.market_days(market=market)
        if table.num_rows == 0:
            return {"market": market, "days": 0, "start": None, "end": None}
        starts = table.column("trade_date").to_pylist()
        return {
            "market": market,
            "days": table.num_rows,
            "start": min(starts).isoformat(),
            "end": max(starts).isoformat(),
        }

    # ---- 个股日历 ----

    def symbol_path(self, symbol: str) -> Path:
        return self.symbol_dir / f"{symbol}.parquet"

    def write_symbol_calendar(
        self,
        symbol: str,
        rows: Iterable[dict],
        summary: dict,
        source: str = "tdx_tq+bars",
    ) -> int:
        self._ensure_initialized()
        now = datetime.now()
        data = [
            {
                "symbol": symbol,
                "trade_date": _to_date(row["trade_date"]),
                "is_open": bool(row["is_open"]),
                "event": row.get("event"),
                "note": row.get("note"),
                "source": row.get("source") or source,
                "updated_at": now,
            }
            for row in rows
        ]
        table = pa.Table.from_pylist(data, schema=SYMBOL_SCHEMA).sort_by(
            [("trade_date", "ascending")]
        )
        _atomic_write(table, self.symbol_path(symbol))

        index = _read(self.index_path, INDEX_SCHEMA)
        keep = index.filter(pc.not_equal(index.column("symbol"), pa.scalar(symbol)))
        row = {
            "symbol": symbol,
            "name": summary.get("name"),
            "list_date": summary.get("list_date"),
            "delist_date": summary.get("delist_date"),
            "last_trade_date": summary.get("last_trade_date"),
            "is_st": summary.get("is_st"),
            "is_quit": summary.get("is_quit"),
            "st_start_date": summary.get("st_start_date"),
            "market_days": summary.get("market_days"),
            "suspension_days": summary.get("suspension_days"),
            "source": source,
            "updated_at": now,
        }
        merged = pa.concat_tables([keep, pa.Table.from_pylist([row], schema=INDEX_SCHEMA)])
        _atomic_write(merged.sort_by([("symbol", "ascending")]), self.index_path)
        return len(data)

    def symbol_calendar(
        self,
        symbol: str,
        start: date | datetime | str | None = None,
        end: date | datetime | str | None = None,
    ) -> pa.Table:
        self._ensure_initialized()
        table = _read(self.symbol_path(symbol), SYMBOL_SCHEMA)
        if table.num_rows == 0:
            return table
        mask = None
        if start is not None:
            mask = pc.greater_equal(table.column("trade_date"), pa.scalar(_to_date(start), pa.date32()))
        if end is not None:
            cond = pc.less_equal(table.column("trade_date"), pa.scalar(_to_date(end), pa.date32()))
            mask = cond if mask is None else pc.and_(mask, cond)
        return table.filter(mask) if mask is not None else table

    def symbol_summaries(self, symbol: str | None = None) -> pa.Table:
        self._ensure_initialized()
        table = _read(self.index_path, INDEX_SCHEMA)
        if symbol is not None:
            table = table.filter(pc.equal(table.column("symbol"), pa.scalar(symbol)))
        return table

    def symbols(self) -> list[str]:
        if not self.symbol_dir.is_dir():
            return []
        return sorted(
            path.stem for path in self.symbol_dir.glob("*.parquet") if path.name != INDEX_NAME
        )

    # ---- 个股状态观测（ST / 退市）----

    def record_state(
        self,
        symbol: str,
        name: str | None,
        is_st: bool,
        is_quit: bool,
        observed_on: date | datetime | str,
        source: str = "tdx_tq",
    ) -> bool:
        """记录 TQ 快照里的 ST/退市状态；与上一条一致则不重复写。"""
        self._ensure_initialized()
        observed = _to_date(observed_on)
        table = _read(self.state_path, STATE_SCHEMA)
        history = table.filter(pc.equal(table.column("symbol"), pa.scalar(symbol)))

        if history.num_rows:
            last = history.sort_by([("observed_on", "descending")]).to_pylist()[0]
            if (
                bool(last["is_st"]) == bool(is_st)
                and bool(last["is_quit"]) == bool(is_quit)
                and (last["name"] or "") == (name or "")
            ):
                return False

        row = {
            "symbol": symbol,
            "observed_on": observed,
            "name": name,
            "is_st": bool(is_st),
            "is_quit": bool(is_quit),
            "source": source,
            "updated_at": datetime.now(),
        }
        merged = pa.concat_tables([table, pa.Table.from_pylist([row], schema=STATE_SCHEMA)])
        _atomic_write(
            merged.sort_by([("symbol", "ascending"), ("observed_on", "ascending")]),
            self.state_path,
        )
        return True

    def state_history(self, symbol: str | None = None) -> pa.Table:
        self._ensure_initialized()
        table = _read(self.state_path, STATE_SCHEMA)
        if symbol is not None:
            table = table.filter(pc.equal(table.column("symbol"), pa.scalar(symbol)))
        return table.sort_by([("symbol", "ascending"), ("observed_on", "ascending")])

    def st_start(self, symbol: str) -> date | None:
        """首次观测到 ST 的日期（TQ 只给当前状态，拿不到真实起始日）。"""
        rows = self.state_history(symbol).to_pylist()
        for row in rows:
            if row["is_st"]:
                return row["observed_on"]
        return None
