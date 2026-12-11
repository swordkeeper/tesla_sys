"""数据库数据集定义：表结构、分区方式、主键与时间列。

存储模型：DuckDB 目录库（元数据/查询视图） + Parquet 数据湖（行情明细）。
每个数据集是一组按时间分区的 Parquet 文件，DuckDB 通过视图直接查询。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from typing import Literal

import pyarrow as pa

PartitionUnit = Literal["day", "month", "year"]

# A 股行情时间统一使用北京时间（naive，不带时区），避免本地时区差异
TS_TYPE = pa.timestamp("ms")

# 各类 K 线的标准列：原始价（不复权），复权因子单独存 adjust_factors 表
BAR_SCHEMA = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("ts", TS_TYPE, nullable=False),
        pa.field("open", pa.float64()),
        pa.field("high", pa.float64()),
        pa.field("low", pa.float64()),
        pa.field("close", pa.float64()),
        pa.field("pre_close", pa.float64()),  # 前收（日线及以下更常用）
        pa.field("volume", pa.float64()),  # 成交量（股/份）
        pa.field("amount", pa.float64()),  # 成交额（元）
        pa.field("trade_count", pa.int64()),  # 成交笔数（源有则填）
        pa.field("vwap", pa.float64()),  # 均价（源有则填）
    ]
)

# 分时/逐笔快照：每个时间点的价格与成交，盘口字段可选
TICK_SCHEMA = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("ts", TS_TYPE, nullable=False),
        pa.field("price", pa.float64(), nullable=False),
        pa.field("volume", pa.float64()),
        pa.field("amount", pa.float64()),
        pa.field("direction", pa.string()),  # B / S / N（中性）
        pa.field("bid1", pa.float64()),
        pa.field("ask1", pa.float64()),
        pa.field("bid1_volume", pa.float64()),
        pa.field("ask1_volume", pa.float64()),
    ]
)

# 每日其它数据：估值、市值、换手等；未列出的指标统一放 extras(JSON 字符串)
DAILY_EXTRA_SCHEMA = pa.schema(
    [
        pa.field("symbol", pa.string(), nullable=False),
        pa.field("trade_date", pa.date32(), nullable=False),
        pa.field("turnover_rate", pa.float64()),  # 换手率 %
        pa.field("volume_ratio", pa.float64()),  # 量比
        pa.field("pe_ttm", pa.float64()),  # 市盈率 TTM
        pa.field("pb", pa.float64()),  # 市净率
        pa.field("ps_ttm", pa.float64()),  # 市销率 TTM
        pa.field("total_mv", pa.float64()),  # 总市值（元）
        pa.field("circ_mv", pa.float64()),  # 流通市值（元）
        pa.field("dividend_yield", pa.float64()),  # 股息率 %
        pa.field("extras", pa.string()),  # 扩展指标 JSON，如 {"north_net_inflow": 123.4}
    ]
)


@dataclass(frozen=True)
class DatasetSpec:
    """一个 Parquet 数据集的完整定义。"""

    name: str
    description: str
    schema: pa.Schema
    time_column: str
    key_columns: tuple[str, ...]
    partition_unit: PartitionUnit

    @property
    def columns(self) -> list[str]:
        return self.schema.names


BAR_DATASETS: dict[str, DatasetSpec] = {
    "bars_1m": DatasetSpec(
        name="bars_1m",
        description="1 分钟 K 线",
        schema=BAR_SCHEMA,
        time_column="ts",
        key_columns=("symbol", "ts"),
        partition_unit="month",
    ),
    "bars_5m": DatasetSpec(
        name="bars_5m",
        description="5 分钟 K 线",
        schema=BAR_SCHEMA,
        time_column="ts",
        key_columns=("symbol", "ts"),
        partition_unit="month",
    ),
    "bars_30m": DatasetSpec(
        name="bars_30m",
        description="30 分钟 K 线",
        schema=BAR_SCHEMA,
        time_column="ts",
        key_columns=("symbol", "ts"),
        partition_unit="month",
    ),
    "bars_1d": DatasetSpec(
        name="bars_1d",
        description="日 K 线",
        schema=BAR_SCHEMA,
        time_column="ts",
        key_columns=("symbol", "ts"),
        partition_unit="year",
    ),
    "bars_1w": DatasetSpec(
        name="bars_1w",
        description="周 K 线",
        schema=BAR_SCHEMA,
        time_column="ts",
        key_columns=("symbol", "ts"),
        partition_unit="year",
    ),
    "bars_1mo": DatasetSpec(
        name="bars_1mo",
        description="月 K 线",
        schema=BAR_SCHEMA,
        time_column="ts",
        key_columns=("symbol", "ts"),
        partition_unit="year",
    ),
}

DATASETS: dict[str, DatasetSpec] = {
    "ticks": DatasetSpec(
        name="ticks",
        description="分时/逐笔快照",
        schema=TICK_SCHEMA,
        time_column="ts",
        key_columns=("symbol", "ts"),
        partition_unit="day",
    ),
    **BAR_DATASETS,
    "daily_extra": DatasetSpec(
        name="daily_extra",
        description="每日其它数据（估值/市值/换手等）",
        schema=DAILY_EXTRA_SCHEMA,
        time_column="trade_date",
        key_columns=("symbol", "trade_date"),
        partition_unit="year",
    ),
}

# 用户输入的周期 → 数据集名。注意 Windows 路径不区分大小写，月线用 1mo 避免与 1m 冲突
TIMEFRAME_DATASETS: dict[str, str] = {
    "1m": "bars_1m",
    "5m": "bars_5m",
    "30m": "bars_30m",
    "1d": "bars_1d",
    "1w": "bars_1w",
    "1M": "bars_1mo",
    "1mo": "bars_1mo",
}

TIMEFRAME_ORDER = ("1m", "5m", "30m", "1d", "1w", "1M")


def resolve_bar_spec(timeframe: str) -> DatasetSpec:
    """把周期字符串（1m/5m/30m/1d/1w/1M）解析为数据集定义。"""
    try:
        return DATASETS[TIMEFRAME_DATASETS[timeframe]]
    except KeyError as exc:
        valid = ", ".join(TIMEFRAME_ORDER)
        raise ValueError(f"不支持的周期 {timeframe!r}，可选：{valid}") from exc


def partition_relpath(spec: DatasetSpec, value: datetime | date) -> str:
    """按数据集分区粒度生成相对路径，如 year=2026/month=12/day=11。"""
    if spec.partition_unit == "year":
        return f"year={value.year}"
    if spec.partition_unit == "month":
        return f"year={value.year}/month={value.month:02d}"
    return f"year={value.year}/month={value.month:02d}/day={value.day:02d}"
