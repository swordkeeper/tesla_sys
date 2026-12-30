"""API 路由聚合。"""

from fastapi import APIRouter

from app.api.v1.endpoints import health, sectors, stocks

api_router = APIRouter()
api_router.include_router(health.router, tags=["系统"])
api_router.include_router(stocks.router, prefix="/stocks", tags=["股票"])
api_router.include_router(sectors.router, prefix="/sectors", tags=["实时板块"])
