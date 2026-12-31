"""数据维护服务：汇总库内覆盖情况，并从通达信 TQ 增量同步行情。

职责边界：只做「取数 → 归一 → 落库 → 汇总」，不直接操作 DuckDB/Parquet，
写库统一走 :class:`app.db.MarketStore`（双份冗余结构由存储层负责）。
"""

from __future__ import annotations

import json
import os
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from app.core.config import get_settings
from app.db import MarketStore
from app.db.datasets import DATASETS
from app.providers.tdx_tq import TdxTqProvider, TqUnavailable, bars_to_ticks

# 数据集 → TQ 周期（ticks 由 1 分钟 K 线还原）
DATASET_PERIODS: dict[str, str] = {
    "bars_1d": "1d",
    "bars_1w": "1w",
    "bars_1mo": "1M",
    "bars_1m": "1m",
    "bars_5m": "5m",
    "bars_30m": "30m",
    "ticks": "1m",
}

# 「数据维护」页展示顺序：先看日/周/月，再看分钟与分时
DATASET_ORDER = ("bars_1d", "bars_1w", "bars_1mo", "bars_1m", "bars_5m", "bars_30m", "ticks")

# 分钟级数据集
INTRADAY_DATASETS = {"bars_1m", "bars_5m", "bars_30m", "ticks"}

# 首次同步的默认根数
DEFAULT_COUNTS = {"1d": 250, "1w": 300, "1M": 120}

# 磁盘占用缓存（后台线程刷新，页面不阻塞）
_DISK_CACHE: dict = {"value": None, "at": 0.0, "computing": False, "loaded": False}


class MarketSyncService:
    """数据维护页的业务入口。"""

    def __init__(
        self,
        store: MarketStore | None = None,
        provider: TdxTqProvider | None = None,
    ) -> None:
        self.store = store or MarketStore()
        self.provider = provider or TdxTqProvider()

    # ---- 概览 ----

    def status(self, *, check_source: bool = False) -> dict:
        """库内覆盖情况 + 数据源最新时间 + 最近入库日志。"""
        # 打开页面或查看任务状态只读本地库。显式检查源时才调用看盘客户端。
        if check_source:
            probe = self.provider.probe()
        else:
            probe = {
                "name": self.provider.name, "label": self.provider.label,
                "user_dir": str(self.provider.user_dir), "symbol_count": 0,
                "available": (self.provider.user_dir / "tqcenter.py").is_file(),
                "message": "仅检查本机插件文件，未连接看盘客户端。",
            }
        coverage = self._coverage()
        symbol_pool: set[str] = set()
        starts: list[datetime] = []
        ends: list[datetime] = []
        datasets = []
        for name in DATASET_ORDER:
            spec = DATASETS[name]
            items = coverage.get(name, [])
            stored_end = _max_dt(item["end_ts"] for item in items)
            latest = None
            if check_source and probe["available"]:
                symbols = [item["symbol"] for item in items[:3]] or list(
                    get_settings().focus_symbols[:1]
                )
                try:
                    latest = self.provider.latest_time(DATASET_PERIODS[name], symbols)
                except Exception:  # noqa: BLE001
                    latest = None
            datasets.append(
                {
                    "dataset": name,
                    "description": spec.description,
                    "period": DATASET_PERIODS[name],
                    "symbols": len(items),
                    "start_ts": _iso(_min_dt(item["start_ts"] for item in items)),
                    "end_ts": _iso(stored_end),
                    "rows": sum(int(item["row_count"]) for item in items),
                    "updated_at": _iso(_max_dt(item["updated_at"] for item in items)),
                    "source_latest": _iso(latest),
                    "pending": bool(latest and (stored_end is None or latest > stored_end)),
                }
            )
            for item in items:
                symbol_pool.add(item["symbol"])
                if item["start_ts"] is not None:
                    starts.append(item["start_ts"])
                if item["end_ts"] is not None:
                    ends.append(item["end_ts"])

        disk = self._disk_usage_cached()
        return {
            "provider": probe,
            "data_dir": str(self.store.data_dir),
            "storage": {
                "symbol_root": str(self.store.symbol_root),
                "date_root": str(self.store.date_root),
            },
            "symbols_total": len(symbol_pool),
            "range": {"start": _iso(_min_dt(starts)), "end": _iso(_max_dt(ends))},
            "disk": disk,
            "datasets": datasets,
            "log": self._log(limit=12),
        }

    def log(self, limit: int = 50) -> list[dict]:
        return self._log(limit=limit)

    # ---- 同步 ----

    def sync(
        self,
        timeframes: list[str] | None = None,
        symbols: list[str] | None = None,
        intraday_days: int = 3,
        daily_count: int = 250,
    ) -> dict:
        """从 TQ 拉取最新数据并写入本地库；返回每个数据集的结果。"""
        probe = self.provider.probe()
        if not probe["available"]:
            raise TqUnavailable(str(probe["message"]))

        targets = [name for name in (timeframes or DATASET_ORDER) if name in DATASET_PERIODS]
        if not targets:
            raise ValueError(f"没有可同步的数据集，可选：{', '.join(DATASET_ORDER)}")

        requested = [_normalize_symbol(symbol) for symbol in (symbols or []) if symbol.strip()]
        coverage = self._coverage()
        started_at = datetime.now()
        items: list[dict] = []
        synced_symbols: set[str] = set()

        for name in targets:
            period = DATASET_PERIODS[name]
            stored = coverage.get(name, [])
            target_symbols = requested or [item["symbol"] for item in stored] or list(
                get_settings().focus_symbols
            )
            try:
                rows, start_ts, end_ts = self._fetch(
                    name, period, target_symbols, stored, intraday_days, daily_count
                )
                if not rows:
                    items.append(
                        _item(name, "empty", 0, target_symbols, None, None, "数据源没有返回数据")
                    )
                    continue
                written = self._write(name, rows)
                synced_symbols.update(row["symbol"] for row in rows)
                items.append(
                    _item(
                        name,
                        "success",
                        written,
                        sorted({row["symbol"] for row in rows}),
                        start_ts,
                        end_ts,
                        f"写入 {written} 行",
                    )
                )
            except Exception as exc:  # noqa: BLE001
                items.append(_item(name, "failed", 0, target_symbols, None, None, str(exc)[:300]))

        names = self.provider.symbol_names(sorted(synced_symbols)) if synced_symbols else {}
        if names:
            self._save_securities(names)

        return {
            "started_at": _iso(started_at),
            "finished_at": _iso(datetime.now()),
            "items": items,
        }

    def _fetch(
        self,
        name: str,
        period: str,
        symbols: list[str],
        stored: list[dict],
        intraday_days: int,
        daily_count: int,
    ) -> tuple[list[dict], str | None, str | None]:
        """取一个数据集的数据，返回 (行, 起始, 结束)。"""
        if name in INTRADAY_DATASETS:
            start = date.today() - timedelta(days=max(1, int(intraday_days)))
            rows = self.provider.fetch_bars(period, symbols, start=start, end=date.today())
        else:
            # 已有足量数据的证券增量补齐，新证券或历史过短的按首次根数全量拉取
            stored_map = {
                item["symbol"]: item for item in stored if item["end_ts"] is not None
            }
            needed = int(daily_count) if period == "1d" else DEFAULT_COUNTS[period]
            rows = []
            fresh = [
                symbol
                for symbol in symbols
                if symbol not in stored_map
                or int(stored_map[symbol]["row_count"] or 0) < needed
            ]
            if fresh:
                rows.extend(self.provider.fetch_bars(period, fresh, count=needed))
            existing = [symbol for symbol in symbols if symbol not in fresh]
            if existing:
                # 多取几天做重叠，靠主键去重保证幂等
                overlap = timedelta(days=10 if period == "1d" else 40)
                oldest = min(stored_map[symbol]["end_ts"] for symbol in existing)
                rows.extend(
                    self.provider.fetch_bars(
                        period,
                        existing,
                        start=(oldest - overlap).date(),
                        end=date.today(),
                    )
                )
        if not rows:
            return [], None, None
        return (
            rows,
            _iso(min(row["ts"] for row in rows)),
            _iso(max(row["ts"] for row in rows)),
        )

    def _write(self, name: str, rows: list[dict]) -> int:
        if name == "ticks":
            # 分时同时保留 1 分钟 K 线，便于图表与回测复用
            self.store.write_bars("1m", rows)
            return self.store.write_ticks(bars_to_ticks(rows)).rows
        return self.store.write_bars(DATASET_PERIODS[name], rows).rows

    def _save_securities(self, names: dict[str, str]) -> None:
        rows = [
            {
                "symbol": symbol,
                "name": name or symbol,
                "sec_type": "stock",
                "exchange": symbol.split(".")[-1],
                "board": None,
                "industry": None,
                "list_date": None,
                "delist_date": None,
                "is_active": True,
                "extras": None,
            }
            for symbol, name in names.items()
        ]
        try:
            self.store.upsert_securities(rows)
        except Exception:  # noqa: BLE001
            pass  # 名称只是辅助信息，失败不影响行情入库

    # ---- 内部 ----

    def _disk_usage_cached(self) -> dict:
        """磁盘统计走后台线程 + 1 小时缓存（落盘），避免按日目录过多时拖慢页面。"""
        if not _DISK_CACHE["loaded"]:
            _DISK_CACHE["loaded"] = True
            cached = self._load_disk_cache()
            if cached:
                _DISK_CACHE["value"] = cached.get("value")
                _DISK_CACHE["at"] = float(cached.get("at") or 0)
        now = time.time()
        if _DISK_CACHE["value"] and now - _DISK_CACHE["at"] < 3600:
            return _DISK_CACHE["value"]
        if not _DISK_CACHE["computing"]:
            _DISK_CACHE["computing"] = True
            threading.Thread(target=self._refresh_disk, daemon=True).start()
        return _DISK_CACHE["value"] or {
            "total_bytes": 0,
            "total_files": 0,
            "by_symbol_bytes": 0,
            "by_date_bytes": 0,
            "meta_bytes": 0,
        }

    def _refresh_disk(self) -> None:
        try:
            _DISK_CACHE["value"] = self._disk_usage()
            _DISK_CACHE["at"] = time.time()
            self._save_disk_cache()
        finally:
            _DISK_CACHE["computing"] = False

    def _disk_cache_path(self):
        return self.store.lake_root / "_status" / "disk.json"

    def _load_disk_cache(self) -> dict | None:
        try:
            return json.loads(self._disk_cache_path().read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            return None

    def _save_disk_cache(self) -> None:
        try:
            path = self._disk_cache_path()
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps({"at": _DISK_CACHE["at"], "value": _DISK_CACHE["value"]}),
                encoding="utf-8",
            )
        except Exception:  # noqa: BLE001
            pass

    def _disk_usage(self) -> dict:
        """数据库占用：两份冗余数据 + 元数据（DuckDB / 状态文件）。"""
        symbol_bytes, symbol_files = _dir_stats(self.store.symbol_root)
        date_bytes, date_files = _dir_stats(self.store.date_root)
        meta_files = 0
        meta_bytes = 0
        for path in (self.store.catalog_path, self.store.lake_root / "_status"):
            size, files = _path_stats(path)
            meta_bytes += size
            meta_files += files
        return {
            "total_bytes": symbol_bytes + date_bytes + meta_bytes,
            "total_files": symbol_files + date_files + meta_files,
            "by_symbol_bytes": symbol_bytes,
            "by_date_bytes": date_bytes,
            "meta_bytes": meta_bytes,
        }

    def _coverage(self) -> dict[str, list[dict]]:
        table = self.store.coverage()
        grouped: dict[str, list[dict]] = {}
        for row in table.to_pylist():
            grouped.setdefault(row["dataset"], []).append(row)
        return grouped

    def _log(self, limit: int) -> list[dict]:
        return [
            {
                "id": int(row["id"]),
                "dataset": row["dataset"],
                "mode": row["mode"],
                "status": row["status"],
                "row_count": int(row["row_count"] or 0),
                "started_at": _iso(row["started_at"]),
                "finished_at": _iso(row["finished_at"]),
                "message": row["message"],
            }
            for row in self.store.ingest_log(limit=limit).to_pylist()
        ]


def _item(
    dataset: str,
    status: str,
    rows: int,
    symbols: list[str],
    start_ts: str | None,
    end_ts: str | None,
    message: str,
) -> dict:
    return {
        "dataset": dataset,
        "status": status,
        "rows": rows,
        "symbols": symbols,
        "start_ts": start_ts,
        "end_ts": end_ts,
        "message": message,
    }


def _normalize_symbol(symbol: str) -> str:
    """统一成 600519.SH 形式；纯 6 位数字按首位推断交易所。"""
    value = symbol.strip().upper()
    if "." in value:
        return value
    if not value.isdigit() or len(value) != 6:
        return value
    if value[0] in "69":
        return f"{value}.SH"
    if value[0] in "48":
        return f"{value}.BJ"
    return f"{value}.SZ"


def _iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.strftime("%Y-%m-%d %H:%M:%S")


def _min_dt(values) -> datetime | None:
    present = [value for value in values if value is not None]
    return min(present) if present else None


def _max_dt(values) -> datetime | None:
    present = [value for value in values if value is not None]
    return max(present) if present else None


def _dir_stats(path) -> tuple[int, int]:
    """递归统计目录大小与文件数。"""
    total = 0
    files = 0
    if not path.is_dir():
        return 0, 0
    for root, _dirs, names in os.walk(path):
        for name in names:
            try:
                total += os.path.getsize(os.path.join(root, name))
                files += 1
            except OSError:
                continue
    return total, files


def _path_stats(path) -> tuple[int, int]:
    if path.is_dir():
        return _dir_stats(path)
    if path.is_file():
        try:
            return path.stat().st_size, 1
        except OSError:
            return 0, 0
    return 0, 0


def invalidate_disk_cache() -> None:
    """下载/校验结束后清掉磁盘占用缓存，页面下次刷新即拿到新值。"""
    _DISK_CACHE["value"] = None
    _DISK_CACHE["at"] = 0.0
    _DISK_CACHE["loaded"] = False
    try:
        path = Path(get_settings().data_dir) / "market" / "_status" / "disk.json"
        if path.is_file():
            path.unlink()
    except Exception:  # noqa: BLE001
        pass
