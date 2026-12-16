"""分时行情：给「大红球」页面提供当前股票的当日分时曲线。

数据全部来自本地通达信 TQ（1 分钟 K 线还原分时，均价按成交额/成交量累计算），
不含任何模拟值。
"""

from __future__ import annotations

import threading
import time
from datetime import date, datetime

from app.providers.tdx_tq import TdxTqProvider, TqUnavailable

_CACHE_TTL = 1.0
_lock = threading.Lock()
_cache: dict[str, object] = {"key": "", "at": 0.0, "value": None}

# TQ 分钟线盘中不更新，确认过是旧数据后暂停一段时间再试，避免每秒重复初始化
_TQ_RETRY = 300.0
_provider: TdxTqProvider | None = None
_tq_stale_until = 0.0


def _get_provider() -> TdxTqProvider:
    global _provider
    if _provider is None:
        _provider = TdxTqProvider()
    return _provider


def _to_tq_symbol(code: str) -> str:
    """六位代码补市场后缀，与库内 600519.SH 形式一致。"""
    text = code.strip().upper()
    if "." in text:
        return text
    digits = "".join(ch for ch in text if ch.isdigit())
    if len(digits) != 6:
        return text
    if digits[0] in "695":
        return f"{digits}.SH"
    if digits[0] in "48":
        return f"{digits}.BJ"
    return f"{digits}.SZ"


class IntradayService:
    """读取单只股票的当日分时（真实数据，按秒缓存）。"""

    def build(self, code: str) -> dict[str, object]:
        global _tq_stale_until
        symbol = _to_tq_symbol(code)
        now = time.monotonic()
        with _lock:
            if _cache["key"] == symbol and now - float(_cache["at"]) < _CACHE_TTL:
                return _cache["value"]  # type: ignore[return-value]

        payload = {
            "code": code,
            "symbol": symbol,
            "source": "",
            "prev_close": None,
            "date": "",
            "points": [],
        }
        minutes = []
        if time.monotonic() >= _tq_stale_until:
            try:
                provider = _get_provider()
                minutes = provider.fetch_bars("1m", [symbol], count=300)
            except Exception:  # noqa: BLE001 - 取数失败时尝试其它来源
                minutes = []

        if minutes:
            last_day: date = max(row["ts"] for row in minutes).date()
            # 通达信 TQ 的分钟线盘中不更新，若不是当日则改用同花顺分时序列，
            # 否则曲线会和大单圆圈落在不同交易日。
            if last_day == date.today():
                today_rows = [row for row in minutes if row["ts"].date() == last_day]
                today_rows.sort(key=lambda row: row["ts"])
                payload["source"] = "tq"
                payload["date"] = last_day.isoformat()
                payload["prev_close"] = self._prev_close(provider, symbol, last_day)
                payload["points"] = _to_points(today_rows)
            else:
                _tq_stale_until = time.monotonic() + _TQ_RETRY

        if not payload["points"]:
            payload.update(_from_pricechange(code))

        with _lock:
            _cache["key"] = symbol
            _cache["at"] = now
            _cache["value"] = payload
        return payload

    @staticmethod
    def _prev_close(provider: TdxTqProvider, symbol: str, today: date) -> float | None:
        try:
            days = provider.fetch_bars("1d", [symbol], count=5)
        except Exception:  # noqa: BLE001
            return None
        earlier = [row for row in days if row["ts"].date() < today and row["close"]]
        if not earlier:
            return None
        return float(max(earlier, key=lambda row: row["ts"])["close"])


def _from_pricechange(code: str) -> dict[str, object]:
    """用同花顺分时涨跌幅还原价格曲线（缺成交量与均价，不臆造）。"""
    from app.services.bigorder_service import BigOrderService

    snapshot = BigOrderService().build(code)
    price = snapshot.get("price")
    profit = snapshot.get("profit_value")
    points = snapshot.get("pricechange") or []
    if not price or profit is None or not points:
        return {}

    prev_close = float(price) / (1 + float(profit) / 100)
    series: list[dict] = []
    for item in points:
        series.append(
            {
                "t": item["t"],
                "price": round(prev_close * (1 + float(item["pct"]) / 100), 3),
                "avg": None,
                "volume": 0,
            }
        )
    return {
        "source": "ths",
        "date": date.today().isoformat(),
        "prev_close": round(prev_close, 3),
        "points": series,
    }


def _to_points(rows: list[dict]) -> list[dict]:
    points: list[dict] = []
    total_volume = 0.0
    total_amount = 0.0
    for row in rows:
        close = row.get("close")
        if close is None:
            continue
        volume = float(row.get("volume") or 0.0)
        amount = float(row.get("amount") or 0.0)
        total_volume += volume
        total_amount += amount
        avg = total_amount / total_volume if total_volume > 0 else None
        ts: datetime = row["ts"]
        points.append(
            {
                "t": ts.strftime("%H:%M"),
                "price": round(float(close), 3),
                "avg": None if avg is None else round(avg, 3),
                "volume": round(volume, 2),
            }
        )
    return points
