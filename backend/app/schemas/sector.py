"""通达信自定义板块内容、独立的展示顺序及即时涨跌幅。"""

from typing import Literal

from pydantic import AwareDatetime, BaseModel, Field

WATCHLIST_CODE = "ZXG"


class SectorMember(BaseModel):
    symbol: str
    name: str = ""


class Sector(BaseModel):
    code: str
    name: str
    members: list[SectorMember]


class SectorSnapshot(BaseModel):
    updated_at: AwareDatetime
    sectors: list[Sector]
    saved: bool = Field(default=True, exclude=True)
    pinned_count: int = Field(default=0, exclude=True)
    locked: bool = Field(default=False, exclude=True)


class SectorOrder(BaseModel):
    codes: list[str]
    pinned: list[str] = Field(default_factory=list)
    locked: bool = Field(default=False, strict=True)


class RemoveStock(BaseModel, extra="forbid"):
    block_code: str = Field(min_length=1, max_length=64)
    block_name: str = Field(min_length=1, max_length=128)
    symbol: str = Field(min_length=1, max_length=64)


class StockTag(BaseModel, extra="forbid"):
    symbol: str = Field(min_length=1, max_length=64)
    tag: str = Field(max_length=32)


class QuoteRequest(BaseModel):
    symbols: list[str] = Field(max_length=4096)
    force: bool = Field(default=False, strict=True)
    include_speed: bool = True
    include_intraday: bool = False


class SectorQuotes(BaseModel):
    local_cache: bool = False
    as_of: dict[str, AwareDatetime] = Field(default_factory=dict)
    auction: bool = False
    quotes: dict[str, float]
    prices: dict[str, float] = Field(default_factory=dict)
    previous: dict[str, float] = Field(default_factory=dict)
    opens: dict[str, float] = Field(default_factory=dict)
    speed_3m: dict[str, float] = Field(default_factory=dict)
    intraday: dict[str, list[float | None]] = Field(default_factory=dict)
    limits: dict[str, Literal[-1, 1]] = Field(default_factory=dict)
    updated_at: AwareDatetime | None
    live: bool
    next_refresh_in: int | None = None


class OverviewStock(SectorMember):
    as_of: AwareDatetime | None = None
    price: float
    previous: float
    change_pct: float


class IndexQuote(BaseModel):
    symbol: str
    name: str
    point: float | None
    previous: float | None
    change_pct: float | None
    open: float | None
    high: float | None
    low: float | None
    prices: list[float | None] = Field(min_length=241, max_length=241)


class IndexSnapshot(BaseModel):
    local_cache: bool = False
    as_of: dict[str, AwareDatetime] = Field(default_factory=dict)
    auction: bool = False
    trade_date: str | None
    updated_at: AwareDatetime
    live: bool
    next_refresh_in: int | None
    indices: list[IndexQuote]
