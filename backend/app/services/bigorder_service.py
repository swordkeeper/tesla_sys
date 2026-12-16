"""同花顺 Level2 主力大单：给「大红球」页面提供红绿圆圈数据。

接口与字段依据《大红球数据源分析》：
- GET https://vaserviece.10jqka.com.cn/Level2/index.php?op=mainMonitorDetail&stockcode=六位代码
- 必须带 Referer；返回 gzip 压缩的 JSON
- list[] 为当日逐笔主力大单（时间倒序），tradetype "1" 买 / "2" 卖，money 单位为元
- 一股一请求，官方建议单股缓存 30～60 秒，明确需要时缩短到 15～30 秒
"""

from __future__ import annotations

import gzip
import json
import threading
import time
import urllib.request

_API = "https://vaserviece.10jqka.com.cn/Level2/index.php?op=mainMonitorDetail&stockcode={code}"
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
    "Referer": "http://stockpage.10jqka.com.cn/",
    "Accept-Encoding": "gzip",
}
# 页面每 2 秒轮询一次，缓存略短于轮询间隔，保证每次都能拿到新数据
_CACHE_TTL = 1.8
_FAIL_COOLDOWN = 30.0

_lock = threading.Lock()
_cache: dict[str, dict[str, object]] = {}
_cooldown: dict[str, float] = {}


class BigOrderService:
    """读取单只股票的当日主力大单，按代码缓存。"""

    def build(self, code: str) -> dict[str, object]:
        digits = "".join(ch for ch in code if ch.isdigit())[:6]
        if len(digits) != 6:
            return _empty(code)

        now = time.monotonic()
        with _lock:
            cached = _cache.get(digits)
            if cached is not None and now - float(cached["at"]) < _CACHE_TTL:
                return cached["value"]  # type: ignore[return-value]
            if now < _cooldown.get(digits, 0.0):
                return cached["value"] if cached else _empty(code)  # type: ignore[return-value]

        try:
            value = _fetch(digits)
        except Exception:  # noqa: BLE001 - 网络失败时退避，页面继续用分时曲线
            with _lock:
                _cooldown[digits] = now + _FAIL_COOLDOWN
                cached = _cache.get(digits)
            return cached["value"] if cached else _empty(code)  # type: ignore[return-value]

        with _lock:
            _cache[digits] = {"at": now, "value": value}
            _cooldown.pop(digits, None)
        return value


def _fetch(digits: str) -> dict[str, object]:
    request = urllib.request.Request(_API.format(code=digits), headers=_HEADERS)
    with urllib.request.urlopen(request, timeout=15) as response:
        raw = response.read()
        if "gzip" in (response.headers.get("Content-Encoding") or ""):
            raw = gzip.decompress(raw)
    data = json.loads(raw.decode("utf-8"))
    if data.get("errorcode") != 0:
        raise RuntimeError(f"同花顺返回错误：{data.get('msg') or data.get('errorcode')}")

    title = data.get("title") or {}
    marks: list[dict[str, object]] = []
    for row in data.get("list") or []:
        try:
            money = float(row.get("money") or 0)
            price = float(row.get("avgprice") or 0)
        except (TypeError, ValueError):
            continue
        ctime = str(row.get("ctime") or "")
        if len(ctime) < 5 or money <= 0 or price <= 0:
            continue
        marks.append(
            {
                "t": ctime[:5],
                "time": ctime,
                "price": round(price, 3),
                "money": money,
                "lots": _parse_lots(row.get("volume")),
                "side": "buy" if str(row.get("tradetype")) == "1" else "sell",
                "nature": str(row.get("nature") or ""),
                "volume": str(row.get("volume") or ""),
            }
        )
    marks.sort(key=lambda item: str(item["t"]))

    return {
        "code": digits,
        "name": str(title.get("stockname") or ""),
        "price": _to_float(title.get("price")),
        "profit": str(title.get("profit") or ""),
        "profit_value": _to_float(str(title.get("profit") or "").replace("%", "")),
        "mainbuy": str(title.get("mainbuy") or ""),
        "mainsell": str(title.get("mainsell") or ""),
        "istrade": bool(title.get("istrade")),
        "marks": marks,
        "pricechange": _parse_pricechange(data.get("pricechange") or []),
    }


def _to_float(value: object) -> float | None:
    try:
        return float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _parse_lots(value: object) -> int:
    """「225手」→ 225。"""
    digits = "".join(ch for ch in str(value or "") if ch.isdigit())
    return int(digits) if digits else 0


def _parse_pricechange(rows: list) -> list[dict[str, object]]:
    """分钟级涨跌幅：{"1": "YYYYMMDDHHMM", "2525646": 百分比}。"""
    points: list[dict[str, object]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        stamp = str(row.get("1") or "")
        pct = _to_float(row.get("2525646"))
        if len(stamp) < 12 or pct is None:
            continue
        points.append({"t": f"{stamp[8:10]}:{stamp[10:12]}", "pct": pct})
    points.sort(key=lambda item: str(item["t"]))
    return points


def _empty(code: str) -> dict[str, object]:
    return {
        "code": code,
        "name": "",
        "price": None,
        "profit": "",
        "profit_value": None,
        "mainbuy": "",
        "mainsell": "",
        "istrade": False,
        "marks": [],
        "pricechange": [],
    }
