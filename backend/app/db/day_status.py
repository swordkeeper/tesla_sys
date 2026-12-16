"""入库日状态：标记某数据集某交易日的数据是否下载完整。

文件：``<data_dir>/market/_status/days.parquet``（不进入双份数据树，只存状态）。

状态含义：
- ``partial``：盘中下载，当天数据不完整（如 15:00 前只到当前时刻）；
- ``complete``：该交易日数据已完整入库；
- ``empty``：当天对待定证券都无数据（如全部停牌）。
"""

from __future__ import annotations

import os
import uuid
from datetime import date, datetime
from pathlib import Path

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from app.core.config import get_settings

TS_TYPE = pa.timestamp("ms")

STATUS_SCHEMA = pa.schema(
    [
        pa.field("dataset", pa.string(), nullable=False),
        pa.field("trade_date", pa.date32(), nullable=False),
        pa.field("state", pa.string(), nullable=False),  # partial / complete / empty
        pa.field("rows", pa.int64()),
        pa.field("symbols", pa.int64()),
        pa.field("note", pa.string()),
        pa.field("updated_at", TS_TYPE),
    ]
)


def _atomic_write(table: pa.Table, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    pq.write_table(table, temp, compression="zstd")
    os.replace(temp, path)


def _read(path: Path) -> pa.Table:
    if not path.is_file():
        return STATUS_SCHEMA.empty_table()
    return pq.read_table(path).cast(STATUS_SCHEMA)


class DayStatusStore:
    """按（数据集, 交易日）记录完整度的轻量状态表。"""

    def __init__(self, data_dir: Path | str | None = None) -> None:
        root = Path(data_dir) if data_dir is not None else get_settings().data_dir
        self.path = Path(root).resolve() / "market" / "_status" / "days.parquet"

    def mark(
        self,
        dataset: str,
        trade_date: date,
        state: str,
        rows: int = 0,
        symbols: int = 0,
        note: str | None = None,
    ) -> None:
        """写入/更新某天某数据集的状态。"""
        table = _read(self.path)
        mask = pc.and_(
            pc.equal(table.column("dataset"), pa.scalar(dataset)),
            pc.equal(table.column("trade_date"), pa.scalar(trade_date, pa.date32())),
        )
        keep = table.filter(pc.invert(mask))
        row = {
            "dataset": dataset,
            "trade_date": trade_date,
            "state": state,
            "rows": int(rows),
            "symbols": int(symbols),
            "note": note,
            "updated_at": datetime.now(),
        }
        merged = pa.concat_tables([keep, pa.Table.from_pylist([row], schema=STATUS_SCHEMA)])
        _atomic_write(
            merged.sort_by([("dataset", "ascending"), ("trade_date", "ascending")]),
            self.path,
        )

    def get(self, dataset: str | None = None, trade_date: date | None = None) -> list[dict]:
        table = _read(self.path)
        if dataset:
            table = table.filter(pc.equal(table.column("dataset"), pa.scalar(dataset)))
        if trade_date:
            table = table.filter(
                pc.equal(table.column("trade_date"), pa.scalar(trade_date, pa.date32()))
            )
        return table.sort_by(
            [("dataset", "ascending"), ("trade_date", "ascending")]
        ).to_pylist()

    def partial_days(self, dataset: str | None = None) -> list[dict]:
        rows = self.get(dataset)
        return [row for row in rows if row["state"] == "partial"]
