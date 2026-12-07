"""全屏框选捕获区域。"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from .theme import themed


class RegionPicker(QWidget):
    selection_cancelled = Signal()
    region_selected = Signal(list)  # [x, y, w, h] 物理像素

    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, False)
        self.setCursor(Qt.CrossCursor)
        self.setWindowTitle("选择翻译区域")
        self.theme = "paper"
        self._origin: QPoint | None = None
        self._sel = QRect()
        self._shots: list[tuple[QRect, object]] = []
        self._dpr = 1.0
        self._screen = None
        self._bounds = QRect()

    # ------------------------------------------------------------------ #
    def start(self) -> None:
        union = QRect()
        for screen in QGuiApplication.screens():
            union = union.united(screen.geometry())
        self.setGeometry(union)
        self._shots = []
        for screen in QGuiApplication.screens():
            rect = screen.geometry().translated(-union.topLeft())
            self._shots.append((rect, screen.grabWindow(0)))
        self._dpr = float(QGuiApplication.primaryScreen().devicePixelRatio()) or 1.0
        self._origin = None
        self._sel = QRect()
        self.show()
        self.setGeometry(union)
        self.raise_()
        self.activateWindow()

    # ------------------------------------------------------------------ #
    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 170))
        for rect, pixmap in self._shots:
            painter.drawPixmap(rect, pixmap)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 120))

        if self._sel.width() > 1 and self._sel.height() > 1:
            painter.save()
            painter.setClipRect(self._sel, Qt.IntersectClip)
            for rect, pixmap in self._shots:
                painter.drawPixmap(rect, pixmap)
            painter.restore()
            pen = QPen(QColor(themed("#e7a68b", self.theme)))
            pen.setWidth(2)
            painter.setPen(pen)
            painter.drawRect(self._sel.adjusted(0, 0, -1, -1))

            label = f"{int(self._sel.width() * self._dpr)} × {int(self._sel.height() * self._dpr)} px"
            painter.setPen(QColor(255, 255, 255))
            painter.drawText(self._sel.adjusted(6, 6, -6, -6), Qt.AlignLeft | Qt.AlignTop, label)

        painter.setPen(QColor(themed("#fff3e8", self.theme)))
        painter.drawText(
            self.rect().adjusted(0, 24, 0, 0),
            Qt.AlignHCenter | Qt.AlignTop,
            "在宿主机画面上拖住 Claude 回复正文 · Esc 取消 · 不必框住整台虚拟机",
        )

    # ------------------------------------------------------------------ #
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._origin = event.position().toPoint()
            self._screen = QGuiApplication.screenAt(event.globalPosition().toPoint())
            if self._screen is None:
                self._origin = None
                return
            self._dpr = self._screen.devicePixelRatio()
            self._bounds = self._screen.geometry().translated(-self.geometry().topLeft())
            self._sel = QRect(self._origin, self._origin)
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._origin is not None:
            self._sel = QRect(self._origin, event.position().toPoint()).normalized().intersected(self._bounds)
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._origin is None:
            return
        self._origin = None
        sel = self._sel
        if sel.width() < 16 or sel.height() < 16:
            self._sel = QRect()
            self.update()
            return
        top_left = sel.topLeft() + self.geometry().topLeft()
        origin = self._screen.geometry().topLeft()
        x = origin.x() + round((top_left.x() - origin.x()) * self._dpr)
        y = origin.y() + round((top_left.y() - origin.y()) * self._dpr)
        w = int(round(sel.width() * self._dpr))
        h = int(round(sel.height() * self._dpr))
        self.hide()
        self._shots.clear()
        self.region_selected.emit([x, y, w, h])

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.hide()
            self._shots.clear()
            self.selection_cancelled.emit()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event) -> None:  # noqa: N802
        self._shots = []
        super().closeEvent(event)
