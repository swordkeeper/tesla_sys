"""数据维护接口：库内覆盖概览、入库日志、从 TQ 同步行情、下载/校验任务。"""

from fastapi import APIRouter, HTTPException, Query

from app.providers.tdx_tq import TqUnavailable
from app.schemas.data import DataStatus, IngestLogItem, SyncRequest, SyncResponse
from app.services.market_sync_service import MarketSyncService
from app.services.task_runner import JobRunner

router = APIRouter()
_service = MarketSyncService()


@router.get("/status", response_model=DataStatus, summary="数据维护概览")
def status(probe: bool = False) -> dict:
    return _service.status(check_source=probe)


@router.get("/log", response_model=list[IngestLogItem], summary="最近入库日志")
def log(limit: int = Query(default=50, ge=1, le=200)) -> list[dict]:
    return _service.log(limit)


@router.post("/sync", response_model=SyncResponse, summary="从通达信 TQ 同步最新行情")
def sync(payload: SyncRequest) -> dict:
    try:
        return _service.sync(
            timeframes=payload.timeframes,
            symbols=payload.symbols,
            intraday_days=payload.intraday_days,
            daily_count=payload.daily_count,
        )
    except TqUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/download", summary="启动下载行情任务（后台运行）")
def download() -> dict:
    try:
        return JobRunner.get().start("download", "app.tasks.download")
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/verify", summary="启动校验行情任务（后台运行）")
def verify(days: int = Query(default=5, ge=1, le=60)) -> dict:
    try:
        return JobRunner.get().start("verify", "app.tasks.verify", ["--days", str(days)])
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/job", summary="查询下载/校验任务状态与输出")
def job() -> dict:
    return JobRunner.get().state()
