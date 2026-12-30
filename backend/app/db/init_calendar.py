"""构建交易日历库（data/calendar/）。

用法：
    python -m app.db.init_calendar                # 市场日历 + 库内已有日K的个股
    python -m app.db.init_calendar 600519.SH      # 只重建指定个股
"""

from __future__ import annotations

import sys

from app.services.calendar_service import CalendarService


def main() -> None:
    symbols = [item.strip() for item in sys.argv[1:] if item.strip()] or None
    service = CalendarService()
    result = service.build(symbols=symbols)

    market = result.get("market")
    if market:
        print(f"市场交易日：抓取 {market['fetched']} 天，新增 {market['added']} 天")
    for item in result["symbols"]:
        if item.get("status") == "success":
            print(
                f"  {item['symbol']}: {item['rows']} 个交易日，"
                f"{item['list_date']} → {item['last_trade_date']}，"
                f"停牌 {item['suspension_days']} 天"
            )
        else:
            print(f"  {item['symbol']}: 失败 - {item.get('message')}")

    overview = service.overview()
    cov = overview["market"]
    print(f"日历库：{overview['calendar_dir']}")
    print(f"  市场交易日 {cov['days']} 天（{cov['start']} → {cov['end']}）")
    print(f"  个股日历 {len(overview['symbols'])} 只")


if __name__ == "__main__":
    main()
