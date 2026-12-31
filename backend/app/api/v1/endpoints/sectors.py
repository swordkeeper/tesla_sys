"""通达信自定义板块及成分列表。"""

import asyncio
import sqlite3
from contextlib import asynccontextmanager, suppress
from zlib import crc32

from fastapi import APIRouter, FastAPI, Header, HTTPException, Request, Response

from app.core.config import get_settings
from app.schemas.sector import (
    IndexSnapshot, OverviewStock, QuoteRequest, RemoveStock, Sector, SectorOrder, SectorQuotes, SectorSnapshot, StockTag,
)
from app.services.sector_service import MarketPaused, SectorService, SectorUnavailable
from app.services.sector_tags import SectorTags

_service = SectorService()
_tags = SectorTags(get_settings().data_dir / "sector_tags.sqlite3")


def _refresh_on_startup() -> None:
    # 离线启动时，磁盘快照仍可以直接供页面使用。
    with suppress(SectorUnavailable):
        _service.refresh()


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        async with asyncio.TaskGroup() as tasks:
            tasks.create_task(asyncio.to_thread(_refresh_on_startup))
            yield
    finally:
        await asyncio.to_thread(_service.close)


router = APIRouter(lifespan=lifespan)
index_router = APIRouter()


def _market_failure(exc: SectorUnavailable) -> HTTPException:
    headers = {"Cache-Control": "private, no-store"}
    if isinstance(exc, MarketPaused):
        headers.update({"X-Market-Paused": "1", "Retry-After": "30"})
    return HTTPException(status_code=503, detail=str(exc), headers=headers)


@index_router.get("", response_model=IndexSnapshot, summary="读取通达信主要指数和分时走势")
def indices(response: Response, force: bool = False):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return _service.indices(force=force)
    except SectorUnavailable as exc:
        raise _market_failure(exc) from exc


@index_router.get("/stocks", summary="总览中的板块 A 股样本行情")
def overview_stocks(response: Response, force: bool = False) -> list[OverviewStock]:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return _service.overview_stocks(force=force)
    except SectorUnavailable as exc:
        raise _market_failure(exc) from exc


def _headers(snapshot: SectorSnapshot) -> dict[str, str]:
    updated = snapshot.updated_at.isoformat()
    order = ",".join(b.code for b in snapshot.sectors).encode("utf-8")
    headers = {
        "Cache-Control": "private, no-store",
        "X-Sector-Updated": updated,
        "X-Sector-Pinned-Count": str(snapshot.pinned_count),
        "X-Sector-Locked": str(int(snapshot.locked)),
        "ETag": f'"{updated}-{crc32(order)}-{snapshot.pinned_count}-{int(snapshot.locked)}"',
    }
    if not snapshot.saved:
        headers["X-Sector-Unsaved"] = "1"
    return headers


@router.get(
    "", response_model=list[Sector], summary="读取自定义板块快照或从通达信刷新",
    responses={204: {"description": "尚无快照"}, 503: {"description": "刷新失败且无快照"}},
)
def sectors(
    response: Response,
    force: bool = False,
    auto: bool = False,
    if_none_match: str | None = Header(None),
):
    headers = {"Cache-Control": "private, no-store"}
    try:
        snapshot = _service.refresh(automatic=not force) if force or auto else _service.cached()
    except SectorUnavailable as exc:
        snapshot = _service.cached()
        if snapshot is None:
            raise HTTPException(status_code=503, detail=str(exc), headers=headers) from exc
        headers["X-Sector-Stale"] = "1"
    if snapshot is None:
        return Response(status_code=204, headers=headers)
    headers.update(_headers(snapshot))
    if not force and headers["ETag"] == if_none_match:
        return Response(status_code=304, headers=headers)
    response.headers.update(headers)
    return snapshot.sectors


@router.put("/order", response_model=list[Sector], summary="保存本机板块顺序、置顶和锁定状态")
def reorder(order: SectorOrder, response: Response):
    try:
        snapshot = _service.reorder(order)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=503, detail="顺序保存失败，请检查磁盘空间和写入权限。") from exc
    response.headers.update(_headers(snapshot))
    return snapshot.sectors


@router.post("/remove-stock", response_model=list[Sector], summary="确认后从通达信指定板块移除一只股票")
def remove_stock(data: RemoveStock, request: Request, response: Response):
    # 仅接受本机页面发起的显式操作，阻止外部网页通过表单或跨域请求操作客户端。
    origin = request.headers.get("origin")
    allowed = {"http://localhost:8000", "http://127.0.0.1:8000", *get_settings().cors_origins}
    if (request.url.hostname not in {"127.0.0.1", "localhost", "::1"}
            or request.headers.get("x-sector-action") != "remove-stock"
            or (origin is not None and origin not in allowed)):
        raise HTTPException(status_code=403, detail="请从本机实时板块确认删除。")
    try:
        snapshot = _service.remove_stock(data.block_code, data.symbol, block_name=data.block_name)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except SectorUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    response.headers.update(_headers(snapshot))
    return snapshot.sectors


@router.get("/tags", summary="读取本机股票标签")
def get_tags(response: Response) -> dict[str, str]:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return _tags.all()
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(status_code=503, detail="无法读取本机标签库，请稍后再试。") from exc


@router.put("/tags", summary="按股票代码保存标签，空文本清除标签")
def set_tag(data: StockTag, response: Response) -> dict[str, str]:
    snapshot = _service.cached()
    if not snapshot or not any(m.symbol == data.symbol for b in snapshot.sectors for m in b.members):
        raise HTTPException(status_code=409, detail="股票不在当前板块目录中，请刷新后重试。")
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return _tags.set(data.symbol, data.tag)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except (OSError, sqlite3.Error) as exc:
        raise HTTPException(status_code=503, detail="标签保存失败，请检查本机数据目录。") from exc


@router.post("/quotes", response_model=SectorQuotes, summary="只读获取板块成分的涨跌幅、原生涨速、涨跌停状态和分时简图")
def quotes(request: QuoteRequest, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return _service.quotes(request.symbols, include_speed=request.include_speed,
                               include_intraday=request.include_intraday, shared=True, force=request.force)
    except SectorUnavailable as exc:
        raise _market_failure(exc) from exc
