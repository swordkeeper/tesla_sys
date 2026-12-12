"""复盘记录（问题清单 / 每日陈述）的数据模型。"""

from datetime import date as Date

from pydantic import BaseModel, Field


class QuestionCreate(BaseModel):
    """新增一条问题。"""

    content: str = Field(min_length=1, description="问题内容")
    stars: int = Field(default=3, ge=1, le=5, description="重要程度，1-5 星")
    date: Date | None = Field(default=None, description="记录日期，缺省为今天")


class Question(BaseModel):
    """问题清单条目。"""

    code: str = Field(description="编号，如 Q001")
    date: str = Field(description="记录日期 YYYY-MM-DD")
    stars: int = Field(description="重要程度，1-5 星")
    content: str = Field(description="问题内容")


class StatementCreate(BaseModel):
    """新增一条每日陈述。"""

    content: str = Field(min_length=1, description="陈述内容")
    date: Date | None = Field(default=None, description="归属日期，缺省为今天")


class Statement(BaseModel):
    """每日陈述条目。"""

    id: int
    date: str = Field(description="归属日期 YYYY-MM-DD")
    time: str = Field(description="记录时间 HH:MM")
    content: str
