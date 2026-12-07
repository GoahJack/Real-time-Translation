"""托盘图标与菜单。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .theme import ACCENT, CONTROLS, themed


def app_icon(theme: str = "paper") -> QIcon:
    pixmap = QPixmap(64, 64)
    pixmap.fill(Qt.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing, True)
    painter.setPen(Qt.NoPen)
    painter.setBrush(QColor(themed(ACCENT, theme)))
    painter.drawRoundedRect(3, 3, 58, 58, 15, 15)
    font = QFont("Microsoft YaHei UI")
    font.setPixelSize(36)
    font.setBold(True)
    painter.setFont(font)
    painter.setPen(QColor(themed("#fffdf9", theme)))
    painter.drawText(pixmap.rect(), Qt.AlignCenter, "译")
    painter.end()
    return QIcon(pixmap)


class Tray(QSystemTrayIcon):
    def set_theme(self, name: str) -> None:
        self.setIcon(app_icon(name))
        self._menu.setStyleSheet(themed(CONTROLS, name))

    def __init__(self, overlay, pipeline, parent=None) -> None:
        super().__init__(app_icon(), parent)
        self.overlay = overlay
        self.pipeline = pipeline
        self.setToolTip("屏译 Timely Translation")
        menu = QMenu()

        self.act_toggle = menu.addAction("显示 / 隐藏")
        self.act_toggle.triggered.connect(self._toggle_window)
        self.act_pause = menu.addAction("暂停")
        self.act_pause.triggered.connect(self._toggle_pause)
        menu.addSeparator()
        self.act_region = menu.addAction("选择翻译区域…")
        self.act_region.triggered.connect(self._pick_region)
        menu.addAction(overlay.action_capture_outline)
        self.act_settings = menu.addAction("设置…")
        self.act_settings.triggered.connect(self._open_settings)
        self.act_preview = menu.addAction("捕获自检…")
        self.act_preview.triggered.connect(self._open_preview)
        menu.addSeparator()
        self.act_quit = menu.addAction("退出")
        self.act_quit.triggered.connect(self._quit)
        self._menu = menu
        self.set_theme("paper")
        self.setContextMenu(menu)
        self.activated.connect(self._on_activated)

    # ------------------------------------------------------------------ #
    def _on_activated(self, reason) -> None:
        if reason == QSystemTrayIcon.Trigger:
            self._toggle_window()

    def _toggle_window(self) -> None:
        if self.overlay.isVisible():
            self.overlay.hide()
        else:
            self.overlay.show()
            self.overlay.raise_()
            self.overlay.activateWindow()

    def _toggle_pause(self) -> None:
        paused = self.pipeline.toggle_pause()
        self.act_pause.setText("继续" if paused else "暂停")
        self.overlay.btn_pause.setText("继续" if paused else "暂停")

    def _pick_region(self) -> None:
        self.overlay.hide()
        self.overlay.region_requested.emit()

    def _open_settings(self) -> None:
        self.overlay.settings_requested.emit()

    def _open_preview(self) -> None:
        self.overlay.preview_requested.emit()

    def _quit(self) -> None:
        self.overlay.quit_requested.emit()

    def sync_pause_text(self, paused: bool) -> None:
        self.act_pause.setText("继续" if paused else "暂停")
