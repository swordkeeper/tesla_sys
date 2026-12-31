"""应用配置（通过环境变量或 backend/.env 覆盖，前缀 TESLA_）。"""

import os
from functools import lru_cache
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# 项目根目录（config.py 位于 backend/app/core/ 下）
_PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_PROJECT_ROOT / "backend" / ".env",
        env_file_encoding="utf-8",
        env_prefix="TESLA_",
        extra="ignore",
    )

    app_name: str = "tesla_sys"
    app_version: str = "0.1.0"
    api_prefix: str = "/api/v1"

    # 前端开发服务器地址，用于 CORS
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # 行情数据提供方：mock（占位）| akshare | tushare（后续接入）
    data_provider: str = "mock"

    # 通达信客户端安装目录，独立于行情总览的数据源。
    tdx_dir: Path | None = None

    # 数据根目录：所有数据库/行情/交易日历/复盘文件都放在这里。
    # 默认项目内 data/；正式使用时改为外部磁盘路径（backend/.env 里设 TESLA_DATA_DIR）。
    data_dir: Path = _PROJECT_ROOT / "data"

    @field_validator("data_dir", mode="after")
    @classmethod
    def _normalize_data_dir(cls, value: Path) -> Path:
        text = os.path.expandvars(str(value).strip().strip('"'))
        return Path(text).expanduser().resolve()

    # 通达信安装目录（TdxW.exe 所在目录）：所有需要通达信的地方统一从这里取。
    # 本机在 backend/.env 用 TESLA_TDX_HOME 指定；换目录只改这一项。
    tdx_home: str = r"D:\tdx"

    # TQ 插件目录（tqcenter.py 所在目录）。留空时自动取 <tdx_home>/PYPlugins/user
    tq_user_dir: str = ""

    @model_validator(mode="after")
    def _derive_tq_dir(self) -> "Settings":
        self.tdx_home = os.path.expandvars(self.tdx_home.strip().strip('"'))
        if not self.tq_user_dir:
            self.tq_user_dir = str(Path(self.tdx_home) / "PYPlugins" / "user")
        return self

    # 默认同步的小范围股票池（库内还没有数据时使用）
    focus_symbols: list[str] = [
        "600519.SH",
        "000001.SZ",
        "300750.SZ",
        "601318.SH",
        "000858.SZ",
    ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
