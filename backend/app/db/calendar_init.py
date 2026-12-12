"""初始化交易日历库（只建结构和空表，不写入任何日期）。

在 backend 目录下执行：
    python -m app.db.calendar_init
    python -m app.db.calendar_init --data-dir D:\\tesla_data
"""

from __future__ import annotations

import argparse
from pathlib import Path

from app.db.calendar_store import CalendarStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="初始化交易日历库")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="数据库根目录，默认项目根目录下的 data/",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    db_path = None
    if args.data_dir is not None:
        db_path = args.data_dir / "calendar.duckdb"

    store = CalendarStore(db_path)
    store.initialize()

    years = store.get_years()
    days = store.get_days()
    print("交易日历库初始化完成（空库，等待动态写入）")
    print(f"  数据库 : {store.db_path}")
    print(f"  表     : calendar_days / calendar_years")
    print(f"  当前行数: calendar_days={days.num_rows}, calendar_years={years.num_rows}")
    print("  写入方式: CalendarStore.upsert_days(rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
