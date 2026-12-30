"""DuckDB 目录库（catalog）：元数据表 + 各数据集的查询视图。

catalog.duckdb 只存"小而重要"的东西：证券基础信息、交易日历、复权因子、
数据覆盖情况、入库日志。行情明细不放这里，统一放 Parquet 数据湖。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path

import duckdb
import pyarrow as pa

from app.db.datasets import DATASET_DIRS, DATASETS, SYMBOL_DIR

SCHEMA_VERSION = "4"

_DDL = [
    """
    CREATE TABLE IF NOT EXISTS schema_meta (
        key VARCHAR PRIMARY KEY,
        value VARCHAR,
        updated_at TIMESTAMP DEFAULT current_timestamp
    )
    """,
    # 证券基础信息：股票/指数/ETF 共用，sec_type 区分
    """
    CREATE TABLE IF NOT EXISTS securities (
        symbol VARCHAR PRIMARY KEY,          -- 600519.SH / 000001.SZ / 000300.SH
        name VARCHAR NOT NULL,
        sec_type VARCHAR NOT NULL DEFAULT 'stock',  -- stock / index / etf / fund
        exchange VARCHAR NOT NULL,           -- SH / SZ / BJ
        board VARCHAR,                       -- 主板 / 创业板 / 科创板 / 北交所
        industry VARCHAR,
        list_date DATE,
        delist_date DATE,
        is_active BOOLEAN DEFAULT TRUE,
        extras VARCHAR,                      -- 预留：零散/试验性字段（JSON 文本）
        updated_at TIMESTAMP DEFAULT current_timestamp
    )
    """,
    # 证券扩展属性：新增字段不用改表，按 symbol + attr_key 存，支持类型与来源
    """
    CREATE TABLE IF NOT EXISTS security_attributes (
        symbol VARCHAR NOT NULL,
        attr_key VARCHAR NOT NULL,            -- 如 concept / index_member / shareholder
        attr_value VARCHAR,                   -- 统一存字符串；多值或复杂结构存 JSON 文本
        value_type VARCHAR NOT NULL DEFAULT 'string',  -- string / number / bool / date / json
        source VARCHAR,                       -- 数据来源
        valid_from DATE,
        valid_to DATE,
        updated_at TIMESTAMP DEFAULT current_timestamp,
        PRIMARY KEY (symbol, attr_key)
    )
    """,
    # 属性历史：同一属性按生效日期保留多版本，解决"股票信息每天变化"的追溯问题
    """
    CREATE TABLE IF NOT EXISTS security_attribute_history (
        symbol VARCHAR NOT NULL,
        attr_key VARCHAR NOT NULL,
        attr_value VARCHAR,
        value_type VARCHAR NOT NULL DEFAULT 'string',
        source VARCHAR,
        valid_from DATE NOT NULL,
        valid_to DATE,
        updated_at TIMESTAMP DEFAULT current_timestamp,
        PRIMARY KEY (symbol, attr_key, valid_from)
    )
    """,
    # 交易日历：判断某天是否开市、前后交易日
    """
    CREATE TABLE IF NOT EXISTS trading_calendar (
        trade_date DATE PRIMARY KEY,
        is_open BOOLEAN NOT NULL,
        prev_trade_date DATE,
        next_trade_date DATE
    )
    """,
    # 复权因子：行情明细只存原始价，回测时按需复权
    """
    CREATE TABLE IF NOT EXISTS adjust_factors (
        symbol VARCHAR NOT NULL,
        trade_date DATE NOT NULL,
        adj_factor DOUBLE NOT NULL,          -- 后复权因子
        PRIMARY KEY (symbol, trade_date)
    )
    """,
    # 数据覆盖情况：每个数据集、每只证券已有哪些时间范围（由 partition_stats 聚合）
    """
    CREATE TABLE IF NOT EXISTS data_coverage (
        dataset VARCHAR NOT NULL,
        symbol VARCHAR NOT NULL,
        start_ts TIMESTAMP,
        end_ts TIMESTAMP,
        row_count BIGINT NOT NULL DEFAULT 0,
        file_count INTEGER NOT NULL DEFAULT 0,
        updated_at TIMESTAMP DEFAULT current_timestamp,
        PRIMARY KEY (dataset, symbol)
    )
    """,
    # 分区级统计：每日增量只重算受影响分区，避免每次扫描整个数据集
    """
    CREATE TABLE IF NOT EXISTS partition_stats (
        dataset VARCHAR NOT NULL,
        partition_key VARCHAR NOT NULL,      -- 如 year=2026/month=12/day=11
        symbol VARCHAR NOT NULL,
        start_ts TIMESTAMP,
        end_ts TIMESTAMP,
        row_count BIGINT NOT NULL DEFAULT 0,
        file_count INTEGER NOT NULL DEFAULT 0,
        updated_at TIMESTAMP DEFAULT current_timestamp,
        PRIMARY KEY (dataset, partition_key, symbol)
    )
    """,
    "CREATE SEQUENCE IF NOT EXISTS ingest_log_id_seq START 1",
    # 入库日志：每次写入都留痕，便于排查重复/缺失
    """
    CREATE TABLE IF NOT EXISTS ingest_log (
        id BIGINT PRIMARY KEY,
        dataset VARCHAR NOT NULL,
        symbol VARCHAR,
        mode VARCHAR,
        started_at TIMESTAMP NOT NULL,
        finished_at TIMESTAMP,
        status VARCHAR NOT NULL,             -- running / success / failed
        row_count BIGINT DEFAULT 0,
        message VARCHAR
    )
    """,
]

_SECURITIES_COLUMNS = (
    "symbol",
    "name",
    "sec_type",
    "exchange",
    "board",
    "industry",
    "list_date",
    "delist_date",
    "is_active",
    "extras",
)
_SECURITIES_SCHEMA = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("name", pa.string(), nullable=False),
        pa.field("sec_type", pa.string()),
        pa.field("exchange", pa.string()),
        pa.field("board", pa.string()),
        pa.field("industry", pa.string()),
        pa.field("list_date", pa.date32()),
        pa.field("delist_date", pa.date32()),
        pa.field("is_active", pa.bool_()),
        pa.field("extras", pa.string()),
    ]
)

_ATTRIBUTE_COLUMNS = (
    "symbol",
    "attr_key",
    "attr_value",
    "value_type",
    "source",
    "valid_from",
    "valid_to",
)
_ATTRIBUTE_SCHEMA = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("attr_key", pa.string(), nullable=False),
        pa.field("attr_value", pa.string()),
        pa.field("value_type", pa.string()),
        pa.field("source", pa.string()),
        pa.field("valid_from", pa.date32()),
        pa.field("valid_to", pa.date32()),
    ]
)
_ATTRIBUTE_HISTORY_TABLE = "security_attribute_history"

_CALENDAR_COLUMNS = ("trade_date", "is_open", "prev_trade_date", "next_trade_date")
_CALENDAR_SCHEMA = pa.schema(
    [
        pa.field("trade_date", pa.date32(), nullable=False),
        pa.field("is_open", pa.bool_(), nullable=False),
        pa.field("prev_trade_date", pa.date32()),
        pa.field("next_trade_date", pa.date32()),
    ]
)

_ADJUST_COLUMNS = ("symbol", "trade_date", "adj_factor")
_ADJUST_SCHEMA = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("trade_date", pa.date32(), nullable=False),
        pa.field("adj_factor", pa.float64(), nullable=False),
    ]
)


def connect(db_path: Path, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """打开目录库连接；调用方负责关闭。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return duckdb.connect(str(db_path), read_only=read_only)


def init_catalog(conn: duckdb.DuckDBPyConnection, lake_root: Path) -> None:
    """建表、建视图、写 schema 版本；可重复执行。"""
    for ddl in _DDL:
        conn.execute(ddl)
    _migrate(conn)
    refresh_views(conn, lake_root)
    conn.execute(
        "INSERT OR REPLACE INTO schema_meta (key, value, updated_at) "
        "VALUES ('schema_version', ?, current_timestamp)",
        [SCHEMA_VERSION],
    )


def _migrate(conn: duckdb.DuckDBPyConnection) -> None:
    """对已有库做向前兼容的增量迁移；每条语句都必须可重复执行。"""
    # v1 -> v2：证券主表增加 extras，新增 security_attributes 扩展属性表
    conn.execute("ALTER TABLE securities ADD COLUMN IF NOT EXISTS extras VARCHAR")
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS security_attributes (
            symbol VARCHAR NOT NULL,
            attr_key VARCHAR NOT NULL,
            attr_value VARCHAR,
            value_type VARCHAR NOT NULL DEFAULT 'string',
            source VARCHAR,
            valid_from DATE,
            valid_to DATE,
            updated_at TIMESTAMP DEFAULT current_timestamp,
            PRIMARY KEY (symbol, attr_key)
        )
        """
    )


def _dataset_has_files(lake_root: Path, name: str) -> bool:
    root = lake_root / SYMBOL_DIR
    return root.is_dir() and any(root.glob(f"*/{DATASET_DIRS[name]}/*.parquet"))


def _empty_table_name(name: str) -> str:
    return f"_empty_{name}"


def refresh_views(conn: duckdb.DuckDBPyConnection, lake_root: Path) -> None:
    """为每个数据集创建/刷新 DuckDB 视图。

    有 Parquet 文件时直接扫描数据湖；还没有数据时挂到同结构的空表上，
    保证任何时刻 `SELECT ... FROM bars_1d` 都能执行（只是 0 行）。
    """
    for spec in DATASETS.values():
        if not _dataset_has_files(lake_root, spec.name):
            conn.register("_schema_tmp", spec.schema.empty_table())
            try:
                conn.execute(
                    f"CREATE TABLE IF NOT EXISTS {_empty_table_name(spec.name)} "
                    f"AS SELECT * FROM _schema_tmp"
                )
            finally:
                conn.unregister("_schema_tmp")
            conn.execute(
                f"CREATE OR REPLACE VIEW {spec.name} AS "
                f"SELECT * FROM {_empty_table_name(spec.name)} WHERE false"
            )
            continue

        glob = (
            lake_root / SYMBOL_DIR / "*" / DATASET_DIRS[spec.name] / "*.parquet"
        ).as_posix()
        glob = glob.replace("'", "''")
        columns = ", ".join(f'"{c}"' for c in spec.columns)
        conn.execute(
            f"CREATE OR REPLACE VIEW {spec.name} AS "
            f"SELECT {columns} FROM read_parquet('{glob}')"
        )


def _upsert(
    conn: duckdb.DuckDBPyConnection,
    table_name: str,
    columns: tuple[str, ...],
    schema: pa.Schema,
    rows: list[dict],
) -> int:
    if not rows:
        return 0
    data = pa.Table.from_pylist(rows, schema=schema)
    conn.register("_upsert_rows", data)
    try:
        column_sql = ", ".join(columns)
        conn.execute(
            f"INSERT OR REPLACE INTO {table_name} ({column_sql}) "
            f"SELECT {column_sql} FROM _upsert_rows"
        )
    finally:
        conn.unregister("_upsert_rows")
    return len(rows)


def upsert_securities(conn: duckdb.DuckDBPyConnection, rows: list[dict]) -> int:
    return _upsert(conn, "securities", _SECURITIES_COLUMNS, _SECURITIES_SCHEMA, rows)


def upsert_trading_calendar(conn: duckdb.DuckDBPyConnection, rows: list[dict]) -> int:
    return _upsert(conn, "trading_calendar", _CALENDAR_COLUMNS, _CALENDAR_SCHEMA, rows)


def upsert_adjust_factors(conn: duckdb.DuckDBPyConnection, rows: list[dict]) -> int:
    return _upsert(conn, "adjust_factors", _ADJUST_COLUMNS, _ADJUST_SCHEMA, rows)


def upsert_security_attributes(conn: duckdb.DuckDBPyConnection, rows: list[dict]) -> int:
    """写当前值，同时追加/更新历史版本（按 valid_from 区分）。"""
    count = _upsert(conn, "security_attributes", _ATTRIBUTE_COLUMNS, _ATTRIBUTE_SCHEMA, rows)
    if not rows:
        return count
    data = pa.Table.from_pylist(rows, schema=_ATTRIBUTE_SCHEMA)
    conn.register("_attribute_rows", data)
    try:
        conn.execute(
            f"INSERT OR REPLACE INTO {_ATTRIBUTE_HISTORY_TABLE} "
            "(symbol, attr_key, attr_value, value_type, source, valid_from, valid_to, updated_at) "
            "SELECT symbol, attr_key, attr_value, value_type, source, "
            "COALESCE(valid_from, DATE '1970-01-01'), valid_to, current_timestamp "
            "FROM _attribute_rows"
        )
    finally:
        conn.unregister("_attribute_rows")
    return count


def log_ingest(
    conn: duckdb.DuckDBPyConnection,
    dataset: str,
    symbol: str | None,
    mode: str,
    status: str,
    row_count: int,
    started_at: datetime,
    message: str | None = None,
) -> None:
    conn.execute(
        "INSERT INTO ingest_log "
        "(id, dataset, symbol, mode, started_at, finished_at, status, row_count, message) "
        "VALUES (nextval('ingest_log_id_seq'), ?, ?, ?, ?, current_timestamp, ?, ?, ?)",
        [dataset, symbol, mode, started_at, status, row_count, message],
    )
