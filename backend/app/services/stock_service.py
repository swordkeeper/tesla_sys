"""股票相关业务逻辑。"""

from app.core.config import get_settings
from app.providers import create_provider
from app.providers.base import MarketDataProvider
from app.schemas.stock import StockQuote, StockSummary


class StockService:
    def __init__(self, provider: MarketDataProvider | None = None) -> None:
        self._provider = provider or create_provider(get_settings().data_provider)

    def list_stocks(self) -> list[StockSummary]:
        result: list[StockSummary] = []
        for symbol, _name in self._provider.list_symbols():
            quote = self._provider.get_quote(symbol)
            if quote is None:
                continue
            result.append(
                StockSummary(
                    symbol=quote.symbol,
                    name=quote.name,
                    price=quote.price,
                    change_pct=quote.change_pct,
                )
            )
        return result

    def get_quote(self, symbol: str) -> StockQuote | None:
        return self._provider.get_quote(symbol)
