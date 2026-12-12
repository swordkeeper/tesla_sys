"""复盘记录接口：问题清单与每日陈述。"""

from datetime import date

from fastapi import APIRouter, Query

from app.schemas.note import Question, QuestionCreate, Statement, StatementCreate
from app.services.note_service import NoteService

router = APIRouter()
_service = NoteService()


@router.get("/questions", response_model=list[Question], summary="问题列表")
def list_questions(
    stars: int | None = Query(default=None, ge=1, le=5, description="按星级筛选"),
) -> list[Question]:
    return _service.list_questions(stars)


@router.post("/questions", response_model=Question, status_code=201, summary="新增问题")
def create_question(payload: QuestionCreate) -> Question:
    return _service.create_question(payload.content.strip(), payload.stars, payload.date)


@router.get("/statements", response_model=list[Statement], summary="每日陈述列表")
def list_statements(
    day: date | None = Query(default=None, alias="date", description="按日期筛选，格式 YYYY-MM-DD"),
) -> list[Statement]:
    return _service.list_statements(day)


@router.post("/statements", response_model=Statement, status_code=201, summary="新增每日陈述")
def create_statement(payload: StatementCreate) -> Statement:
    return _service.create_statement(payload.content.strip(), payload.date)
