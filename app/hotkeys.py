"""全局热键：RegisterHotKey + 隐藏 message-only 窗口接收 WM_HOTKEY。

不依赖第三方 hook，不需要管理员权限。
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes

user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None
kernel32 = ctypes.windll.kernel32 if user32 else None

# 显式声明签名：不声明时 64 位 LPARAM/HWND 会被按 32 位 int 处理而溢出。
if user32 is not None:
    kernel32.GetModuleHandleW.restype = wintypes.HANDLE
    user32.RegisterClassW.restype = ctypes.c_ushort
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD,
        wintypes.LPCWSTR,
        wintypes.LPCWSTR,
        wintypes.DWORD,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.HWND,
        ctypes.c_void_p,
        wintypes.HANDLE,
        ctypes.c_void_p,
    ]
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.DefWindowProcW.argtypes = [
        wintypes.HWND,
        ctypes.c_uint,
        wintypes.WPARAM,
        wintypes.LPARAM,
    ]
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_uint, ctypes.c_uint]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.UnregisterHotKey.restype = wintypes.BOOL
    user32.DestroyWindow.argtypes = [wintypes.HWND]
    user32.DestroyWindow.restype = wintypes.BOOL

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

_HWND_MESSAGE = wintypes.HWND(-3)
_WNDPROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
    ctypes.c_ssize_t, wintypes.HWND, ctypes.c_uint, wintypes.WPARAM, wintypes.LPARAM
)


class _WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", ctypes.c_uint),
        ("lpfnWndProc", _WNDPROC),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


def parse_spec(spec: str) -> tuple[int, int] | None:
    """'Ctrl+Alt+R' -> (mods, vk)。解析失败返回 None。"""
    if not spec:
        return None
    mods = 0
    vk = 0
    for raw in str(spec).split("+"):
        part = raw.strip().lower()
        if not part:
            continue
        if part in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif part == "alt":
            mods |= MOD_ALT
        elif part == "shift":
            mods |= MOD_SHIFT
        elif part in ("win", "cmd", "meta"):
            mods |= MOD_WIN
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            vk = 0x70 + int(part[1:]) - 1
        elif part in ("space", "enter", "tab", "esc"):
            vk = {"space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B}[part]
        else:
            return None
    if vk == 0:
        return None
    return mods, vk


def format_spec(mods: int, vk: int) -> str:
    names = []
    if mods & MOD_CONTROL:
        names.append("Ctrl")
    if mods & MOD_ALT:
        names.append("Alt")
    if mods & MOD_SHIFT:
        names.append("Shift")
    if mods & MOD_WIN:
        names.append("Win")
    if 0x70 <= vk <= 0x87:
        names.append(f"F{vk - 0x6F}")
    else:
        names.append(chr(vk))
    return "+".join(names)


class HotkeyManager:
    """注册全局热键；回调在主线程的 Qt 事件循环里触发（由调用方转到 Qt 信号）。"""

    def __init__(self) -> None:
        self._hwnd = None
        self._callbacks: dict[int, tuple[str, object]] = {}
        self._next_id = 0xA100
        self._proc = _WNDPROC(self._wndproc_ref)
        self._class_name = f"TT_Hotkey_{id(self)}"
        self._registered_class = False
        self.last_errors: list[str] = []

    # ------------------------------------------------------------------ #
    def _ensure_window(self) -> bool:
        if user32 is None:
            return False
        if self._hwnd:
            return True
        hinst = kernel32.GetModuleHandleW(None)
        if not self._registered_class:
            wc = _WNDCLASSW()
            wc.lpfnWndProc = self._proc
            wc.hInstance = hinst
            wc.lpszClassName = self._class_name
            user32.RegisterClassW(ctypes.byref(wc))
            self._registered_class = True
        hwnd = user32.CreateWindowExW(
            0, self._class_name, "TT", 0, 0, 0, 0, 0, _HWND_MESSAGE, None, hinst, None
        )
        if not hwnd:
            return False
        self._hwnd = hwnd
        return True

    def _wndproc_ref(self, hwnd, msg, wparam, lparam):
        try:
            if msg == WM_HOTKEY:
                entry = self._callbacks.get(int(wparam))
                if entry:
                    _name, callback = entry
                    try:
                        callback()
                    except Exception:  # noqa: BLE001
                        pass
                return 0
        except Exception:  # noqa: BLE001
            pass
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # ------------------------------------------------------------------ #
    def register(self, name: str, spec: str, callback) -> bool:
        parsed = parse_spec(spec)
        if not parsed:
            self.last_errors.append(f"{name}: 无法解析热键 {spec!r}")
            return False
        if not self._ensure_window():
            self.last_errors.append(f"{name}: 创建消息窗口失败")
            return False
        mods, vk = parsed
        hk_id = self._next_id
        self._next_id += 1
        ok = user32.RegisterHotKey(self._hwnd, hk_id, mods | MOD_NOREPEAT, vk)
        if not ok:
            self.last_errors.append(f"{name}: 热键 {spec} 已被其它程序占用")
            return False
        self._callbacks[hk_id] = (name, callback)
        return True

    def unregister_all(self) -> None:
        if not self._hwnd:
            return
        for hk_id in list(self._callbacks):
            user32.UnregisterHotKey(self._hwnd, hk_id)
        self._callbacks.clear()

    def close(self) -> None:
        self.unregister_all()
        if self._hwnd:
            user32.DestroyWindow(self._hwnd)
            self._hwnd = None
