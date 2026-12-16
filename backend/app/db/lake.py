"""Parquet 数据湖读写：双份冗余存储，DuckDB 负责去重/排序/查询。

存储两种组织方式（同一份数据各存一份，互为冗余）：

1. 按股票代码（便于研究单只个股的全部历史）
    <data_dir>/market/by_symbol/<symbol>/<周期>/<文件>.parquet
    例：by_symbol/600519.SH/1d/2026.parquet、by_symbol/600519.SH/ticks/2026-12-11.parquet

2. 按日期（便于横向对比某天/某段行情的全市场）
    <data_dir>/market/by_date/YYYY/MM/DD/<symbol>/<周期>.parquet
    例：by_date/2026/12/11/600519.SH/1d.parquet

文件粒度：分钟/分时按交易日一天一个文件，日线按月、周月线按年一个文件。

写入语义：
- replace（默认）：读取受影响文件已有数据，与新数据按主键去重后重写，重复入库不会产生重复行。
- append：只追加新文件，不检查重复，适合一次性高速导入。
"""

from __future__ import annotations

import os
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Iterable, Literal

import duckdb
import pyarrow as pa
import pyarrow.parquet as pq

from app.db.catalog import log_ingest, refresh_views
from app.db.datasets import (
    DATE_DIR,
    DATASET_DIRS,
    SYMBOL_DIR,
    DatasetSpec,
    bucket_name,
)

WriteMode = Literal["replace", "append"]

# partition_stats 中"按股票"统计的固定分片键
STAT_PARTITION = "by_symbol"


@dataclass
class WriteResult:
    dataset: str
    rows: int
    partitions: list[str] = field(default_factory=list)
    symbols: list[str] = field(default_factory=list)


def _to_table(data: pa.Table | Iterable[dict], spec: DatasetSpec) -> pa.Table:
    """统一转成符合数据集 schema 的 Arrow Table。"""
    if isinstance(data, pa.Table):
        table = data
    elif hasattr(data, "to_arrow"):  # pandas / polars DataFrame，可选支持
        table = data.to_arrow()
    else:
        table = pa.Table.from_pylist(list(data), schema=spec.schema)

    missing = [c for c in spec.columns if c not in table.column_names]
    if missing:
        raise ValueError(f"数据集 {spec.name} 缺少列：{missing}")
    return table.select(spec.columns).cast(spec.schema)


def _key_columns(spec: DatasetSpec) -> list[tuple[str, str]]:
    return [(column, "ascending") for column in spec.key_columns]


def _as_datetime(value: datetime | date) -> datetime:
    if isinstance(value, datetime):
        return value
    return datetime(value.year, value.month, value.day)


def _read_file(path: Path, spec: DatasetSpec) -> pa.Table | None:
    if not path.is_file():
        return None
    return pq.read_table(path).select(spec.columns).cast(spec.schema)


def _dedupe(table: pa.Table, spec: DatasetSpec) -> pa.Table:
    """按主键去重（同键保留 _seq 大的，即新数据），并按键排序。"""
    columns = ", ".join(f'"{c}"' for c in spec.columns)
    keys = ", ".join(f'"{c}"' for c in spec.key_columns)
    con = duckdb.connect()
    try:
        con.register("t", table)
        result = (
            con.sql(
                f"SELECT {columns} FROM t "
                f"QUALIFY row_number() OVER (PARTITION BY {keys} ORDER BY _seq DESC) = 1 "
                f"ORDER BY {keys}"
            )
            .to_arrow_table()
        )
    finally:
        con.close()
    return result.cast(spec.schema)


def _write_parquet(table: pa.Table, directory: Path, filename: str) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    final_path = directory / filename
    temp_path = directory / f".{filename}.{uuid.uuid4().hex}.tmp"
    pq.write_table(table, temp_path, compression="zstd")
    os.replace(temp_path, final_path)
    return final_path


def _merge_write(path: Path, chunk: pa.Table, spec: DatasetSpec, mode: WriteMode) -> None:
    """把一个分组的数据写入目标文件：replace 去重合并，append 另起文件。"""
    if mode == "append":
        stamp = datetime.now().strftime("%Y%m%d%H%M%S")
        _write_parquet(
            chunk.sort_by(_key_columns(spec)),
            path.parent,
            f"part-{stamp}-{uuid.uuid4().hex[:6]}.parquet",
        )
        return

    existing = _read_file(path, spec)
    if existing is not None and existing.num_rows:
        existing = existing.append_column(
            "_seq", pa.array([0] * existing.num_rows, type=pa.int64())
        )
        chunk = chunk.append_column("_seq", pa.array([1] * chunk.num_rows, type=pa.int64()))
        merged = _dedupe(pa.concat_tables([existing, chunk]), spec)
    else:
        merged = chunk.sort_by(_key_columns(spec))
    _write_parquet(merged, path.parent, path.name)


# ---- 双份写入 ----


def _write_symbol_tree(lake_root: Path, spec: DatasetSpec, table: pa.Table, mode: WriteMode) -> list[str]:
    """按股票代码写一份：<root>/<symbol>/<周期>/<桶文件>。"""
    root = lake_root / SYMBOL_DIR
    period_dir = DATASET_DIRS[spec.name]
    symbols = table.column("symbol").to_pylist()
    times = [_as_datetime(value) for value in table.column(spec.time_column).to_pylist()]

    groups: dict[tuple[str, str], list[int]] = {}
    for i, (symbol, ts) in enumerate(zip(symbols, times)):
        groups.setdefault((symbol, bucket_name(spec, ts)), []).append(i)

    partitions: list[str] = []
    for (symbol, filename), indices in groups.items():
        chunk = table.take(pa.array(indices, type=pa.int64()))
        _merge_write(root / symbol / period_dir / filename, chunk, spec, mode)
        partitions.append(f"{symbol}/{period_dir}/{filename}")
    return partitions


def _write_date_tree(lake_root: Path, spec: DatasetSpec, table: pa.Table, mode: WriteMode) -> list[str]:
    """按日期再写一份：<root>/YYYY/MM/DD/<symbol>/<周期>.parquet。"""
    root = lake_root / DATE_DIR
    symbols = table.column("symbol").to_pylist()
    times = [_as_datetime(value) for value in table.column(spec.time_column).to_pylist()]
    period_dir = DATASET_DIRS[spec.name]

    groups: dict[tuple[int, int, int, str], list[int]] = {}
    for i, (symbol, ts) in enumerate(zip(symbols, times)):
        groups.setdefault((ts.year, ts.month, ts.day, symbol), []).append(i)

    paths: list[str] = []
    for (year, month, day, symbol), indices in groups.items():
        chunk = table.take(pa.array(indices, type=pa.int64()))
        directory = root / f"{year:04d}" / f"{month:02d}" / f"{day:02d}" / symbol
        _merge_write(directory / f"{period_dir}.parquet", chunk, spec, mode)
        paths.append(f"{year:04d}/{month:02d}/{day:02d}/{symbol}/{period_dir}.parquet")
    return paths


# ---- 覆盖统计 ----


def _refresh_symbol_stats(
    conn: duckdb.DuckDBPyConnection,
    lake_root: Path,
    spec: DatasetSpec,
    symbols: list[str],
) -> None:
    """按股票重算覆盖统计（每只证券一行），再聚合到 data_coverage。"""
    if not symbols:
        return

    time_column = spec.time_column
    if time_column == "trade_date":
        min_expr = f"min(CAST({time_column} AS TIMESTAMP))"
        max_expr = f"max(CAST({time_column} AS TIMESTAMP))"
    else:
        min_expr = f"min({time_column})"
        max_expr = f"max({time_column})"

    root = lake_root / SYMBOL_DIR
    period_dir = DATASET_DIRS[spec.name]
    for symbol in symbols:
        glob = (root / symbol / period_dir / "*.parquet").as_posix().replace("'", "''")
        row = conn.execute(
            f"SELECT {min_expr}, {max_expr}, count(*), count(DISTINCT filename) "
            f"FROM read_parquet('{glob}', filename = true)"
        ).fetchone()
        conn.execute(
            "DELETE FROM partition_stats WHERE dataset = ? AND symbol = ?",
            [spec.name, symbol],
        )
        if not row or not row[2]:
            continue
        conn.execute(
            "INSERT INTO partition_stats "
            "(dataset, partition_key, symbol, start_ts, end_ts, row_count, file_count, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, current_timestamp)",
            [spec.name, STAT_PARTITION, symbol, row[0], row[1], int(row[2]), int(row[3])],
        )

    placeholders = ", ".join("?" for _ in symbols)
    conn.execute(
        f"DELETE FROM data_coverage WHERE dataset = ? AND symbol IN ({placeholders})",
        [spec.name, *symbols],
    )
    conn.execute(
        f"INSERT INTO data_coverage "
        "(dataset, symbol, start_ts, end_ts, row_count, file_count, updated_at) "
        f"SELECT dataset, symbol, min(start_ts), max(end_ts), sum(row_count), "
        f"sum(file_count), current_timestamp FROM partition_stats "
        f"WHERE dataset = ? AND symbol IN ({placeholders}) GROUP BY dataset, symbol",
        [spec.name, *symbols],
    )


def write_dataset(
    db_path: Path,
    lake_root: Path,
    spec: DatasetSpec,
    data: pa.Table | Iterable[dict],
    mode: WriteMode = "replace",
) -> WriteResult:
    """写入一个数据集（按股票 + 按日期各存一份），返回写入统计。"""
    if mode not in ("replace", "append"):
        raise ValueError(f"不支持的写入模式：{mode!r}（可选 replace / append）")

    table = _to_table(data, spec)
    if table.num_rows == 0:
        return WriteResult(dataset=spec.name, rows=0)

    symbols = sorted(set(table.column("symbol").to_pylist()))
    started_at = datetime.now()
    touched: list[str] = []
    had_files = _dataset_has_files(lake_root, spec)

    try:
        touched.extend(_write_symbol_tree(lake_root, spec, table, mode))
        touched.extend(_write_date_tree(lake_root, spec, table, mode))

        conn = duckdb.connect(str(db_path))
        try:
            if not had_files:
                refresh_views(conn, lake_root)
            _refresh_symbol_stats(conn, lake_root, spec, symbols)
            log_ingest(
                conn,
                dataset=spec.name,
                symbol=None,
                mode=mode,
                status="success",
                row_count=table.num_rows,
                started_at=started_at,
                message=f"symbols={len(symbols)}, files={len(touched)}",
            )
        finally:
            conn.close()
    except Exception as exc:
        try:
            conn = duckdb.connect(str(db_path))
            try:
                log_ingest(
                    conn,
                    dataset=spec.name,
                    symbol=None,
                    mode=mode,
                    status="failed",
                    row_count=0,
                    started_at=started_at,
                    message=str(exc)[:1000],
                )
            finally:
                conn.close()
        except Exception:  # 日志失败不掩盖原始异常
            pass
        raise

    return WriteResult(
        dataset=spec.name,
        rows=table.num_rows,
        partitions=touched,
        symbols=symbols,
    )


def _dataset_has_files(lake_root: Path, spec: DatasetSpec) -> bool:
    root = lake_root / SYMBOL_DIR
    return root.is_dir() and any(root.glob(f"*/{DATASET_DIRS[spec.name]}/*.parquet"))


def read_dataset(
    db_path: Path,
    lake_root: Path,
    spec: DatasetSpec,
    symbol: str | None = None,
    symbols: list[str] | None = None,
    start: datetime | date | str | None = None,
    end: datetime | date | str | None = None,
    limit: int | None = None,
) -> pa.Table:
    """按证券与时间范围读取数据；无数据时返回同结构的空表。"""
    if not _dataset_has_files(lake_root, spec):
        return spec.schema.empty_table()

    columns = ", ".join(f'"{c}"' for c in spec.columns)
    time_column = spec.time_column
    sql = f"SELECT {columns} FROM {spec.name} WHERE 1 = 1"
    params: list[object] = []

    if symbol:
        sql += " AND symbol = ?"
        params.append(symbol)
    elif symbols:
        placeholders = ", ".join("?" for _ in symbols)
        sql += f" AND symbol IN ({placeholders})"
        params.extend(symbols)
    if start is not None:
        sql += f" AND {time_column} >= ?"
        params.append(start)
    if end is not None:
        sql += f" AND {time_column} <= ?"
        params.append(end)

    sql += f" ORDER BY {time_column}"
    if limit is not None:
        sql += f" LIMIT {int(limit)}"

    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return con.sql(sql, params=params).to_arrow_table().cast(spec.schema)
    finally:
        con.close()


def query(db_path: Path, sql: str, params: list[object] | None = None) -> pa.Table:
    """在目录库上执行任意只读 SQL（回测时可直接用 SQL 做窗口/聚合）。"""
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return con.sql(sql, params=params or []).to_arrow_table()
    finally:
        con.close()
