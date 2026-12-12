"""Parquet 数据湖读写：按时间分区，DuckDB 负责去重/排序/查询。

写入语义：
- replace（默认）：读取受影响分区已有数据，与新数据按主键去重后重写该分区，
  重复入库不会产生重复行，适合每日增量补数据。
- append：只追加新文件，不检查重复，适合一次性高速导入。

所有 Parquet 文件按 dataset 的 partition_unit 落在：
    <data_dir>/lake/<dataset>/year=YYYY[/month=MM[/day=DD]]/part-*.parquet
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
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from app.db.catalog import log_ingest, refresh_views
from app.db.datasets import DatasetSpec, partition_relpath

WriteMode = Literal["replace", "append"]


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


def _partition_paths(spec: DatasetSpec, table: pa.Table) -> list[str]:
    values = table.column(spec.time_column).to_pylist()
    paths: list[str] = []
    for value in values:
        if value is None:
            raise ValueError(f"数据集 {spec.name} 的时间列 {spec.time_column} 存在空值")
        paths.append(partition_relpath(spec, value))
    return paths


def _read_partition(directory: Path, spec: DatasetSpec) -> pa.Table | None:
    if not directory.is_dir() or not any(directory.glob("*.parquet")):
        return None
    table = ds.dataset(directory, format="parquet").to_table()
    return table.select(spec.columns).cast(spec.schema)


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


def _refresh_partition_stats(
    conn: duckdb.DuckDBPyConnection,
    lake_root: Path,
    spec: DatasetSpec,
    partitions: list[str],
) -> None:
    """只重算受影响分区的统计，再聚合到 data_coverage。

    每日增量写入通常只涉及 1 个分区，避免扫描整个数据集。
    """
    affected_symbols: set[str] = set()
    time_column = spec.time_column
    if time_column == "trade_date":
        min_expr = f"min(CAST({time_column} AS TIMESTAMP))"
        max_expr = f"max(CAST({time_column} AS TIMESTAMP))"
    else:
        min_expr = f"min({time_column})"
        max_expr = f"max({time_column})"

    for partition in sorted(set(partitions)):
        old_symbols = [
            row[0]
            for row in conn.execute(
                "SELECT symbol FROM partition_stats WHERE dataset = ? AND partition_key = ?",
                [spec.name, partition],
            ).fetchall()
        ]
        affected_symbols.update(old_symbols)
        conn.execute(
            "DELETE FROM partition_stats WHERE dataset = ? AND partition_key = ?",
            [spec.name, partition],
        )

        glob = (lake_root / spec.name / partition / "*.parquet").as_posix()
        glob = glob.replace("'", "''")
        rows = conn.execute(
            f"SELECT symbol, {min_expr}, {max_expr}, count(*), count(DISTINCT filename) "
            f"FROM read_parquet('{glob}', filename = true) GROUP BY symbol"
        ).fetchall()
        for symbol, start_ts, end_ts, row_count, file_count in rows:
            affected_symbols.add(symbol)
            conn.execute(
                "INSERT INTO partition_stats "
                "(dataset, partition_key, symbol, start_ts, end_ts, row_count, file_count, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, current_timestamp)",
                [spec.name, partition, symbol, start_ts, end_ts, int(row_count), int(file_count)],
            )

    if not affected_symbols:
        return
    symbols = sorted(affected_symbols)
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
    """写入一个数据集，返回写入统计。"""
    if mode not in ("replace", "append"):
        raise ValueError(f"不支持的写入模式：{mode!r}（可选 replace / append）")

    table = _to_table(data, spec)
    if table.num_rows == 0:
        return WriteResult(dataset=spec.name, rows=0)

    partition_paths = _partition_paths(spec, table)
    symbols = sorted(set(table.column("symbol").to_pylist()))
    started_at = datetime.now()
    touched: list[str] = []
    had_files = _dataset_has_files(lake_root, spec)

    try:
        for partition in sorted(set(partition_paths)):
            mask = pa.array([p == partition for p in partition_paths])
            chunk = table.filter(mask)
            directory = lake_root / spec.name / partition
            touched.append(partition)

            if mode == "append":
                stamp = datetime.now().strftime("%Y%m%d%H%M%S")
                filename = f"part-{stamp}-{uuid.uuid4().hex[:6]}.parquet"
                _write_parquet(chunk, directory, filename)
                continue

            existing = _read_partition(directory, spec)
            if existing is not None:
                existing = existing.append_column(
                    "_seq", pa.array([0] * existing.num_rows, type=pa.int64())
                )
                chunk = chunk.append_column(
                    "_seq", pa.array([1] * chunk.num_rows, type=pa.int64())
                )
                chunk = _dedupe(pa.concat_tables([existing, chunk]), spec)
            else:
                chunk = chunk.sort_by([(c, "ascending") for c in spec.key_columns])
            _write_parquet(chunk, directory, "part-00000.parquet")

        conn = duckdb.connect(str(db_path))
        try:
            if not had_files:
                refresh_views(conn, lake_root)
            _refresh_partition_stats(conn, lake_root, spec, touched)
            log_ingest(
                conn,
                dataset=spec.name,
                symbol=None,
                mode=mode,
                status="success",
                row_count=table.num_rows,
                started_at=started_at,
                message=f"symbols={len(symbols)}, partitions={len(touched)}",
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
    directory = lake_root / spec.name
    return directory.is_dir() and any(directory.rglob("*.parquet"))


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
