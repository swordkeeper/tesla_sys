"""行情数据源工厂。"""

from app.core.config import get_settings
from app.providers.base import MarketDataProvider
from app.providers.mock import MockProvider


def create_provider(name: str | None = None) -> MarketDataProvider:
    """按配置创建数据源。未接入的数据源会明确报错，避免静默降级。"""
    provider = name or get_settings().data_provider
    if provider == "mock":
        return MockProvider()
    raise ValueError(f"数据源 '{provider}' 尚未接入，请先实现 app/providers/ 下对应模块")
