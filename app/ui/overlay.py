"""Host-side subtitle rail for reading beside a terminal or VM window."""

from __future__ import annotations

import sys

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QMouseEvent, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QPlainTextEdit,
    QPushButton, QScrollArea, QSizeGrip, QToolTip, QVBoxLayout, QWidget,
)

from ..config import get, get_api_key, save_partial, set_
from ..paragraphs import display_rows
from ..pipeline import STATE_ERROR, STATE_IDLE, STATE_MONITORING, STATE_NOKEY, STATE_PAUSED, STATE_WORKING
from ..winutil import exclude_from_capture, hwnd_of, set_click_through
from .capture_outline import CaptureOutline
from .theme import (
    ACCENT, ACCENT_SOFT, BAD, CONTROLS, GOOD, LINE, MUTED, PAPER, SURFACE, TINT,
    TITLE_FONT, WARN, theme_name, themed,
)

MIN_WIDTH, MIN_HEIGHT, BAR_HEIGHT = 332, 350, 54
DEFAULT_SIZE = (376, 550)
READER_SIZE = (780, 730)
READER_MIN_WIDTH, READER_GRIP = 420, 10
STATE = {
    STATE_IDLE: ("待开始", MUTED),
    STATE_MONITORING: ("监听中", GOOD),
    STATE_WORKING: ("处理中", WARN),
    STATE_PAUSED: ("已暂停", MUTED),
    STATE_ERROR: ("需检查", BAD),
    STATE_NOKEY: ("待连接", WARN),
}

STYLE = CONTROLS + f"""
QFrame#shell {{ background:{PAPER}; border:1px solid #cbc2b5; border-radius:15px; }}
QFrame#sourceBar {{ background:{TINT}; border:1px solid {LINE}; border-radius:9px; }}
QFrame#segment {{ background:{SURFACE}; border:1px solid {LINE}; border-radius:10px; }}
QFrame#segment[latest="true"] {{ border-left:3px solid {ACCENT}; }}
QFrame#composer {{ background:{SURFACE}; border:1px solid #d9cfc2; border-radius:13px; }}
QLabel#brand {{ font-family:{TITLE_FONT}; font-size:17px; font-weight:650; }}
QLabel#mark {{ background:{ACCENT_SOFT}; color:{ACCENT}; border-radius:8px; font-size:15px; font-weight:700; }}
QLabel#eyebrow {{ color:{MUTED}; font-size:11px; font-weight:650; }}
QLabel#feedTitle {{ font-family:{TITLE_FONT}; font-size:16px; font-weight:650; }}
QLabel#emptyTitle {{ font-family:{TITLE_FONT}; font-size:23px; font-weight:600; }}
QLabel#source {{ color:{MUTED}; font-size:12px; }}
QLabel#target {{ font-weight:550; }}
QFrame#readerGripMark {{ background:{LINE}; border-radius:1px; }}
QLabel#notice {{ color:#743b24; background:{ACCENT_SOFT}; border-radius:8px; padding:6px 8px; }}
QPushButton#toggle:checked {{ color:#78351d; background:{ACCENT_SOFT}; border-color:#d9a994; }}
QPushButton#banner {{ color:#743b24; text-align:left; background:{ACCENT_SOFT}; border-color:#e2c0ae; }}
QLineEdit#prompt {{ font-size:14px; padding:8px 9px; }}
QPlainTextEdit#result {{ background:{PAPER}; color:#473d33; font-size:13px; }}
QScrollArea, QWidget#feed {{ background:transparent; border:0; }}
"""


def label(text="", name="", *, wrap=False, selectable=False):
    widget = QLabel(text)
    widget.setObjectName(name)
    widget.setTextFormat(Qt.PlainText)
    widget.setWordWrap(wrap)
    if selectable:
        widget.setTextInteractionFlags(Qt.TextSelectableByMouse | Qt.TextSelectableByKeyboard)
    return widget


class ReaderWidthHandle(QWidget):
    """Side grip: changes width while leaving the opposite edge and height fixed."""

    def __init__(self, overlay, side):
        super().__init__(overlay)
        self.overlay, self.side = overlay, side
        self.setCursor(Qt.SizeHorCursor)
        self.setToolTip(("左" if side == "left" else "右") + "侧拖动调整宽版宽度")
        self.mark = QFrame(self, objectName="readerGripMark")
        self.mark.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.mark.setGeometry((self.width() - 2) // 2, max(0, (self.height() - 34) // 2), 2, 34)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.overlay._start_reader_resize(self.side, event.globalPosition().toPoint().x())
            event.accept()
        else:
            super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self.overlay._move_reader_resize(event.globalPosition().toPoint().x())
            event.accept()
        else:
            super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.overlay._move_reader_resize(event.globalPosition().toPoint().x())
            self.overlay._finish_reader_resize()
            event.accept()
        else:
            super().mouseReleaseEvent(event)


class SegmentCard(QFrame):
    def __init__(self):
        super().__init__()
        self.setObjectName("segment")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(11, 9, 10, 10)
        lay.setSpacing(5)
        self.target = label(name="target", wrap=True, selectable=True)
        self.source = label(name="source", wrap=True, selectable=True)
        lay.addWidget(self.target)
        lay.addWidget(self.source)
        self.value = None

    def set_row(self, row, show_original, font_size, latest=False, theme="paper"):
        src, dst = row.get("src", ""), row.get("dst", "")
        value = (src, dst, show_original, font_size, latest, theme)
        if self.value == value:
            return
        self.value = value
        if bool(self.property("latest")) != latest:
            self.setProperty("latest", latest)
            self.style().unpolish(self)
            self.style().polish(self)
        self.source.setText(src)
        self.source.setVisible(bool(src) and show_original)
        self.target.setStyleSheet(themed(f"font-size:{font_size}px;" + ("" if dst else f"color:{MUTED};"), theme))
        self.target.setText(dst or "正在翻译…")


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
        self._expanded_size = list(DEFAULT_SIZE)
        self._rail_geometry = None
        self._reader_width_at_open = None
        self._reader_drag = None
        self._reader_revision = 0
        self._rows = []
        self._visible_rows = []
        self._cards = []
        self._result_text = ""
        self._key_present = False
        self._follow = True
        self._feed_updating = False
        self._align_pending = False
        self._state_name = STATE_IDLE
        self._state_message = ""
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("终端字幕 · 屏译")
        self.theme = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        shell = QFrame(objectName="shell")
        outer.addWidget(shell)
        self._root = root = QVBoxLayout(shell)
        root.setContentsMargins(11, 9, 11, 9)
        root.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(7)
        mark = label("译", "mark")
        mark.setAlignment(Qt.AlignCenter)
        mark.setFixedSize(29, 29)
        header.addWidget(mark)
        header.addWidget(label("实时翻译", "brand"))
        self.status = label("● 待开始", "muted")
        header.addWidget(self.status, 0, Qt.AlignVCenter)
        header.addStretch()
        self.btn_collapse = self._button("收起", self._toggle_collapse, "quiet")
        self.btn_close = self._button("×", self._on_close, "quiet")
        self.btn_close.setAccessibleName("隐藏字幕栏")
        self.btn_close.setToolTip("隐藏不暂停，使用托盘或显示热键恢复")
        menu_button = QPushButton("更多", objectName="quiet")
        menu = QMenu(menu_button)
        menu.addAction("翻译设置", self.settings_requested.emit)
        self.capture_outline = CaptureOutline(self)
        self.action_capture_outline = menu.addAction("显示监听范围")
        self.action_capture_outline.setCheckable(True)
        self.action_capture_outline.setToolTip("标出宿主机屏幕上用于识别的区域，不影响鼠标操作")
        self.action_capture_outline.triggered.connect(self._toggle_capture_outline)
        menu.addAction("捕获自检", self.preview_requested.emit)
        self.action_copy_screenshot = menu.addAction("复制字幕截图", self._queue_copy_screenshot)
        self.action_copy_screenshot.setToolTip("只复制当前可见的字幕窗，不截桌面或虚拟机")
        self.action_paragraph_cards = menu.addAction("段落卡片")
        self.action_paragraph_cards.setCheckable(True)
        self.action_paragraph_cards.triggered.connect(self._toggle_paragraph_cards)
        menu.addSeparator()
        menu.addAction("贴左边", lambda: self.dock("left"))
        menu.addAction("贴右边", lambda: self.dock("right"))
        menu.addAction("清空字幕", self.pipeline.reset_view)
        menu.addSeparator()
        menu.addAction("退出屏译", self._quit)
        menu_button.setMenu(menu)
        for b in (self.btn_collapse, menu_button, self.btn_close):
            header.addWidget(b)
        root.addLayout(header)

        self.content = QWidget()
        body = QVBoxLayout(self.content)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(8)
        root.addWidget(self.content, 1)

        toolbar = QFrame(objectName="sourceBar")
        source_layout = QHBoxLayout(toolbar)
        source_layout.setContentsMargins(8, 6, 7, 6)
        source_layout.setSpacing(6)
        self.source_title = label("", "eyebrow")
        source_layout.addWidget(self.source_title, 1)
        self.btn_region = self._button("框选", self.region_requested.emit, "primary")
        self.btn_region.setAccessibleName("框选虚拟机里的终端回复区")
        self.btn_pause = self._button("开始", self._toggle_pause)
        source_layout.addWidget(self.btn_region)
        source_layout.addWidget(self.btn_pause)
        body.addWidget(toolbar)

        self.banner = self._button("配置翻译服务 ›", self.settings_requested.emit, "banner")
        body.addWidget(self.banner)

        streambar = QHBoxLayout()
        streambar.setSpacing(5)
        self.feed_title = label("终端字幕", "feedTitle")
        streambar.addWidget(self.feed_title)
        self.feed_direction = label("EN → 中", "eyebrow")
        streambar.addWidget(self.feed_direction)
        streambar.addStretch()
        self.btn_language = self._button("双语", self._toggle_original, "toggle")
        self.btn_language.setCheckable(True)
        self.btn_language.setToolTip("切换中文 / 双语，不会触发重新翻译")
        self.btn_latest = self._button("回到最新 ↓", self._jump_to_latest, "quiet")
        self.btn_latest.hide()
        streambar.addWidget(self.btn_latest)
        streambar.addWidget(self.btn_language)
        body.addLayout(streambar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        feed = QWidget(objectName="feed")
        self.stream = QVBoxLayout(feed)
        self.stream.setContentsMargins(0, 0, 3, 0)
        self.stream.setSpacing(7)
        self.empty_panel = QWidget()
        empty_layout = QVBoxLayout(self.empty_panel)
        empty_layout.setContentsMargins(14, 25, 14, 16)
        empty_layout.setSpacing(9)
        self.empty_title = label(name="emptyTitle", wrap=True)
        self.empty_title.setAlignment(Qt.AlignCenter)
        self.empty = label(name="source", wrap=True)
        self.empty.setAlignment(Qt.AlignCenter)
        empty_layout.addWidget(self.empty_title)
        empty_layout.addWidget(self.empty)
        self.stream.addWidget(self.empty_panel)
        self.stream.addStretch()
        self.scroll.setWidget(feed)
        body.addWidget(self.scroll, 1)
        self.scroll.verticalScrollBar().actionTriggered.connect(self._scroll_action)
        self.scroll.verticalScrollBar().sliderMoved.connect(self._user_scrolled)
        self.scroll.verticalScrollBar().rangeChanged.connect(self._scroll_range_changed)

        panelrow = QHBoxLayout()
        self.copy_subtitle = self._button("复制译文", self._copy_latest, "quiet")
        self.copy_subtitle.setToolTip("复制最新一段已完成的中文译文")
        self.copy_subtitle.setEnabled(False)
        self.btn_compose = self._button("写英文回复", self._toggle_composer, "toggle")
        self.btn_compose.setCheckable(True)
        self.btn_reader = self._button("宽版阅读", self._toggle_reader, "toggle")
        self.btn_reader.setCheckable(True)
        self.btn_reader.setToolTip("展开现有字幕，阅读长回复")
        self._reader_escape = QShortcut(QKeySequence("Escape"), self)
        self._reader_escape.setEnabled(False)
        self._reader_escape.activated.connect(self._toggle_reader)
        panelrow.addWidget(self.btn_compose)
        panelrow.addStretch()
        panelrow.addWidget(self.copy_subtitle)
        panelrow.addWidget(self.btn_reader)
        body.addLayout(panelrow)

        self.composer = QFrame(objectName="composer")
        lay = QVBoxLayout(self.composer)
        lay.setContentsMargins(8, 7, 8, 7)
        lay.setSpacing(5)
        entry = QHBoxLayout()
        self.input = QLineEdit(objectName="prompt")
        self.input.setAccessibleName("输入要翻译成英文的中文")
        self.input.setPlaceholderText("用中文写回复，回车翻成英文")
        self.btn_translate = self._button("翻译", self._do_translate, "primary")
        self.input.returnPressed.connect(self._do_translate)
        entry.addWidget(self.input, 1)
        entry.addWidget(self.btn_translate)
        lay.addLayout(entry)
        self.result_row = QWidget()
        result_layout = QVBoxLayout(self.result_row)
        result_layout.setContentsMargins(0, 0, 0, 0)
        self.result = QPlainTextEdit(objectName="result", readOnly=True)
        self.result.setAccessibleName("英文译文")
        self.result.setFixedHeight(60)
        self.btn_copy = self._button("复制英文", self._copy_result, "quiet")
        result_layout.addWidget(self.result)
        result_layout.addWidget(self.btn_copy, 0, Qt.AlignRight)
        lay.addWidget(self.result_row)
        self.result_row.hide()
        body.addWidget(self.composer)

        self.notice_label = label("", "notice", wrap=True)
        self.notice_label.hide()
        body.addWidget(self.notice_label)
        footer = QHBoxLayout()
        self.telemetry = label("宿主机识别  ·  虚拟机无需安装", "muted")
        footer.addWidget(self.telemetry, 1)
        grip = QSizeGrip(shell)
        grip.setFixedSize(13, 13)
        footer.addWidget(grip)
        body.addLayout(footer)
        self._reader_handles = [ReaderWidthHandle(self, side) for side in ("left", "right")]

        pipeline.state_changed.connect(self._on_state)
        pipeline.rows_updated.connect(self._render)
        pipeline.notice.connect(self._on_notice)
        pipeline.input_result.connect(self._on_input_result)
        pipeline.stats_changed.connect(self._on_stats)
        self.apply_config(cfg)
        self._restore_geometry()

    def _button(self, text, handler, name=""):
        button = QPushButton(text, objectName=name)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(handler)
        return button

    def apply_config(self, cfg):
        self.cfg = cfg
        self.action_capture_outline.setChecked(bool(get(cfg, "ui.show_capture_outline", False)))
        self.capture_outline.configure(cfg)
        self.action_paragraph_cards.setChecked(bool(get(cfg, "ui.paragraph_cards", True)))
        theme = theme_name(get(cfg, "ui.theme"))
        if theme != self.theme:
            self.theme = theme
            self.setStyleSheet(themed(STYLE, theme))
        self._key_present = bool(get_api_key(cfg))
        self.banner.setVisible(not self._key_present)
        self.setWindowOpacity(max(.45, min(1.0, float(get(cfg, "ui.opacity", .94)))))
        region = get(cfg, "capture.region")
        window = str(get(cfg, "capture.window_title", "") or "")
        if get(cfg, "capture.mode") == "window" and window:
            title, button = "跟随窗口", "框选"
            self.source_title.setToolTip(window)
        elif self.pipeline.has_source and region and len(region) == 4:
            title, button = f"已选区  {region[2]}×{region[3]}", "重选"
            self.source_title.setToolTip("固定画面区域，不读取虚拟机文件")
        else:
            title, button = "还未选择终端区域", "框选"
            self.source_title.setToolTip("")
        self.source_title.setText(title)
        self.btn_region.setText(button)
        self.btn_region.setToolTip("把 VM 窗口放在桌面上，只框回复正文；Esc 可取消")
        self.empty_title.setText("等待终端回复" if self.pipeline.has_source else "从框选回复开始")
        self.empty.setText(
            "识别到的英文和译文会出现在这里。" if self.pipeline.has_source else
            "点「框选」，选中虚拟机里 Claude 的回复正文，避开输入区和工具日志。"
        )
        self._set_composer(bool(get(cfg, "ui.composer_open", False)), persist=False)
        self._update_language()
        self._on_state(self._state_name, self._state_message)
        self._render(self._rows)

    def _restore_geometry(self):
        size = get(self.cfg, "ui.size")
        if get(self.cfg, "ui.rail_version", 0) != 1 or not size or len(size) != 2:
            size = list(DEFAULT_SIZE)
        self._expanded_size = [max(MIN_WIDTH, int(size[0])), max(MIN_HEIGHT, int(size[1]))]
        self.resize(*self._expanded_size)
        self._set_collapsed(bool(get(self.cfg, "ui.collapsed", False)))
        pos = get(self.cfg, "ui.pos")
        if pos and len(pos) == 2:
            p = QPoint(int(pos[0]), int(pos[1]))
            screen = QGuiApplication.screenAt(p)
            if screen is not None:
                self._move_inside(screen.availableGeometry(), p)
                return
        self.dock("right", persist=False)

    def _move_inside(self, geo, point):
        self.move(
            max(geo.x(), min(point.x(), geo.x() + geo.width() - self.width())),
            max(geo.y(), min(point.y(), geo.y() + geo.height() - self.height())),
        )

    def dock(self, side, *, persist=True):
        if self._rail_geometry is not None:
            self._toggle_reader()
        screen = QGuiApplication.screenAt(self.frameGeometry().center()) or QGuiApplication.primaryScreen()
        if screen is None:
            return
        geo = screen.availableGeometry()
        self.resize(min(self.width(), max(MIN_WIDTH, geo.width() - 20)),
                    min(self.height(), max(BAR_HEIGHT if self._collapsed else MIN_HEIGHT, geo.height() - 30)))
        x = geo.x() + 10 if side == "left" else geo.x() + geo.width() - self.width() - 10
        self._move_inside(geo, QPoint(x, geo.y() + 16))
        if persist:
            self._save_geometry()

    def _save_geometry(self):
        self._remember_reader_width()
        geometry = self._rail_geometry if self._rail_geometry is not None else self.geometry()
        if not self._collapsed:
            self._expanded_size = [geometry.width(), geometry.height()]
        set_(self.cfg, "ui.pos", [geometry.x(), geometry.y()])
        set_(self.cfg, "ui.size", self._expanded_size)
        set_(self.cfg, "ui.collapsed", self._collapsed)
        set_(self.cfg, "ui.rail_version", 1)
        self._save_preferences("ui.pos", "ui.size", "ui.collapsed", "ui.rail_version")

    def _save_preferences(self, *keys):
        try:
            save_partial(self.cfg, *keys)
        except OSError:
            self._on_notice("没能保存界面偏好。这次可以继续使用。")

    def _on_state(self, state, message):
        self._state_name, self._state_message = state, message
        text, color = STATE.get(state, (state, MUTED))
        if state == STATE_WORKING and message:
            text = "翻译中" if message == "正在翻译" else message.replace("正在", "")
        self.status.setText("● " + text)
        self.status.setStyleSheet(themed(f"color:{color};font-weight:600;", self.theme))
        if not self.pipeline.has_source:
            control = "开始"
        else:
            control = "继续" if self.pipeline.paused else "暂停"
        self.btn_pause.setText(control)
        self.btn_pause.setToolTip(message or text)

    def _on_notice(self, message):
        self.notice_label.setText(message[:400])
        self.notice_label.setVisible(bool(message))

    def _on_stats(self, stats):
        self.telemetry.setText(f"本地识别 {stats['ocr_ms']}ms  ·  翻译 {stats['translate_ms']}ms")
        self.telemetry.setToolTip(f"抓屏 {stats.get('capture_ms', 0)}ms；"
                                  f"跳过 {stats['skipped']} 帧；缓存命中 {stats['cache_hits']}")

    def _update_language(self):
        dual = bool(get(self.cfg, "ui.show_original", True))
        self.btn_language.setChecked(dual)
        self.btn_language.setText("双语" if dual else "仅中文")

    def _toggle_original(self):
        set_(self.cfg, "ui.show_original", self.btn_language.isChecked())
        self._update_language()
        self._save_preferences("ui.show_original")
        self._render(self._rows)

    def _scroll_action(self, _action):
        # Qt updates sliderPosition before the user action is propagated to value.
        self._user_scrolled(self.scroll.verticalScrollBar().sliderPosition())

    def _user_scrolled(self, position):
        # Range/layout changes are not user scroll gestures. They must not disable
        # follow mode when a new card grows or the reply composer is opened.
        maximum = self.scroll.verticalScrollBar().maximum()
        self._follow = position >= maximum - 5
        self.btn_latest.setVisible(not self._follow and bool(self._cards))

    def _scroll_range_changed(self, _minimum, _maximum):
        if self._follow and not self._feed_updating:
            self._queue_tail()

    def _queue_tail(self):
        if self._align_pending:
            return
        self._align_pending = True
        QTimer.singleShot(0, self, self._align_tail)

    def _align_tail(self):
        self._align_pending = False
        if self._follow:
            sb = self.scroll.verticalScrollBar()
            sb.setValue(sb.maximum())

    def _jump_to_latest(self):
        self._follow = True
        self.btn_latest.hide()
        self._queue_tail()

    def _reading_anchor(self):
        """Identify the top visible card even when its text wraps at a new width."""
        top = self.scroll.verticalScrollBar().value()
        for card in self._cards:
            if card.y() + card.height() > top:
                return card, max(0, top - card.y()) / max(1, card.height())
        return None

    def _restore_reading_anchor(self, revision, anchor):
        if revision != self._reader_revision:
            return
        if self._follow:
            self._queue_tail()
        elif anchor is not None and anchor[0] in self._cards:
            card, fraction = anchor
            self.scroll.verticalScrollBar().setValue(card.y() + round(fraction * card.height()))

    def _toggle_reader(self):
        opening = self._rail_geometry is None
        if opening and self._collapsed:
            return
        anchor = None if self._follow else self._reading_anchor()
        if opening:
            rail = self.geometry()
            self._rail_geometry = rail
            screen = self.screen() or QGuiApplication.primaryScreen()
            if screen is not None:
                area = screen.availableGeometry()
                try:
                    saved_width = int(get(self.cfg, "ui.reader_width") or max(rail.width(), READER_SIZE[0]))
                except (TypeError, ValueError, OverflowError):
                    saved_width = max(rail.width(), READER_SIZE[0])
                width = min(max(READER_MIN_WIDTH, saved_width), area.width())
                height = min(max(rail.height(), READER_SIZE[1]), area.height())
                self.resize(width, height)
                self._move_inside(area, QPoint(rail.center().x() - width // 2, rail.y()))
            self._reader_width_at_open = self.width()
        else:
            self._remember_reader_width()
            self._reader_drag = None
            self._reader_width_at_open = None
            rail, self._rail_geometry = self._rail_geometry, None
            self.setGeometry(rail)
        for handle in self._reader_handles:
            handle.setVisible(opening)
            handle.raise_()
        self._place_reader_handles()
        self.btn_reader.setChecked(opening)
        self.btn_reader.setText("返回窄栏" if opening else "宽版阅读")
        self.btn_reader.setToolTip("返回原来的字幕栏（Esc）" if opening else "展开现有字幕，阅读长回复")
        self.feed_title.setText("长回复" if opening else "终端字幕")
        self._reader_escape.setEnabled(opening)
        self._queue_reading_anchor(anchor)

    def _queue_reading_anchor(self, anchor):
        self._reader_revision += 1
        revision = self._reader_revision
        QTimer.singleShot(0, self, lambda: self._restore_reading_anchor(revision, anchor))

    def _place_reader_handles(self):
        for handle in getattr(self, "_reader_handles", []):
            x = 1 if handle.side == "left" else self.width() - READER_GRIP - 1
            handle.setGeometry(x, 44, READER_GRIP, max(0, self.height() - 70))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._place_reader_handles()

    def _start_reader_resize(self, side, global_x):
        screen = self.screen()
        if self._rail_geometry is None or screen is None:
            return
        self._reader_drag = (side, global_x, self.geometry(), screen.availableGeometry(),
                             None if self._follow else self._reading_anchor())

    def _move_reader_resize(self, global_x):
        if self._reader_drag is None:
            return
        side, origin, original, area, _ = self._reader_drag
        left, right = original.x(), original.x() + original.width()
        dx = global_x - origin
        minimum = min(READER_MIN_WIDTH, original.width(), area.width())
        # An overlay moved partly off-screen can still be resized without
        # forcing its fixed edge farther outside the screen.
        if side == "left":
            left = min(right - minimum, max(min(left, area.x()), left + dx))
        else:
            right = max(left + minimum, min(max(right, area.x() + area.width()), right + dx))
        self.setGeometry(QRect(left, original.y(), right - left, original.height()))

    def _finish_reader_resize(self):
        if self._reader_drag is None:
            return
        *_, anchor = self._reader_drag
        self._reader_drag = None
        self._remember_reader_width()
        self._queue_reading_anchor(anchor)

    def _remember_reader_width(self):
        # Width clamped by a smaller monitor at open is not a preference change.
        if self._reader_width_at_open is not None and self.width() != self._reader_width_at_open:
            self._reader_width_at_open = self.width()
            set_(self.cfg, "ui.reader_width", self.width())
            self._save_preferences("ui.reader_width")

    def _render(self, rows):
        old_rows = self._visible_rows
        self._rows = rows
        self._visible_rows = visible = display_rows(rows, split=self.action_paragraph_cards.isChecked())
        reading = None if self._follow else self._reading_anchor()
        restore = None
        if reading is not None:
            card, fraction = reading
            index = self._cards.index(card)
            previous_row = old_rows[index]
            pos = previous_row.get("reading_order")
            if pos is not None:
                # The widgets are reused by index. Keep the same paragraph
                # in view when newly scanned content is inserted above it.
                restore = next(((i, fraction) for i, row in enumerate(visible)
                                if row.get("reading_order") == pos
                                and row["src"] == previous_row["src"] and i != index), None)
        sb = self.scroll.verticalScrollBar()
        previous = sb.value()
        self._feed_updating = True
        try:
            self.empty_panel.setVisible(not visible)
            self.copy_subtitle.setEnabled(any(row.get("dst") and not row.get("pending") for row in visible))
            if not visible:
                self._follow = True
                self.btn_latest.hide()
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
            dual = bool(get(self.cfg, "ui.show_original", True))
            for i, (card, row) in enumerate(zip(self._cards, visible)):
                card.set_row(row, dual, size, i == len(visible) - 1, self.theme)
            if not self._follow:
                sb.setValue(previous)
        finally:
            self._feed_updating = False
        if self._follow:
            self._queue_tail()
        elif restore is not None:
            index, fraction = restore
            self._queue_reading_anchor((self._cards[index], fraction))

    def _toggle_capture_outline(self, enabled):
        set_(self.cfg, "ui.show_capture_outline", enabled)
        self.capture_outline.configure(self.cfg)
        self._save_preferences("ui.show_capture_outline")
        if enabled and not self.pipeline.has_source:
            self._on_notice("还未设置监听范围，请先点「框选」。")

    def _toggle_paragraph_cards(self, enabled):
        set_(self.cfg, "ui.paragraph_cards", enabled)
        self._save_preferences("ui.paragraph_cards")
        self._render(self._rows)

    def _toggle_pause(self):
        if self.pipeline.paused and not self.pipeline.has_source:
            self.region_requested.emit()
        elif self.pipeline.paused and not self._key_present:
            self.settings_requested.emit()
        else:
            self.pipeline.toggle_pause()

    def _set_collapsed(self, collapsed):
        if collapsed and self._rail_geometry is not None:
            self._toggle_reader()
        if collapsed and not self._collapsed:
            self._expanded_size = [max(MIN_WIDTH, self.width()), max(MIN_HEIGHT, self.height())]
        self._collapsed = collapsed
        self.content.setVisible(not collapsed)
        self.btn_collapse.setText("展开" if collapsed else "收起")
        self.setMinimumSize(MIN_WIDTH, BAR_HEIGHT if collapsed else MIN_HEIGHT)
        self.resize(self._expanded_size[0], BAR_HEIGHT if collapsed else self._expanded_size[1])
        if not collapsed and self._follow:
            self._queue_tail()

    def _toggle_collapse(self):
        self._set_collapsed(not self._collapsed)
        self._save_geometry()

    def _set_composer(self, opened, *, persist=True):
        self.btn_compose.setChecked(opened)
        self.composer.setVisible(opened)
        self.btn_compose.setText("收起回译" if opened else "写英文回复")
        if persist:
            set_(self.cfg, "ui.composer_open", opened)
            self._save_preferences("ui.composer_open")

    def _toggle_composer(self):
        opened = self.btn_compose.isChecked()
        self._set_composer(opened)
        if opened:
            self.input.setFocus()

    def focus_input(self):
        self.show()
        if self._collapsed:
            self._set_collapsed(False)
        self._set_composer(True, persist=False)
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
        self.result.setPlainText("正在翻译…")
        self.result_row.show()
        self.pipeline.submit_input(text)

    def _on_input_result(self, english, error):
        self.btn_translate.setEnabled(True)
        self._result_text = "" if error else english
        self.result.setPlainText(f"翻译失败：{error}" if error else english)
        self.btn_copy.setEnabled(bool(self._result_text))
        if self._result_text and get(self.cfg, "ui.auto_copy", True):
            QApplication.clipboard().setText(self._result_text)
        self.result_row.show()

    def _copy_result(self):
        if self._result_text:
            QApplication.clipboard().setText(self._result_text)
            self.btn_copy.setText("已复制")
            QTimer.singleShot(1000, self, lambda: self.btn_copy.setText("复制英文"))

    def _copy_latest(self):
        for row in reversed(self._visible_rows):
            if row.get("dst") and not row.get("pending"):
                QApplication.clipboard().setText(row["dst"])
                self.copy_subtitle.setText("已复制")
                QTimer.singleShot(1000, self, lambda: self.copy_subtitle.setText("复制译文"))
                return

    def _queue_copy_screenshot(self):
        # Let the menu close before rendering the subtitle widget.
        QTimer.singleShot(0, self, self._copy_screenshot)

    def _copy_screenshot(self):
        if not self.isVisible():
            return
        # Render just this widget, not a desktop frame. Leave Windows capture
        # exclusion in place so our OCR never reads its own output.
        image = self.grab().toImage()
        if image.isNull():
            self._on_notice("没有截到字幕窗，请重新打开后再试。")
            return
        QApplication.clipboard().setImage(image)
        QToolTip.showText(self.mapToGlobal(QPoint(self.width() // 2, 40)),
                          "字幕截图已复制，切到聊天按 Ctrl+V", self)

    def set_click_through(self, enabled):
        set_click_through(hwnd_of(self), enabled)

    def showEvent(self, event):
        super().showEvent(event)
        exclude_from_capture(hwnd_of(self))
        self.set_click_through(bool(get(self.cfg, "ui.click_through", False)))

    def _on_close(self):
        if self._rail_geometry is not None:
            self._toggle_reader()
        self._save_geometry()
        if sys.platform == "win32":
            self.hide()
        elif not self._collapsed:
            self._set_collapsed(True)

    def _quit(self):
        self._save_geometry()
        self.quit_requested.emit()

    def closeEvent(self, event):
        self.capture_outline.close()
        self._save_geometry()
        super().closeEvent(event)

    def mousePressEvent(self, event: QMouseEvent):
        if event.button() == Qt.LeftButton and event.position().y() < 42:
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
