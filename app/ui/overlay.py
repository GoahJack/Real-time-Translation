"""Compact, always-on-top workspace for reading and composing translations."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
                               QPushButton, QScrollArea, QSizeGrip, QVBoxLayout, QWidget)

from ..config import get, get_api_key, save_partial, set_
from ..pipeline import STATE_ERROR, STATE_IDLE, STATE_MONITORING, STATE_NOKEY, STATE_PAUSED, STATE_WORKING
from ..winutil import exclude_from_capture, hwnd_of, set_click_through

STATE = {
    STATE_IDLE: ("待开始", "#a9b9c7"),
    STATE_MONITORING: ("正在监听", "#76e3b8"),
    STATE_WORKING: ("处理中", "#ffd686"),
    STATE_PAUSED: ("已暂停", "#b0c0ce"),
    STATE_ERROR: ("需要关注", "#ffad9d"),
    STATE_NOKEY: ("待连接", "#ffd686"),
}

STYLE = """
QWidget { color:#edf5f3; font-family:'Microsoft YaHei UI','Noto Sans CJK SC','Segoe UI'; font-size:13px; }
QFrame#shell { background:#101c20; border:1px solid #334c4c; border-radius:17px; }
QFrame#composer { background:#15282b; border:1px solid #2b4446; border-radius:11px; }
QFrame#segment { background:#18292d; border-left:3px solid #4b8b79; border-radius:7px; }
QLabel#brand { font-size:19px; font-weight:700; }
QLabel#mark { background:#74e0b6; color:#102722; border-radius:9px; font-size:17px; font-weight:700; }
QLabel#eyebrow { color:#91b1b4; font-size:11px; font-weight:650; letter-spacing:1px; }
QLabel#muted { color:#a8bec3; font-size:11px; }
QLabel#source { color:#bed0d4; font-size:12px; }
QLabel#target { color:#f4faf6; }
QLabel#notice { color:#ffd693; }
QLabel#result { color:#b7ffe1; }
QPushButton { background:#213639; border:1px solid #3a5356; border-radius:7px; padding:6px 9px; }
QPushButton:hover { background:#2b494b; }
QPushButton:focus, QLineEdit:focus { border:1px solid #76e3b8; }
QPushButton:disabled { color:#8da2a4; background:#243334; }
QPushButton#primary { background:#82e9c1; color:#102823; font-weight:700; border:1px solid #82e9c1; }
QPushButton#primary:disabled { background:#334e46; color:#a3bab0; border-color:#334e46; }
QPushButton#banner { color:#ffe3ac; text-align:left; background:#322c20; border-color:#665739; }
QLineEdit { background:#0c171a; border:1px solid #365152; padding:8px 10px; border-radius:7px;
 selection-background-color:#326857; }
QScrollArea, QWidget#feed { background:transparent; border:0; }
QScrollBar:vertical { background:transparent; width:7px; }
QScrollBar::handle:vertical { background:#4a686b; border-radius:3px; min-height:22px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
QMenu { background:#1b2d30; border:1px solid #496166; padding:4px; }
QMenu::item { padding:7px 18px; }
QMenu::item:selected { background:#35544d; }
"""


def label(text="", name="", *, wrap=False, selectable=False):
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setTextFormat(Qt.PlainText)
    widget.setWordWrap(wrap)
    if selectable:
        widget.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    return widget


class SegmentCard(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("segment")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(13, 8, 12, 9)
        lay.setSpacing(4)
        self.source = label(name="source", wrap=True, selectable=True)
        self.target = label(name="target", wrap=True, selectable=True)
        lay.addWidget(self.source)
        lay.addWidget(self.target)
        self.value = None

    def set_row(self, row, show_original, font_size):
        src, dst = row.get("src", ""), row.get("dst", "")
        value = (src, dst, show_original, font_size)
        if self.value == value:
            return
        self.value = value
        self.source.setText(src)
        self.source.setVisible(bool(src) and show_original)
        self.target.setStyleSheet(f"font-size:{font_size}px;" + ("" if dst else "color:#94b4ad;"))
        self.target.setText(dst or "正在生成译文…")


class Overlay(QWidget):
    settings_requested = Signal()
    region_requested = Signal()
    preview_requested = Signal()
    quit_requested = Signal()

    def __init__(self, pipeline, cfg):
        super().__init__()
        self.cfg, self.pipeline = cfg, pipeline
        self._drag_origin = None
        self._collapsed = False
        self._expanded_size = [620, 435]
        self._rows = []
        self._cards = []
        self._result_text = ""
        self._key_present = bool(get_api_key(cfg))
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("屏译 · Timely Translation")
        self.setStyleSheet(STYLE)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        shell = QFrame()
        shell.setObjectName("shell")
        outer.addWidget(shell)
        root = QVBoxLayout(shell)
        root.setContentsMargins(15, 12, 15, 11)
        root.setSpacing(9)

        header = QHBoxLayout()
        mark = label("译", "mark")
        mark.setAlignment(Qt.AlignCenter)
        mark.setFixedSize(31, 31)
        header.addWidget(mark)
        header.addWidget(label("屏译", "brand"))
        self.status = label("●  待开始", "muted")
        header.addWidget(self.status)
        header.addStretch()
        self.btn_region = self._button("选择区域", self.region_requested.emit)
        self.btn_pause = self._button("开始", self._toggle_pause)
        self.btn_settings = self._button("设置", self.settings_requested.emit)
        self.btn_collapse = self._button("收起", self._toggle_collapse)
        self.btn_close = self._button("×", self._on_close)
        self.btn_close.setAccessibleName("退出屏译")
        for b in (self.btn_region, self.btn_pause, self.btn_settings, self.btn_collapse, self.btn_close):
            header.addWidget(b)
        root.addLayout(header)

        self.content = QWidget()
        body = QVBoxLayout(self.content)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(8)
        root.addWidget(self.content, 1)

        self.banner = self._button("连接翻译服务 ›", self.settings_requested.emit, "banner")
        body.addWidget(self.banner)

        streambar = QHBoxLayout()
        streambar.addWidget(label("屏幕字幕   EN → 中", "eyebrow"))
        streambar.addStretch()
        self.telemetry = label("本地 OCR  ·  仅上传识别后的文字", "muted")
        streambar.addWidget(self.telemetry)
        body.addLayout(streambar)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        feed = QWidget()
        feed.setObjectName("feed")
        self.stream = QVBoxLayout(feed)
        self.stream.setContentsMargins(0, 0, 4, 0)
        self.stream.setSpacing(7)
        self.empty = label("让英文出现在这里\n\n先选择屏幕区域，或在设置中跟随一个窗口。"
                           "\n滚动和新增内容会自动更新字幕。", "source", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        self.stream.addWidget(self.empty)
        self.stream.addStretch()
        self.scroll.setWidget(feed)
        body.addWidget(self.scroll, 1)

        composer = QFrame()
        composer.setObjectName("composer")
        lay = QVBoxLayout(composer)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(5)
        lay.addWidget(label("回译工作台   中 → EN", "eyebrow"))
        entry = QHBoxLayout()
        self.input = QLineEdit()
        self.input.setAccessibleName("输入要翻译成英文的中文")
        self.input.setPlaceholderText("输入中文，按 Enter 翻成英文")
        self.btn_translate = self._button("翻译", self._do_translate, "primary")
        self.input.returnPressed.connect(self._do_translate)
        entry.addWidget(self.input, 1)
        entry.addWidget(self.btn_translate)
        lay.addLayout(entry)
        self.result_row = QWidget()
        result_layout = QHBoxLayout(self.result_row)
        result_layout.setContentsMargins(0, 0, 0, 0)
        self.result = label(name="result", wrap=True, selectable=True)
        self.btn_copy = self._button("复制", self._copy_result)
        result_layout.addWidget(self.result, 1)
        result_layout.addWidget(self.btn_copy)
        result_layout.addWidget(self._button("收起", self._hide_result))
        lay.addWidget(self.result_row)
        self.result_row.hide()
        body.addWidget(composer)

        footer = QHBoxLayout()
        self.notice_label = label("", "notice", wrap=True)
        self.notice_label.hide()
        footer.addWidget(self.notice_label, 1)
        footer.addStretch(1)
        more = QPushButton("工具")
        menu = QMenu(more)
        menu.addAction("捕获自检", self.preview_requested.emit)
        menu.addAction("复制最新译文", self._copy_latest)
        menu.addAction("清空字幕", self.pipeline.reset_view)
        more.setMenu(menu)
        more.setFixedWidth(75)
        footer.addWidget(more)
        footer.addWidget(QSizeGrip(shell))
        body.addLayout(footer)

        pipeline.state_changed.connect(self._on_state)
        pipeline.rows_updated.connect(self._render)
        pipeline.notice.connect(self._on_notice)
        pipeline.input_result.connect(self._on_input_result)
        pipeline.stats_changed.connect(self._on_stats)
        self.apply_config(cfg)
        self._restore_geometry()

    def _button(self, text, handler, name=""):
        button = QPushButton(text)
        button.setObjectName(name)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(handler)
        return button

    def apply_config(self, cfg):
        self.cfg = cfg
        self._key_present = bool(get_api_key(cfg))
        self.banner.setVisible(not self._key_present)
        self.setWindowOpacity(max(0.45, min(1.0, float(get(cfg, "ui.opacity", 0.94)))))
        self.btn_region.setText("重选区域" if self.pipeline.has_source else "选择区域")
        self._render(self._rows)

    def _restore_geometry(self):
        size = get(self.cfg, "ui.size") or [620, 435]
        self._expanded_size = [max(500, int(size[0])), max(340, int(size[1]))]
        self.resize(*self._expanded_size)
        self._set_collapsed(bool(get(self.cfg, "ui.collapsed", False)))
        pos = get(self.cfg, "ui.pos")
        if pos and len(pos) == 2:
            p = QPoint(int(pos[0]), int(pos[1]))
            if any(screen.availableGeometry().contains(p) for screen in QGuiApplication.screens()):
                self.move(p)
                return
        screen = QGuiApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(max(geo.x(), geo.right() - self.width() - 22), geo.top() + 28)

    def _save_geometry(self):
        if not self._collapsed:
            self._expanded_size = [self.width(), self.height()]
        set_(self.cfg, "ui.pos", [self.x(), self.y()])
        set_(self.cfg, "ui.size", self._expanded_size)
        set_(self.cfg, "ui.collapsed", self._collapsed)
        try:
            save_partial(self.cfg, "ui.pos", "ui.size", "ui.collapsed")
        except OSError:
            pass

    def _on_state(self, state, message):
        text, color = STATE.get(state, (state, "#a9b9c7"))
        if state == STATE_WORKING and message:
            text = message
        self.status.setText("●  " + text)
        self.status.setStyleSheet(f"color:{color};font-weight:600;")
        self.btn_pause.setText("继续" if self.pipeline.paused else "暂停")
        self.btn_pause.setToolTip(message or text)

    def _on_notice(self, message):
        self.notice_label.setText(message[:400])
        self.notice_label.setVisible(bool(message))

    def _on_stats(self, stats):
        self.telemetry.setText(f"OCR {stats['ocr_ms']} ms  ·  译 {stats['translate_ms']} ms")
        self.telemetry.setToolTip(f"抓屏 {stats.get('capture_ms', 0)} ms；"
                                  f"跳过 {stats['skipped']} 帧；缓存命中 {stats['cache_hits']}")

    def _render(self, rows):
        self._rows = rows
        visible = rows[-80:]
        sb = self.scroll.verticalScrollBar()
        follow = sb.value() >= sb.maximum() - 8
        previous = sb.value()
        self.empty.setVisible(not visible)
        while len(self._cards) > len(visible):
            card = self._cards.pop()
            self.stream.removeWidget(card)
            card.hide()
            card.deleteLater()
        while len(self._cards) < len(visible):
            card = SegmentCard()
            self.stream.insertWidget(self.stream.count() - 1, card)
            self._cards.append(card)
        size = max(12, min(32, int(get(self.cfg, "ui.font_size", 16))))
        for card, row in zip(self._cards, visible):
            card.set_row(row, bool(get(self.cfg, "ui.show_original", True)), size)
        if follow:
            QTimer.singleShot(0, self.scroll, lambda: sb.setValue(sb.maximum()))
        else:
            sb.setValue(previous)

    def _toggle_pause(self):
        if self.pipeline.paused and not self.pipeline.has_source:
            self.region_requested.emit()
        elif self.pipeline.paused and not self._key_present:
            self.settings_requested.emit()
        else:
            self.pipeline.toggle_pause()

    def _set_collapsed(self, collapsed):
        if collapsed and not self._collapsed:
            self._expanded_size = [max(500, self.width()), max(340, self.height())]
        self._collapsed = collapsed
        self.content.setVisible(not collapsed)
        self.btn_collapse.setText("展开" if collapsed else "收起")
        self.setMinimumSize(490, 56 if collapsed else 340)
        self.resize(self._expanded_size[0], 57 if collapsed else self._expanded_size[1])

    def _toggle_collapse(self):
        self._set_collapsed(not self._collapsed)
        self._save_geometry()

    def focus_input(self):
        self.show()
        if self._collapsed:
            self._set_collapsed(False)
        self.raise_()
        self.activateWindow()
        self.input.setFocus()

    def _do_translate(self):
        text = self.input.text().strip()
        if not text or not self.btn_translate.isEnabled():
            return
        self._result_text = ""
        self.btn_copy.setEnabled(False)
        self.btn_translate.setEnabled(False)
        self.result.setText("正在翻译…")
        self.result_row.show()
        self.pipeline.submit_input(text)

    def _on_input_result(self, english, error):
        self.btn_translate.setEnabled(True)
        self._result_text = "" if error else english
        self.result.setText(f"翻译失败：{error}" if error else english)
        self.btn_copy.setEnabled(bool(self._result_text))
        if self._result_text and get(self.cfg, "ui.auto_copy", True):
            QApplication.clipboard().setText(self._result_text)
        self.result_row.show()

    def _hide_result(self):
        self.result_row.hide()

    def _copy_result(self):
        if self._result_text:
            QApplication.clipboard().setText(self._result_text)
            self.btn_copy.setText("已复制")
            QTimer.singleShot(1200, self, lambda: self.btn_copy.setText("复制"))

    def _copy_latest(self):
        for row in reversed(self._rows):
            if row.get("dst"):
                QApplication.clipboard().setText(row["dst"])
                return

    def set_click_through(self, enabled):
        set_click_through(hwnd_of(self), enabled)

    def showEvent(self, event):
        super().showEvent(event)
        exclude_from_capture(hwnd_of(self))
        self.set_click_through(bool(get(self.cfg, "ui.click_through", False)))

    def _on_close(self):
        self._save_geometry()
        self.quit_requested.emit()

    def closeEvent(self, event):
        self._save_geometry()
        super().closeEvent(event)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton and event.position().y() < 48:
            self._drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent):
        if self._drag_origin is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_origin)
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent):
        if self._drag_origin is not None:
            self._drag_origin = None
            self._save_geometry()
        else:
            super().mouseReleaseEvent(event)
