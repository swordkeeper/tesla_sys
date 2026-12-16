"""数据维护接口的数据模型。"""

from pydantic import BaseModel, Field


class ProviderInfo(BaseModel):
    """数据源状态。"""

    name: str = Field(description="数据源标识，如 tdx_tq")
    label: str = Field(description="数据源名称")
    user_dir: str = Field(description="TQ 插件目录")
    available: bool = Field(description="是否可用")
    message: str = Field(description="状态说明")
    symbol_count: int = Field(description="可检索证券数量")


class StorageInfo(BaseModel):
    """双份冗余存储的根目录。"""

    symbol_root: str = Field(description="按股票代码存储的根目录")
    date_root: str = Field(description="按日期存储的根目录")


class DatasetStatus(BaseModel):
    """单个数据集的库内覆盖情况。"""

    dataset: str = Field(description="数据集名，如 bars_1d")
    description: str = Field(description="数据集说明")
    period: str = Field(description="对应周期")
    symbols: int = Field(description="已存证券数")
    start_ts: str | None = Field(default=None, description="库内最早时间")
    end_ts: str | None = Field(default=None, description="库内最新时间")
    rows: int = Field(description="总行数")
    updated_at: str | None = Field(default=None, description="最近入库时间")
    source_latest: str | None = Field(default=None, description="数据源上最新时间")
    pending: bool = Field(description="是否存在尚未入库的新数据")


class IngestLogItem(BaseModel):
    """入库日志。"""

    id: int
    dataset: str
    mode: str | None = None
    status: str
    row_count: int
    started_at: str | None = None
    finished_at: str | None = None
    message: str | None = None


class DiskUsage(BaseModel):
    """数据库占用空间。"""

    total_bytes: int = Field(description="总占用（含两份冗余与元数据）")
    total_files: int = Field(description="文件总数")
    by_symbol_bytes: int = Field(description="按股票代码存储占用")
    by_date_bytes: int = Field(description="按日期存储占用")
    meta_bytes: int = Field(description="元数据（DuckDB / 状态文件）占用")


class DateRange(BaseModel):
    """库内数据时间跨度。"""

    start: str | None = Field(default=None, description="最早时间")
    end: str | None = Field(default=None, description="最新时间")


class DataStatus(BaseModel):
    """数据维护页整体视图。"""

    provider: ProviderInfo
    data_dir: str
    storage: StorageInfo
    symbols_total: int = Field(default=0, description="已入库股票数（去重）")
    range: DateRange = Field(default_factory=DateRange, description="库内数据时间跨度")
    disk: DiskUsage = Field(description="数据库占用空间")
    datasets: list[DatasetStatus]
    log: list[IngestLogItem]


class SyncRequest(BaseModel):
    """同步请求。"""

    timeframes: list[str] | None = Field(
        default=None, description="要同步的数据集，默认全部；如 bars_1d / ticks"
    )
    symbols: list[str] | None = Field(
        default=None, description="股票代码，默认沿用库内已有证券或配置的股票池"
    )
    intraday_days: int = Field(default=3, ge=1, le=30, description="分时/分钟线回补天数")
    daily_count: int = Field(default=250, ge=20, le=3000, description="日线首次同步根数")


class SyncItem(BaseModel):
    """单个数据集的同步结果。"""

    dataset: str
    status: str
    rows: int
    symbols: list[str]
    start_ts: str | None = None
    end_ts: str | None = None
    message: str


class SyncResponse(BaseModel):
    """一次同步的汇总结果。"""

    started_at: str
    finished_at: str
    items: list[SyncItem]
