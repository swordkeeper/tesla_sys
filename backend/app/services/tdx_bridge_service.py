"""读取本机通达信当前正在查看的股票。

通达信把当前品种写在图表窗口标题里（形如「分析图表-浦发银行」），
这里用 Win32 枚举窗口标题取出名称，供嵌入页轮询，实现切换股票自动跟随。
不依赖任何第三方包，也不需要通达信主动发请求。
"""

from __future__ import annotations

import ctypes
import re
import threading
import time
from ctypes import wintypes

_user32 = ctypes.WinDLL("user32", use_last_error=True)

_ENUM_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

# 主窗口标题形如「通达信金融终端V7.73 - [行情报价-自选股]」
_MAIN_TITLE = re.compile(r"^通达信")
# 图表窗口标题形如「分析图表-峨眉山Ａ」
_CHART_TITLE = re.compile(r"^分析图表[-－]\s*(.+?)\s*$")

_CACHE_TTL = 0.6
_lock = threading.Lock()
_cache: dict[str, object] = {"at": 0.0, "value": None}

_symbol_lock = threading.Lock()
# 名称 -> 代码缓存（只缓存解析成功的，失败的按冷却时间重试，避免每秒都问 TQ）
_name_to_code: dict[str, str] = {}
_unresolved_until: dict[str, float] = {}
_FAIL_COOLDOWN = 30.0


def _normalise_name(name: str) -> str:
    return re.sub(r"\s+", "", name)


def _resolve_by_name(name: str) -> str:
    """用 TQ 的按名匹配查代码（单次调用，快且不阻塞）。"""
    key = _normalise_name(name)
    now = time.monotonic()
    with _symbol_lock:
        if now < _unresolved_until.get(key, 0.0):
            return ""
    try:
        from app.providers.tdx_tq import TdxTqProvider

        symbol = TdxTqProvider().match_symbol(name)
    except Exception:  # noqa: BLE001 - TQ 不可用时按未匹配处理
        symbol = None
    if not symbol:
        with _symbol_lock:
            _unresolved_until[key] = now + _FAIL_COOLDOWN
        return ""
    code = symbol.split(".")[0]
    with _symbol_lock:
        _name_to_code[key] = code
        _unresolved_until.pop(key, None)
    return code


def _window_text(hwnd: int) -> str:
    buffer = ctypes.create_unicode_buffer(512)
    length = _user32.GetWindowTextW(hwnd, buffer, 512)
    return buffer.value if length else ""


def _collect_titles() -> tuple[bool, list[str]]:
    """返回（是否找到通达信主窗口, 该窗口下所有子窗口标题）"""
    titles: list[str] = []
    found = False

    def _child(hwnd: int, _param: int) -> bool:
        text = _window_text(hwnd)
        if text:
            titles.append(text)
        return True

    def _top(hwnd: int, _param: int) -> bool:
        nonlocal found
        text = _window_text(hwnd)
        if text and _MAIN_TITLE.match(text):
            found = True
            _user32.EnumChildWindows(hwnd, child_proc, 0)
        return True

    child_proc = _ENUM_PROC(_child)
    top_proc = _ENUM_PROC(_top)
    _user32.EnumWindows(top_proc, 0)
    return found, titles


def _probe() -> dict[str, object]:
    found, titles = _collect_titles()
    name = ""
    for title in titles:
        match = _CHART_TITLE.match(title)
        if match:
            name = match.group(1)
    return {"available": found, "name": name}


class TdxBridgeService:
    """把通达信当前品种暴露给嵌入页轮询。"""

    def current(self) -> dict[str, object]:
        now = time.monotonic()
        with _lock:
            cached = _cache.get("value")
            if cached is not None and now - float(_cache["at"]) < _CACHE_TTL:
                return cached  # type: ignore[return-value]
        try:
            value = _probe()
        except Exception:  # noqa: BLE001 - 读窗口失败时降级为不可用
            value = {"available": False, "name": ""}
        name = str(value.get("name") or "")
        with _symbol_lock:
            code = _name_to_code.get(_normalise_name(name), "")
        if name and not code:
            code = _resolve_by_name(name)
        value["code"] = code
        with _lock:
            _cache["at"] = now
            _cache["value"] = value
        return value
