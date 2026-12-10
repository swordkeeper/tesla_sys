"""行情数据提供方抽象。

后续接入 AKShare / Tushare 时，新增子类实现同一接口即可，
上层 service 与 API 不需要改动。
"""

from abc import ABC, abstractmethod

from app.schemas.stock import StockQuote


class MarketDataProvider(ABC):
    """行情数据源统一接口。"""

    @abstractmethod
    def list_symbols(self) -> list[tuple[str, str]]:
        """返回 [(代码, 名称)]。"""

    @abstractmethod
    def get_quote(self, symbol: str) -> StockQuote | None:
        """返回单只股票行情，代码不存在时返回 None。"""
