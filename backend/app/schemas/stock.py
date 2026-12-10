"""API 数据模型。"""

from datetime import datetime

from pydantic import BaseModel, Field


class StockQuote(BaseModel):
    """单只股票的实时/最新行情快照。"""

    symbol: str = Field(description="股票代码，如 600519.SH / 000001.SZ")
    name: str = Field(description="股票名称")
    price: float = Field(description="最新价")
    change_pct: float = Field(description="涨跌幅（%）")
    volume: int = Field(default=0, description="成交量（股）")
    updated_at: datetime = Field(description="行情时间")


class StockSummary(BaseModel):
    """列表页使用的精简行情。"""

    symbol: str
    name: str
    price: float
    change_pct: float
