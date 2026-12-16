"""数据库统一入口：初始化目录库、读写行情数据、查询元数据。

应用层（services / 未来的数据源同步任务）只依赖本类，不直接碰 DuckDB/Parquet。

示例：
    from app.db import MarketStore

    store = MarketStore()
    store.write_bars("1d", rows)             # 写入日线，自动按年分区
    table = store.read_bars("1d", "600519.SH", start="2026-01-01")
    table.to_pylist()
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Iterable

import duckdb
import pyarrow as pa

from app.core.config import get_settings
from app.db import catalog
from app.db.calendar_store import CalendarStore
from app.db.datasets import (
    DATASETS,
    TIMEFRAME_ORDER,
    DatasetSpec,
    resolve_bar_spec,
)
from app.db.lake import WriteResult, query, read_dataset, write_dataset


class MarketStore:
    """本地行情数据库（DuckDB catalog + Parquet lake）。"""

    def __init__(self, data_dir: Path | str | None = None) -> None:
        root = Path(data_dir) if data_dir is not None else get_settings().data_dir
        self.data_dir: Path = root.resolve()
        self.catalog_path: Path = self.data_dir / "catalog.duckdb"
        self.lake_root: Path = self.data_dir / "market"
        # 双份冗余：按股票代码 / 按日期
        self.symbol_root: Path = self.lake_root / "by_symbol"
        self.date_root: Path = self.lake_root / "by_date"
        self._ready = False

    # ---- 初始化与状态 ----

    def initialize(self) -> dict[str, object]:
        """创建目录、目录库、元数据表与数据集视图；可重复调用。"""
        self.symbol_root.mkdir(parents=True, exist_ok=True)
        self.date_root.mkdir(parents=True, exist_ok=True)
        con = catalog.connect(self.catalog_path)
        try:
            catalog.init_catalog(con, self.lake_root)
        finally:
            con.close()
        self._ready = True

        return {
            "data_dir": str(self.data_dir),
            "catalog": str(self.catalog_path),
            "lake": str(self.lake_root),
            "by_symbol": str(self.symbol_root),
            "by_date": str(self.date_root),
            "datasets": {
                name: {
                    "description": spec.description,
                    "partition": spec.partition_unit,
                    "rows": 0,
                }
                for name, spec in DATASETS.items()
            },
        }

    def _ensure_initialized(self) -> None:
        if self._ready:
            return
        if not self.catalog_path.exists():
            self.initialize()
            return
        con = catalog.connect(self.catalog_path, read_only=True)
        try:
            row = con.execute(
                "SELECT value FROM schema_meta WHERE key = 'schema_version'"
            ).fetchone()
        finally:
            con.close()
        if not row or row[0] != catalog.SCHEMA_VERSION:
            self.initialize()
        else:
            self._ready = True

    @property
    def timeframes(self) -> tuple[str, ...]:
        return TIMEFRAME_ORDER

    def coverage(self, dataset: str | None = None) -> pa.Table:
        """查看各数据集/证券的数据覆盖情况。"""
        self._ensure_initialized()
        sql = (
            "SELECT dataset, symbol, start_ts, end_ts, row_count, file_count, updated_at "
            "FROM data_coverage"
        )
        params: list[object] = []
        if dataset:
            sql += " WHERE dataset = ?"
            params.append(dataset)
        sql += " ORDER BY dataset, symbol"
        return query(self.catalog_path, sql, params)

    def ingest_log(self, limit: int = 50) -> pa.Table:
        self._ensure_initialized()
        return query(
            self.catalog_path,
            "SELECT id, dataset, symbol, mode, started_at, finished_at, status, "
            "row_count, message FROM ingest_log ORDER BY id DESC LIMIT ?",
            [int(limit)],
        )

    # ---- K 线 ----

    def write_bars(
        self,
        timeframe: str,
        data: pa.Table | Iterable[dict],
        mode: str = "replace",
    ) -> WriteResult:
        """写入某个周期的 K 线（1m/5m/30m/1d/1w/1M）。"""
        spec = resolve_bar_spec(timeframe)
        self._ensure_initialized()
        return write_dataset(self.catalog_path, self.lake_root, spec, data, mode=mode)

    def read_bars(
        self,
        timeframe: str,
        symbol: str | None = None,
        symbols: list[str] | None = None,
        start: datetime | date | str | None = None,
        end: datetime | date | str | None = None,
        limit: int | None = None,
    ) -> pa.Table:
        """读取 K 线，按时间升序；未指定证券时返回全部。"""
        spec = resolve_bar_spec(timeframe)
        self._ensure_initialized()
        return read_dataset(
            self.catalog_path,
            self.lake_root,
            spec,
            symbol=symbol,
            symbols=symbols,
            start=start,
            end=end,
            limit=limit,
        )

    # ---- 分时 / 逐笔 ----

    def write_ticks(
        self,
        data: pa.Table | Iterable[dict],
        mode: str = "replace",
    ) -> WriteResult:
        self._ensure_initialized()
        return write_dataset(
            self.catalog_path, self.lake_root, DATASETS["ticks"], data, mode=mode
        )

    def read_ticks(
        self,
        symbol: str | None = None,
        start: datetime | date | str | None = None,
        end: datetime | date | str | None = None,
        limit: int | None = None,
    ) -> pa.Table:
        self._ensure_initialized()
        return read_dataset(
            self.catalog_path,
            self.lake_root,
            DATASETS["ticks"],
            symbol=symbol,
            start=start,
            end=end,
            limit=limit,
        )

    # ---- 每日其它数据 ----

    def write_daily_extra(
        self,
        data: pa.Table | Iterable[dict],
        mode: str = "replace",
    ) -> WriteResult:
        self._ensure_initialized()
        return write_dataset(
            self.catalog_path, self.lake_root, DATASETS["daily_extra"], data, mode=mode
        )

    def read_daily_extra(
        self,
        symbol: str | None = None,
        start: datetime | date | str | None = None,
        end: datetime | date | str | None = None,
        limit: int | None = None,
    ) -> pa.Table:
        self._ensure_initialized()
        return read_dataset(
            self.catalog_path,
            self.lake_root,
            DATASETS["daily_extra"],
            symbol=symbol,
            start=start,
            end=end,
            limit=limit,
        )

    # ---- 元数据 ----

    def upsert_securities(self, rows: list[dict]) -> int:
        self._ensure_initialized()
        con = catalog.connect(self.catalog_path)
        try:
            return catalog.upsert_securities(con, rows)
        finally:
            con.close()

    def upsert_trading_calendar(self, rows: list[dict]) -> int:
        self._ensure_initialized()
        con = catalog.connect(self.catalog_path)
        try:
            return catalog.upsert_trading_calendar(con, rows)
        finally:
            con.close()

    def upsert_adjust_factors(self, rows: list[dict]) -> int:
        self._ensure_initialized()
        con = catalog.connect(self.catalog_path)
        try:
            return catalog.upsert_adjust_factors(con, rows)
        finally:
            con.close()

    def upsert_security_attributes(self, rows: list[dict]) -> int:
        """写入证券扩展属性（新增字段无需改表）。"""
        self._ensure_initialized()
        con = catalog.connect(self.catalog_path)
        try:
            return catalog.upsert_security_attributes(con, rows)
        finally:
            con.close()

    def read_securities(self, symbol: str | None = None) -> pa.Table:
        self._ensure_initialized()
        sql = (
            "SELECT symbol, name, sec_type, exchange, board, industry, list_date, "
            "delist_date, is_active, extras, updated_at FROM securities"
        )
        params: list[object] = []
        if symbol:
            sql += " WHERE symbol = ?"
            params.append(symbol)
        sql += " ORDER BY symbol"
        return query(self.catalog_path, sql, params)

    def read_security_attributes(
        self,
        symbol: str | None = None,
        attr_key: str | None = None,
    ) -> pa.Table:
        self._ensure_initialized()
        sql = (
            "SELECT symbol, attr_key, attr_value, value_type, source, valid_from, "
            "valid_to, updated_at FROM security_attributes WHERE 1 = 1"
        )
        params: list[object] = []
        if symbol:
            sql += " AND symbol = ?"
            params.append(symbol)
        if attr_key:
            sql += " AND attr_key = ?"
            params.append(attr_key)
        sql += " ORDER BY symbol, attr_key"
        return query(self.catalog_path, sql, params)

    def read_security_attribute_history(
        self,
        symbol: str | None = None,
        attr_key: str | None = None,
    ) -> pa.Table:
        self._ensure_initialized()
        sql = (
            "SELECT symbol, attr_key, attr_value, value_type, source, valid_from, "
            "valid_to, updated_at FROM security_attribute_history WHERE 1 = 1"
        )
        params: list[object] = []
        if symbol:
            sql += " AND symbol = ?"
            params.append(symbol)
        if attr_key:
            sql += " AND attr_key = ?"
            params.append(attr_key)
        sql += " ORDER BY symbol, attr_key, valid_from"
        return query(self.catalog_path, sql, params)

    # ---- 回测友好接口 ----

    def query(self, sql: str, params: list[object] | None = None) -> pa.Table:
        """执行只读 SQL；可直接查视图（bars_1d、ticks、daily_extra 等）。"""
        self._ensure_initialized()
        return query(self.catalog_path, sql, params)

    def dataset_spec(self, name: str) -> DatasetSpec:
        try:
            return DATASETS[name]
        except KeyError as exc:
            raise ValueError(f"未知数据集 {name!r}") from exc

    def calendar_store(self) -> CalendarStore:
        """返回与当前数据目录配套的交易日历库（data/calendar/）。"""
        return CalendarStore(self.data_dir / "calendar")
