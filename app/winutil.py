"""Windows 相关小工具：DPI、点击穿透、窗口枚举。"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020
WS_EX_LAYERED = 0x00080000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008

if user32 is not None:
    user32.GetWindowLongPtrW.restype = ctypes.c_longlong
    user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.SetWindowLongPtrW.restype = ctypes.c_longlong
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_longlong]
    user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                    ctypes.c_int, ctypes.c_int, wintypes.UINT]
    user32.SetWindowPos.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL


def enable_dpi_awareness() -> None:
    """必须在 QApplication 创建前调用。"""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_AWARE
        return
    except Exception:  # noqa: BLE001
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:  # noqa: BLE001
        pass


def hwnd_of(widget) -> int:
    return int(widget.winId())


def set_click_through(hwnd: int, enabled: bool) -> None:
    if user32 is None:
        return None
    style = user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
    if enabled:
        style |= WS_EX_TRANSPARENT | WS_EX_LAYERED
    else:
        style &= ~WS_EX_TRANSPARENT
        style |= WS_EX_LAYERED
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style)


def keep_topmost(hwnd: int) -> None:
    if user32 is None:
        return None
    HWND_TOPMOST = -1
    SWP_NOMOVE = 0x0002
    SWP_NOSIZE = 0x0001
    SWP_NOACTIVATE = 0x0010
    user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0,
                        SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE)


def enum_visible_windows() -> list[tuple[int, str]]:
    """枚举有标题的可见顶层窗口，供"按窗口捕获"选择。"""
    if user32 is None:
        return []
    result: list[tuple[int, str]] = []
    EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _cb(hwnd, _lparam):
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        title = buf.value.strip()
        if title:
            result.append((int(hwnd), title))
        return True

    user32.EnumWindows(EnumProc(_cb), 0)
    return result


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    if user32 is None:
        return None
    rect = wintypes.RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top


def find_window(title: str) -> int | None:
    """按标题子串（不区分大小写）找第一个可见窗口。"""
    needle = (title or "").strip().lower()
    if not needle:
        return None
    for hwnd, text in enum_visible_windows():
        if needle in text.lower():
            return hwnd
    return None


def window_region(title: str) -> tuple[int, int, int, int]:
    """跟随窗口模式：每次抓屏前用窗口当前位置当区域（物理像素，DPI 感知下）。"""
    hwnd = find_window(title)
    if not hwnd:
        raise LookupError(f"找不到标题含“{title}”的窗口")
    if user32.IsIconic(hwnd):
        raise LookupError(f"窗口已最小化：{title}")
    rect = window_rect(hwnd)
    if not rect:
        raise LookupError(f"无法读取窗口位置：{title}")
    if rect[2] < 40 or rect[3] < 40:
        raise LookupError(f"窗口太小或已最小化：{title}")
    return rect


def exclude_from_capture(hwnd: int) -> bool:
    """Exclude our own caption widget from supported Windows screen capture."""
    if user32 is None:
        return False
    fn = getattr(user32, "SetWindowDisplayAffinity", None)
    if fn is None:
        return False
    fn.argtypes = [wintypes.HWND, wintypes.DWORD]
    fn.restype = wintypes.BOOL
    return bool(fn(hwnd, 0x00000011))


def position_outline_edge(hwnd: int, rect: tuple[int, int, int, int], *, fallback) -> bool:
    """Position an unfocusable outline edge by physical screen pixels."""
    if user32 is None:
        fallback(*rect)
        return True
    HWND_TOPMOST = -1
    SWP_NOACTIVATE, SWP_NOOWNERZORDER = 0x0010, 0x0200
    return bool(user32.SetWindowPos(hwnd, HWND_TOPMOST, *rect, SWP_NOACTIVATE | SWP_NOOWNERZORDER))
