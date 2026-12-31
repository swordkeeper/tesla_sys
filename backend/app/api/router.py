"""API 路由聚合。"""

from fastapi import APIRouter

from app.api.v1.endpoints import data, health, notes, sectors, stocks, tdx

api_router = APIRouter()
api_router.include_router(health.router, tags=["系统"])
api_router.include_router(stocks.router, prefix="/stocks", tags=["股票"])
api_router.include_router(sectors.index_router, prefix="/indices", tags=["行情总览"])
api_router.include_router(sectors.router, prefix="/sectors", tags=["实时板块"])
api_router.include_router(notes.router, prefix="/notes", tags=["复盘"])
api_router.include_router(data.router, prefix="/data", tags=["数据维护"])
api_router.include_router(tdx.router, prefix="/tdx", tags=["通达信关联"])
