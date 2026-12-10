"""股票行情接口。"""

from fastapi import APIRouter, HTTPException

from app.schemas.stock import StockQuote, StockSummary
from app.services.stock_service import StockService

router = APIRouter()
_service = StockService()


@router.get("", response_model=list[StockSummary], summary="股票列表")
def list_stocks() -> list[StockSummary]:
    return _service.list_stocks()


@router.get("/{symbol}", response_model=StockQuote, summary="单只股票行情")
def get_quote(symbol: str) -> StockQuote:
    quote = _service.get_quote(symbol.upper())
    if quote is None:
        raise HTTPException(status_code=404, detail=f"未找到股票：{symbol}")
    return quote
