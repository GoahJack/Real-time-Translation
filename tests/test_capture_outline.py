import sys

import pytest
from PySide6.QtCore import Qt

from app.config import get, load, set_
from app.pipeline import Pipeline
from app.ui import capture_outline as module
from app.ui.overlay import Overlay
from app.ui.tray import Tray


def test_outline_edges_never_overlap_capture_and_keep_negative_origin():
    x, y, w, h = bounds = (-600, -20, 420, 300)
    edges = module.outline_edges(bounds)
    assert edges == ((-603, -23, 426, 3), (-603, 280, 426, 3),
                     (-603, -20, 3, 300), (-180, -20, 3, 300))
    assert all(left + width <= x or x + w <= left or top + height <= y or y + h <= top
               for left, top, width, height in edges)


@pytest.fixture
def simulated_placement(qapp, monkeypatch):
    def place(_hwnd, rect, *, fallback):
        fallback(*rect)
        return True
    monkeypatch.setattr(module, "position_outline_edge", place)
    monkeypatch.setattr(module, "exclude_from_capture", lambda _hwnd: True)


def test_menu_and_tray_share_outline_toggle_and_persist_preferences(simulated_placement):
    cfg = load()
    set_(cfg, "capture.region", [90, 100, 270, 130])
    pipe = Pipeline(cfg)
    overlay = Overlay(pipe, cfg)
    tray = Tray(overlay, pipe)
    outline = overlay.capture_outline
    action = overlay.action_capture_outline
    try:
        assert action in tray.contextMenu().actions()
        assert not action.isChecked() and not outline._edges
        action.trigger()
        assert action.isChecked() and get(load(), "ui.show_capture_outline")
        assert all(edge.isVisible() for edge in outline._edges)
        for edge in outline._edges:
            assert edge.windowFlags() & Qt.WindowType.WindowTransparentForInput
            assert edge.windowFlags() & Qt.WindowType.WindowDoesNotAcceptFocus
            assert edge.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        assert not outline._timer.isActive()  # fixed area never needs polling
        outline.suspend_for_picker(True)
        assert not any(edge.isVisible() for edge in outline._edges)
        set_(cfg, "capture.region", [20, 30, 500, 200])
        overlay.apply_config(cfg)
        assert not any(edge.isVisible() for edge in outline._edges)
        outline.suspend_for_picker(False)
        assert [edge.geometry().getRect() for edge in outline._edges] == list(
            module.outline_edges((20, 30, 500, 200)))
        action.trigger()
        assert not any(edge.isVisible() for edge in outline._edges)
        assert not get(load(), "ui.show_capture_outline")
    finally:
        tray.deleteLater()
        overlay.close()
        pipe.stop()
    assert not outline._edges


def test_outline_follows_window_and_hides_when_no_longer_available(simulated_placement, monkeypatch):
    outline = module.CaptureOutline()
    cfg = load()
    set_(cfg, "ui.show_capture_outline", True)
    set_(cfg, "capture.mode", "window")
    set_(cfg, "capture.window_title", "Example VM")
    region = [50, 50, 300, 200]
    calls = []

    def window(title):
        calls.append(title)
        if not region:
            raise LookupError("minimized")
        return region

    monkeypatch.setattr(module, "window_region", window)
    try:
        outline.configure(cfg)
        assert outline._timer.isActive()
        assert outline._last_region == (50, 50, 300, 200)
        region[0] = 250
        outline._timer.timeout.emit()
        assert outline._last_region == (250, 50, 300, 200)
        region.clear()
        outline._timer.timeout.emit()
        assert not any(edge.isVisible() for edge in outline._edges)
        region[:] = [80, 90, 300, 200]
        outline._timer.timeout.emit()
        assert outline._last_region == (80, 90, 300, 200)
        assert all(edge.isVisible() for edge in outline._edges)
        assert calls == ["Example VM"] * 4
    finally:
        outline.close()
    assert not outline._timer.isActive()


@pytest.mark.skipif(sys.platform != "win32", reason="requires the Windows window manager")
def test_windows_outline_uses_native_geometry_without_input_focus(qapp):
    if qapp.platformName() != "windows":
        pytest.skip("requires the native Qt Windows platform")
    from app.winutil import GWL_EXSTYLE, WS_EX_TRANSPARENT, hwnd_of, user32, window_rect

    edge = module._Edge()
    # Native geometry far outside the desktop: don't flash a border over the
    # user's work even when running this in an attached interactive session.
    rect = (-22000, -22000, 80, 3)
    foreground = user32.GetForegroundWindow()
    try:
        assert edge.place(rect)
        qapp.processEvents()
        hwnd = hwnd_of(edge)
        assert window_rect(hwnd) == rect
        assert user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE) & WS_EX_TRANSPARENT
        assert user32.GetForegroundWindow() == foreground
    finally:
        edge.close()
