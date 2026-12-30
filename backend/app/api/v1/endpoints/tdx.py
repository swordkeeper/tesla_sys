"""通达信关联接口：把本机通达信当前品种提供给嵌入页轮询。"""

from fastapi import APIRouter, Query

from app.services.bigorder_service import BigOrderService
from app.services.intraday_service import IntradayService
from app.services.tdx_bridge_service import TdxBridgeService

router = APIRouter()


@router.get("/current", summary="通达信当前品种")
def current_stock() -> dict[str, object]:
    return TdxBridgeService().current()


@router.get("/intraday", summary="当日分时曲线")
def intraday(code: str = Query(..., min_length=6, max_length=9)) -> dict[str, object]:
    return IntradayService().build(code)


@router.get("/meta", summary="股票基础信息与流通市值（TQ）")
def stock_meta(code: str = Query(..., min_length=6, max_length=9)) -> dict[str, object]:
    return IntradayService().meta(code)


@router.get("/bigorders", summary="当日主力大单（同花顺 Level2）")
def big_orders(code: str = Query(..., min_length=6, max_length=9)) -> dict[str, object]:
    return BigOrderService().build(code)
