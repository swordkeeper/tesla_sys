"""应用配置（通过环境变量或 backend/.env 覆盖，前缀 TESLA_）。"""

from functools import lru_cache
from pathlib import Path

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

    # 本地数据库根目录（DuckDB 元数据 + Parquet 数据湖），默认项目根目录下 data/
    data_dir: Path = _PROJECT_ROOT / "data"


@lru_cache
def get_settings() -> Settings:
    return Settings()
