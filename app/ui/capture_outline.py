"""Input-transparent markers drawn outside the physical capture rectangle."""
from __future__ import annotations

from PySide6.QtCore import QObject, QTimer, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QWidget

from ..capture import CaptureError, normalize_region
from ..config import get
from ..winutil import exclude_from_capture, hwnd_of, position_outline_edge, window_region
from .theme import themed


def outline_edges(region, width=3):
    x, y, w, h = region
    return ((x-width, y-width, w+2*width, width),
            (x-width, y+h, w+2*width, width),
            (x-width, y, width, h),
            (x+w, y, width, h))


class _Edge(QWidget):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint
                         | Qt.WindowType.WindowTransparentForInput
                         | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.color = QColor("#e7a68b")

    def place(self, rect) -> bool:
        # Set the location before showing so a new native window does not
        # flash in the default position. On Windows, place in physical pixels.
        if not position_outline_edge(hwnd_of(self), rect, fallback=self.setGeometry):
            return False
        if not self.isVisible():
            exclude_from_capture(hwnd_of(self))
            self.show()
            if not position_outline_edge(hwnd_of(self), rect, fallback=self.setGeometry):
                return False
        return True

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), self.color)


class CaptureOutline(QObject):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._cfg = {}
        self._paused_for_picker = False
        self._edges: list[_Edge] = []
        self._last_region = None
        self._timer = QTimer(self)
        self._timer.setInterval(250)
        self._timer.timeout.connect(self._refresh)

    def configure(self, cfg):
        self._cfg = cfg
        self._sync()

    def suspend_for_picker(self, suspended):
        self._paused_for_picker = suspended
        self._sync()

    def _sync(self):
        active = bool(get(self._cfg, "ui.show_capture_outline", False)) and not self._paused_for_picker
        following = get(self._cfg, "capture.mode") == "window"
        if active and following and get(self._cfg, "capture.window_title"):
            self._timer.start()
        else:
            self._timer.stop()
        if active:
            self._refresh()
        else:
            self._hide()

    def _refresh(self):
        try:
            if get(self._cfg, "capture.mode") == "window":
                region = normalize_region(window_region(get(self._cfg, "capture.window_title", "")))
            else:
                region = normalize_region(get(self._cfg, "capture.region"))
        except (CaptureError, LookupError):
            self._hide()
            return
        if not self._edges:
            self._edges = [_Edge() for _ in range(4)]
        color = QColor(themed("#e7a68b", get(self._cfg, "ui.theme")))
        for edge in self._edges:
            if edge.color != color:
                edge.color = color
                edge.update()
        if region == self._last_region:
            return
        if all(edge.place(rect) for edge, rect in zip(self._edges, outline_edges(region))):
            self._last_region = region
        else:
            self._hide()

    def _hide(self):
        self._last_region = None
        for edge in self._edges:
            edge.hide()

    def close(self):
        self._timer.stop()
        self._hide()
        for edge in self._edges:
            edge.close()
            edge.deleteLater()
        self._edges.clear()
