"""通达信自定义板块及成分列表。"""

import asyncio
from contextlib import asynccontextmanager, suppress
from zlib import crc32

from fastapi import APIRouter, FastAPI, Header, HTTPException, Response

from app.schemas.sector import QuoteRequest, Sector, SectorOrder, SectorQuotes, SectorSnapshot
from app.services.sector_service import SectorService, SectorUnavailable

_service = SectorService()


def _refresh_on_startup() -> None:
    # 离线启动时，磁盘快照仍可以直接供页面使用。
    with suppress(SectorUnavailable):
        _service.refresh()


@asynccontextmanager
async def lifespan(app: FastAPI):
    async with asyncio.TaskGroup() as tasks:
        tasks.create_task(asyncio.to_thread(_refresh_on_startup))
        yield


router = APIRouter(lifespan=lifespan)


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
    if_none_match: str | None = Header(None),
):
    headers = {"Cache-Control": "private, no-store"}
    try:
        snapshot = _service.refresh() if force else _service.cached()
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


@router.post("/quotes", response_model=SectorQuotes, summary="只读获取板块成分的涨跌幅、3分钟涨速、涨跌停状态和分时简图")
def quotes(request: QuoteRequest, response: Response):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return _service.quotes(request.symbols, include_speed=request.include_speed,
                               include_intraday=request.include_intraday)
    except SectorUnavailable as exc:
        raise HTTPException(status_code=503, detail="通达信行情暂不可用。") from exc
