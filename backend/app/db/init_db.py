"""初始化本地数据库（建目录、建 DuckDB 目录库、建数据集视图）。

在 backend 目录下执行：
    python -m app.db.init_db
    python -m app.db.init_db --data-dir D:\\tesla_data
"""

from __future__ import annotations

import argparse
from pathlib import Path

from app.db import MarketStore
from app.db.datasets import DATASETS


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="初始化行情数据库")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="数据库根目录，默认项目根目录下的 data/",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    store = MarketStore(args.data_dir)
    store.initialize()

    coverage_rows = store.coverage().to_pylist()
    rows_by_dataset: dict[str, int] = {}
    for row in coverage_rows:
        rows_by_dataset[row["dataset"]] = rows_by_dataset.get(row["dataset"], 0) + int(
            row["row_count"] or 0
        )

    print("数据库初始化完成")
    print(f"  数据目录 : {store.data_dir}")
    print(f"  目录库   : {store.catalog_path}")
    print(f"  数据湖   : {store.lake_root}")
    print(f"  按股票存 : {store.symbol_root}")
    print(f"  按日期存 : {store.date_root}")
    print("  数据集   :")
    for name, spec in DATASETS.items():
        print(
            f"    - {name:<12} {spec.description:<20} "
            f"分区={spec.partition_unit:<5} 行数={rows_by_dataset.get(name, 0)}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
