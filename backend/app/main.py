"""FastAPI 应用入口。

本地启动（在 backend 目录、已激活 conda 环境 tesla 后）：
    uvicorn app.main:app --reload --port 8000

若 frontend/dist 已构建，后端会一并托管前端页面，此时 http://127.0.0.1:8000
即为完整应用入口（一个进程 = 一个应用）。
"""

from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.router import api_router
from app.core.config import get_settings

# 前端构建产物（frontend/dist）；存在时由后端托管，作为应用唯一入口
_FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=f"{settings.app_name} API",
        version=settings.app_version,
        description="行情总览与实时板块使用通达信实时报价，旧版股票接口按配置提供。",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=[
            "X-Sector-Updated", "X-Sector-Stale", "X-Sector-Unsaved",
            "X-Sector-Pinned-Count", "X-Sector-Locked", "X-Market-Paused", "ETag",
        ],
    )

    app.include_router(api_router, prefix=settings.api_prefix)

    if _FRONTEND_DIST.is_dir():
        @app.get("/tdx/{page}", include_in_schema=False)
        def tdx_embed_page(page: str) -> FileResponse:
            """通达信外部链接入口：只加载对应主体页面，不带系统导航。"""
            if page not in {"ball", "dragon", "flow"}:
                raise HTTPException(status_code=404, detail="页面不存在")
            return FileResponse(_FRONTEND_DIST / "index.html")

        # 路由已注册在前，静态挂载在最后，不会遮挡 /api/v1 与 /docs
        app.mount("/", StaticFiles(directory=_FRONTEND_DIST, html=True), name="frontend")
    else:

        @app.get("/", include_in_schema=False)
        def root() -> dict[str, str]:
            return {"service": settings.app_name, "docs": "/docs", "api": settings.api_prefix}

    return app


app = create_app()
