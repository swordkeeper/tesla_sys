"""行情下载程序（双击根目录「下载行情数据.bat」或手动运行）。

用法示例：
    python -m app.tasks.download                       # 全市场，全部周期
    python -m app.tasks.download --limit 50            # 只下前 50 只（试跑）
    python -m app.tasks.download --symbols 600519.SH,000001.SZ
    python -m app.tasks.download --timeframes 1d,1m,ticks
    python -m app.tasks.download --no-today            # 今天先不下
"""

from __future__ import annotations

import argparse
from datetime import date

from app.services.download_service import DOWNLOAD_ORDER, HISTORY_START, DownloadService

TIMEFRAME_ALIAS = {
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


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="从通达信 TQ 下载行情到本地库")
    parser.add_argument("--symbols", help="指定证券，逗号分隔（600519.SH,000001.SZ）")
    parser.add_argument("--limit", type=int, help="只下载前 N 只（试跑用）")
    parser.add_argument("--timeframes", help="数据集，逗号分隔（1d,1w,1mo,1m,5m,30m,ticks）")
    parser.add_argument("--days", type=int, default=3, help="分钟/分时的回补窗口天数（默认 3）")
    parser.add_argument("--batch", type=int, default=50, help="单次请求的证券数量（默认 50）")
    parser.add_argument("--history-start", help="历史起点，默认 2000-01-04")
    parser.add_argument("--no-today", action="store_true", help="今天先不下载")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    service = DownloadService()

    symbols = [item for item in (args.symbols or "").split(",") if item.strip()] or None
    timeframes = None
    if args.timeframes:
        timeframes = [TIMEFRAME_ALIAS.get(item.strip(), item.strip()) for item in args.timeframes.split(",")]
        unknown = [item for item in timeframes if item not in DOWNLOAD_ORDER]
        if unknown:
            raise SystemExit(f"不认识的数据集：{unknown}，可选：{', '.join(DOWNLOAD_ORDER)}")

    history_start = (
        date.fromisoformat(args.history_start) if args.history_start else HISTORY_START
    )

    print("=" * 68)
    print("通达信 TQ 行情下载")
    print("=" * 68)

    def emit_progress(dataset: str, done: int, total: int, index: int, count: int) -> None:
        print(f"PROGRESS|{index}|{count}|{dataset}|{done}|{total}", flush=True)

    result = service.run(
        symbols=symbols,
        timeframes=timeframes,
        limit=args.limit,
        history_start=history_start,
        intraday_days=args.days,
        batch_size=args.batch,
        include_today=False if args.no_today else None,
        progress=emit_progress,
    )

    session = result["session"]
    print(f"当前时间：{session['now']}")
    print(f"交易日：{'是' if session['is_trading_day'] else '否'}｜{session['phase']}")
    print(f"本次证券数：{result['symbols']}｜下载到：{session['end_date']}")
    print("-" * 68)
    for item in result["datasets"]:
        mark = "OK " if not item["error_count"] else "WARN"
        print(
            f"[{mark}] {item['dataset']:<9} {item['mode']:<18} "
            f"证券 {item['symbols']:>5}  行 {item['rows']:>8}"
        )
        if item["errors"]:
            for message in item["errors"]:
                print(f"       ! {message}")
    print("-" * 68)
    if session["partial_today"]:
        print("提示：当前为盘中，今天的数据已标为 partial（未完成）。")
        print("      收盘后重新运行本程序，会自动补全并改成 complete。")
    print("完成。建议接着运行「校验行情数据.bat」核对。")
    print("=" * 68)


if __name__ == "__main__":
    main()
