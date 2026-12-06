"""窗口与全局热键（真实桌面环境）。"""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes

import pytest

from app.hotkeys import HotkeyManager, format_spec, parse_spec
from app.winutil import enum_visible_windows, hwnd_of, window_rect

user32 = ctypes.windll.user32 if hasattr(ctypes, "windll") else None
WM_HOTKEY = 0x0312


# --------------------------------------------------------------------------- #
# 热键解析
# --------------------------------------------------------------------------- #
def test_parse_spec_basic():
    mods, vk = parse_spec("Ctrl+Alt+R")
    assert vk == ord("R")
    assert mods & 0x0002 and mods & 0x0001


def test_parse_spec_function_key():
    mods, vk = parse_spec("ctrl+shift+f12")
    assert vk == 0x7B
    assert mods & 0x0004


def test_parse_spec_invalid():
    assert parse_spec("") is None
    assert parse_spec("Ctrl+Alt") is None
    assert parse_spec("Hyper+Q") is None


def test_format_spec_roundtrip():
    spec = "Ctrl+Alt+F5"
    mods, vk = parse_spec(spec)
    assert format_spec(mods, vk) == spec


# --------------------------------------------------------------------------- #
# 真实热键注册 + 消息派发
# --------------------------------------------------------------------------- #
class _Msg(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("message", ctypes.c_uint),
        ("wParam", wintypes.WPARAM),
        ("lParam", wintypes.LPARAM),
        ("time", ctypes.c_uint),
        ("pt", wintypes.POINT),
    ]


def _pump(ms: int, until=None) -> None:
    deadline = time.time() + ms / 1000.0
    msg = _Msg()
    while time.time() < deadline:
        if until is not None and until():
            return
        if user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))
        else:
            time.sleep(0.02)


@pytest.mark.skipif(user32 is None, reason="requires Windows desktop")
def test_register_hotkey_and_receive_it():
    fired: list[int] = []
    manager = HotkeyManager()
    try:
        ok = manager.register("demo", "Ctrl+Alt+Shift+F9", lambda: fired.append(1))
        if not ok:
            pytest.skip(f"热键被占用或不可用：{manager.last_errors}")
        hk_id = next(iter(manager._callbacks))
        # 模拟系统投递 WM_HOTKEY，验证 WNDPROC 回调链路
        user32.PostMessageW(manager._hwnd, WM_HOTKEY, hk_id, 0)
        _pump(2000, until=lambda: bool(fired))
        assert fired == [1]
    finally:
        manager.close()


def test_register_invalid_spec_reports_error():
    manager = HotkeyManager()
    try:
        assert not manager.register("bad", "Ctrl+Alt", lambda: None)
        assert manager.last_errors
    finally:
        manager.close()


# --------------------------------------------------------------------------- #
# 窗口工具
# --------------------------------------------------------------------------- #
@pytest.mark.skipif(user32 is None, reason="requires Windows desktop")
def test_enum_visible_windows_finds_self(qapp):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QWidget

    window = QWidget()
    window.setWindowFlag(Qt.FramelessWindowHint, True)
    window.setWindowTitle("TT-Test-Window-窗口")
    window.resize(300, 200)
    window.move(200, 160)
    window.show()
    qapp.processEvents()
    try:
        titles = [title for _hwnd, title in enum_visible_windows()]
        assert any("TT-Test-Window" in title for title in titles)

        hwnd = hwnd_of(window)
        rect = window_rect(hwnd)
        assert rect is not None
        _x, _y, width, height = rect
        dpr = float(qapp.primaryScreen().devicePixelRatio())
        assert abs(width - round(300 * dpr)) <= 2
        assert abs(height - round(200 * dpr)) <= 2
    finally:
        window.close()

@pytest.mark.skipif(user32 is None, reason="requires Windows desktop")
def test_find_window_and_region(qapp):
    from PySide6.QtWidgets import QWidget

    from app.winutil import find_window, hwnd_of, window_region

    w = QWidget()
    w.setWindowTitle("TT window probe 42")
    w.setGeometry(150, 160, 320, 200)
    w.show()
    qapp.processEvents()
    time.sleep(0.3)
    qapp.processEvents()
    try:
        assert find_window("tt window probe") == hwnd_of(w)
        rect = window_region("tt window probe")
        assert rect[2] >= 300 and rect[3] >= 180
        assert find_window("no-such-title-xyzq") is None
    finally:
        w.close()
        w.deleteLater()
        qapp.processEvents()


def test_window_region_missing_title_raises():
    from app.winutil import window_region

    with pytest.raises(LookupError):
        window_region("no-such-title-xyzq")
