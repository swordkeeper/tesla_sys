"""占位行情源：用固定种子生成稳定的假数据，便于前后端联调。

数据库与真实数据源均未接入（按项目当前阶段要求）。
"""

from datetime import datetime

from app.providers.base import MarketDataProvider
from app.schemas.stock import StockQuote

_SYMBOLS: list[tuple[str, str]] = [
    ("600519.SH", "贵州茅台"),
    ("300750.SZ", "宁德时代"),
    ("601318.SH", "中国平安"),
    ("000001.SZ", "平安银行"),
    ("002594.SZ", "比亚迪"),
    ("688981.SH", "中芯国际"),
]


class MockProvider(MarketDataProvider):
    def list_symbols(self) -> list[tuple[str, str]]:
        return list(_SYMBOLS)

    def get_quote(self, symbol: str) -> StockQuote | None:
        if symbol not in dict(_SYMBOLS).keys():
            return None

        name = dict(_SYMBOLS)[symbol]
        seed = sum(ord(c) for c in symbol)
        base = 8 + (seed % 200) * 3.7
        price = round(base * (1 + (seed % 17) / 1000), 2)
        change_pct = round(((seed % 41) - 20) / 4.3, 2)

        return StockQuote(
            symbol=symbol,
            name=name,
            price=price,
            change_pct=change_pct,
            volume=(seed % 500 + 50) * 10000,
            updated_at=datetime.now(),
        )
