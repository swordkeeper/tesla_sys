"""通达信 TQ 数据源（默认行情来源）。

TQ 是通达信客户端自带的取数接口（`TPythClient.dll` + `tqcenter.py`），
本模块只做只读取数，不改动通达信自身数据。

约定：
- 代码格式与库内一致：``600519.SH`` / ``000001.SZ``
- K 线 ``Volume`` 单位为股，``Amount`` 单位为万元，入库统一换算成元
- TQ 不提供逐笔成交，分时线用 1 分钟 K 线还原
"""

from __future__ import annotations

import sys
import threading
from datetime import date, datetime
from pathlib import Path

import pandas as pd

# 项目周期 → TQ 周期
PERIODS: dict[str, str] = {
    "1m": "1m",
    "5m": "5m",
    "30m": "30m",
    "1d": "1d",
    "1w": "1w",
    "1M": "1mon",
}

BAR_FIELDS = ["Open", "High", "Low", "Close", "Volume", "Amount"]

# TQ 的成交额单位是万元
AMOUNT_UNIT = 10_000.0


class TqUnavailable(RuntimeError):
    """TQ 不可用：插件缺失、通达信客户端未启动或初始化失败。"""


class TdxTqProvider:
    """通达信 TQ 只读取数封装。"""

    name = "tdx_tq"
    label = "通达信 TQ"

    def __init__(self, user_dir: str | Path | None = None) -> None:
        from app.core.config import get_settings

        self.user_dir = Path(user_dir or get_settings().tq_user_dir)
        self._lock = threading.RLock()
        self._tq = None
        self._initialized = False

    # ---- 连接 ----

    def _client(self):
        with self._lock:
            if self._tq is None:
                script = self.user_dir / "tqcenter.py"
                if not script.is_file():
                    raise TqUnavailable(f"未找到 TQ 插件：{script}")
                if str(self.user_dir) not in sys.path:
                    sys.path.insert(0, str(self.user_dir))
                try:
                    from tqcenter import tq  # noqa: PLC0415
                except Exception as exc:  # noqa: BLE001
                    raise TqUnavailable(f"导入 tqcenter 失败：{exc}") from exc
                self._tq = tq
            if not self._initialized:
                try:
                    # initialize 必须传一个真实存在的 py 路径
                    self._tq.initialize(str(Path(__file__).resolve()))
                except Exception as exc:  # noqa: BLE001
                    raise TqUnavailable(
                        f"TQ 初始化失败，请确认通达信客户端已启动：{exc}"
                    ) from exc
                self._initialized = True
            return self._tq

    def probe(self) -> dict[str, object]:
        """探测 TQ 是否可用，返回状态字典（不抛异常）。"""
        base = {"name": self.name, "label": self.label, "user_dir": str(self.user_dir)}
        try:
            symbols = list(self._client().get_stock_list("5") or [])
        except TqUnavailable as exc:
            return {**base, "available": False, "message": str(exc), "symbol_count": 0}
        except Exception as exc:  # noqa: BLE001
            return {**base, "available": False, "message": f"TQ 调用异常：{exc}", "symbol_count": 0}
        return {
            **base,
            "available": True,
            "message": f"已连接通达信 TQ，A 股 {len(symbols)} 只",
            "symbol_count": len(symbols),
        }

    # ---- 取数 ----

    def list_symbols(self) -> list[str]:
        """全部 A 股代码。"""
        return list(self._client().get_stock_list("5") or [])

    def fetch_bars(
        self,
        timeframe: str,
        symbols: list[str],
        count: int | None = None,
        start: date | datetime | None = None,
        end: date | datetime | None = None,
    ) -> list[dict]:
        """取 K 线，返回符合 bars 表结构的行列表（按时间升序）。"""
        period = PERIODS.get(timeframe)
        if period is None:
            raise ValueError(f"TQ 不支持周期 {timeframe!r}")
        if not symbols:
            return []

        kwargs: dict[str, object] = {
            "field_list": BAR_FIELDS,
            "stock_list": list(symbols),
            "period": period,
            "dividend_type": "none",
            "fill_data": False,
        }
        if start is not None or end is not None:
            if start is not None:
                kwargs["start_time"] = _fmt_time(start)
            if end is not None:
                kwargs["end_time"] = _fmt_time(end)
        elif count:
            kwargs["count"] = int(count)

        data = self._client().get_market_data(**kwargs)
        if not isinstance(data, dict):
            raise TqUnavailable(f"TQ 返回格式异常：{type(data)!r}")
        if data.get("error"):
            raise TqUnavailable(f"TQ 取数失败：{data.get('msg') or data.get('error')}")
        return _bars_to_rows(data)

    def latest_time(self, timeframe: str, symbols: list[str]) -> datetime | None:
        """数据源上该周期最新一根 K 线的时间。"""
        rows = self.fetch_bars(timeframe, symbols, count=1)
        return max((row["ts"] for row in rows), default=None)

    def symbol_names(self, symbols: list[str]) -> dict[str, str]:
        """批量查股票名称（单只失败不影响其它）。"""
        names: dict[str, str] = {}
        tq = self._client()
        for symbol in symbols:
            try:
                info = tq.get_stock_info(symbol) or {}
                names[symbol] = str(info.get("Name") or "")
            except Exception:  # noqa: BLE001
                names[symbol] = ""
        return names

    def stock_info(self, symbol: str) -> dict:
        """单只股票的基础信息（含 IsSTGP / IsQuitGP 等标志）。"""
        try:
            return dict(self._client().get_stock_info(symbol) or {})
        except Exception:  # noqa: BLE001
            return {}

    def more_info(self, symbol: str) -> dict:
        """单只股票的扩展行情，含总市值 Zsz 与流通市值 Ltsz（单位：亿元）。"""
        try:
            return dict(self._client().get_more_info(symbol) or {})
        except Exception:  # noqa: BLE001
            return {}

    def snapshot_price(self, symbol: str) -> str | None:
        """最新价（TQ 快照 Now）。"""
        try:
            snap = self._client().get_market_snapshot(symbol) or {}
            return snap.get("Now")
        except Exception:  # noqa: BLE001
            return None

    def match_symbol(self, keyword: str) -> str | None:
        """按名称或代码匹配股票，返回 600519.SH 形式。"""
        try:
            rows = self._client().get_match_stkinfo(keyword) or []
        except Exception:  # noqa: BLE001
            return None
        for row in rows:
            code = str((row or {}).get("Code") or "")
            if code:
                return code
        return None

    def trading_days(
        self,
        start: date | datetime,
        end: date | datetime,
        market: str = "SH",
    ) -> list[date]:
        """市场交易日（TQ 返回 YYYYMMDD 字符串列表）。"""
        raw = self._client().get_trading_dates(market, _fmt_time(start), _fmt_time(end), -1)
        days: list[date] = []
        for item in raw or []:
            text = str(item).strip()[:8]
            if len(text) == 8 and text.isdigit():
                days.append(date(int(text[:4]), int(text[4:6]), int(text[6:8])))
        return sorted(set(days))


def bars_to_ticks(rows: list[dict]) -> list[dict]:
    """把 1 分钟 K 线还原成分时快照行（TQ 无逐笔成交）。"""
    return [
        {
            "symbol": row["symbol"],
            "ts": row["ts"],
            "price": row["close"],
            "volume": row["volume"],
            "amount": row["amount"],
            "direction": None,
            "bid1": None,
            "ask1": None,
            "bid1_volume": None,
            "ask1_volume": None,
        }
        for row in rows
        if row["close"] is not None
    ]


# ---- 内部工具 ----


def _fmt_time(value: date | datetime) -> str:
    """TQ 只接受 YYYYMMDD 或 YYYYMMDDHHMMSS。"""
    if isinstance(value, datetime):
        return value.strftime("%Y%m%d%H%M%S")
    return value.strftime("%Y%m%d")


def _series(frame, symbol: str, index) -> pd.Series:
    if frame is None or not hasattr(frame, "columns") or symbol not in frame.columns:
        return pd.Series([None] * len(index), index=index, dtype="float64")
    return frame[symbol]


def _bars_to_rows(data: dict) -> list[dict]:
    close = data.get("Close")
    if close is None or not hasattr(close, "columns") or close.empty:
        return []

    index = close.index
    rows: list[dict] = []
    for symbol in close.columns:
        frame = pd.DataFrame(
            {
                "open": _series(data.get("Open"), symbol, index),
                "high": _series(data.get("High"), symbol, index),
                "low": _series(data.get("Low"), symbol, index),
                "close": _series(data.get("Close"), symbol, index),
                "volume": _series(data.get("Volume"), symbol, index),
                "amount": _series(data.get("Amount"), symbol, index),
            }
        ).dropna(subset=["close"])
        if frame.empty:
            continue
        frame["pre_close"] = frame["close"].shift(1)

        for ts, rec in frame.iterrows():
            rows.append(
                {
                    "symbol": symbol,
                    "ts": ts.to_pydatetime() if hasattr(ts, "to_pydatetime") else ts,
                    "open": _num(rec["open"]),
                    "high": _num(rec["high"]),
                    "low": _num(rec["low"]),
                    "close": _num(rec["close"]),
                    "pre_close": _num(rec["pre_close"]),
                    "volume": _num(rec["volume"]),
                    # 成交额：万元 → 元
                    "amount": None if pd.isna(rec["amount"]) else float(rec["amount"]) * AMOUNT_UNIT,
                    "trade_count": None,
                    "vwap": None,
                }
            )
    rows.sort(key=lambda row: (row["symbol"], row["ts"]))
    return rows


def _num(value) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(value)
