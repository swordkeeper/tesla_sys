"""行情校验程序（双击根目录「校验行情数据.bat」或手动运行）。

用法示例：
    python -m app.tasks.verify                 # 最近 5 个交易日，全部数据集
    python -m app.tasks.verify --days 20
    python -m app.tasks.verify --datasets 1d,ticks
    python -m app.tasks.verify --symbols 600519.SH,000001.SZ
"""

from __future__ import annotations

import argparse
import sys

from app.services.verify_service import CHECK_ORDER, VerifyService

DATASET_ALIAS = {
    "1d": "bars_1d",
    "1w": "bars_1w",
    "1mo": "bars_1mo",
    "1M": "bars_1mo",
    "1m": "bars_1m",
    "5m": "bars_5m",
    "30m": "bars_30m",
    "ticks": "ticks",
    "分时": "ticks",
}

LEVEL_TEXT = {"ok": "[OK]  ", "warn": "[WARN]", "error": "[ERR] "}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="校验本地行情库：完整性 / 价格 / 双份一致性")
    parser.add_argument("--days", type=int, default=5, help="核对最近 N 个交易日（默认 5）")
    parser.add_argument("--datasets", help="数据集，逗号分隔（1d,5m,ticks）")
    parser.add_argument("--symbols", help="只核对指定证券，逗号分隔")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    datasets = None
    if args.datasets:
        datasets = [DATASET_ALIAS.get(item.strip(), item.strip()) for item in args.datasets.split(",")]
        unknown = [item for item in datasets if item not in CHECK_ORDER]
        if unknown:
            raise SystemExit(f"不认识的数据集：{unknown}，可选：{', '.join(CHECK_ORDER)}")

    symbols = [item for item in (args.symbols or "").split(",") if item.strip()] or None
    service = VerifyService()
    result = service.run(days=args.days, symbols=symbols, datasets=datasets)

    window = result["window"]
    print("=" * 78)
    print(f"行情校验：{window['start']} → {window['end']}（{window['days']} 个交易日）")
    print(f"核对证券：{result['symbols']}")
    print("=" * 78)
    for item in result["checks"]:
        level = LEVEL_TEXT.get(item["level"], "[????]")
        print(f"{level} {item['dataset']:<9} {item['check']:<12} {item['detail']}")
    print("-" * 78)
    print(f"错误 {result['errors']} 项，提醒 {result['warnings']} 项 → {result['verdict']}")
    print("=" * 78)
    if result["errors"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
