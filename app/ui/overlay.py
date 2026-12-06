"""置顶悬浮条主窗口。"""

from __future__ import annotations

import html

from PySide6.QtCore import QPoint, QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QMouseEvent, QTextCursor
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizeGrip,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from ..config import get, get_api_key
from ..pipeline import (
    STATE_ERROR,
    STATE_IDLE,
    STATE_MONITORING,
    STATE_NOKEY,
    STATE_PAUSED,
    STATE_WORKING,
    Pipeline,
)
from ..winutil import hwnd_of, keep_topmost, set_click_through

_STATE_TEXT = {
    STATE_IDLE: ("已停止", "#8b919b"),
    STATE_MONITORING: ("监听中", "#4ade80"),
    STATE_WORKING: ("处理中", "#facc15"),
    STATE_PAUSED: ("已暂停", "#8b919b"),
    STATE_ERROR: ("出错", "#f87171"),
    STATE_NOKEY: ("缺 Key", "#f87171"),
}

_STYLE = """
QFrame#card {
    background: rgba(17, 19, 24, 240);
    border: 1px solid rgba(255, 255, 255, 30);
    border-radius: 12px;
}
QLabel#title { color: #e8eaed; font-weight: 600; }
QLabel#status { color: #9aa0a6; font-size: 12px; }
QLabel#notice { color: #fbbf24; font-size: 12px; }
QPushButton#mini {
    color: #c6cbd4; background: rgba(255,255,255,16);
    border: none; border-radius: 6px; padding: 3px 8px; font-size: 12px;
}
QPushButton#mini:hover { background: rgba(255,255,255,42); }
QPushButton#mini:pressed { background: rgba(255,255,255,64); }
QPushButton#primary {
    color: #0b1220; background: #6ea8fe; border: none;
    border-radius: 7px; padding: 5px 12px; font-weight: 600;
}
QPushButton#primary:hover { background: #8ab8ff; }
QPushButton#banner {
    color: #ffd7a1; background: rgba(251,191,36,26);
    border: 1px solid rgba(251,191,36,90); border-radius: 7px; padding: 4px 8px;
}
QTextBrowser#body { background: transparent; border: none; color: #e8eaed; }
QTextBrowser#result { background: rgba(110,168,254,18); border: 1px solid rgba(110,168,254,70);
    border-radius: 7px; color: #dbe7ff; padding: 2px; }
QLineEdit#input {
    background: rgba(255,255,255,18); border: 1px solid rgba(255,255,255,40);
    border-radius: 8px; padding: 6px 9px; color: #ffffff;
    selection-background-color: #3b5bdb;
}
QLineEdit#input:focus { border-color: rgba(110,168,254,200); }
QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }
QScrollBar::handle:vertical { background: rgba(255,255,255,45); border-radius: 4px; min-height: 24px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
"""


class Overlay(QWidget):
    settings_requested = Signal()
    region_requested = Signal()
    preview_requested = Signal()
    quit_requested = Signal()

    def __init__(self, pipeline: Pipeline, cfg: dict) -> None:
        super().__init__()
        self.cfg = cfg
        self.pipeline = pipeline
        self._drag_origin: QPoint | None = None
        self._collapsed = False
        self._last_state = STATE_IDLE
        self._notice = ""

        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
        )
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setWindowTitle("屏幕实时翻译")
        self.setMinimumSize(420, 220)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        card = QFrame(self)
        card.setObjectName("card")
        root.addWidget(card)

        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 9, 10, 9)
        lay.setSpacing(7)

        # ---------------- header ----------------
        header = QHBoxLayout()
        header.setSpacing(6)
        self.dot = QLabel("●")
        self.dot.setStyleSheet("color:#8b919b; font-size:11px;")
        title = QLabel("实时翻译")
        title.setObjectName("title")
        self.status = QLabel("已停止")
        self.status.setObjectName("status")
        header.addWidget(self.dot)
        header.addWidget(title)
        header.addWidget(self.status)
        header.addStretch(1)

        self.btn_region = QPushButton("区域")
        self.btn_settings = QPushButton("设置")
        self.btn_pause = QPushButton("暂停")
        self.btn_collapse = QPushButton("收起")
        self.btn_close = QPushButton("×")
        for btn in (self.btn_region, self.btn_settings, self.btn_pause,
                    self.btn_collapse, self.btn_close):
            btn.setObjectName("mini")
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.NoFocus)
            header.addWidget(btn)
        lay.addLayout(header)

        # ---------------- banner ----------------
        self.banner = QPushButton("未配置 API Key — 点此填写")
        self.banner.setObjectName("banner")
        self.banner.setCursor(Qt.PointingHandCursor)
        self.banner.setVisible(False)
        lay.addWidget(self.banner)

        # ---------------- body ----------------
        self.body = QTextBrowser()
        self.body.setObjectName("body")
        self.body.setOpenExternalLinks(False)
        self.body.setFrameShape(QFrame.NoFrame)
        lay.addWidget(self.body, 1)

        # ---------------- zh -> en ----------------
        self.input_row = QHBoxLayout()
        self.input_row.setSpacing(6)
        self.input = QLineEdit()
        self.input.setObjectName("input")
        self.input.setPlaceholderText("输入中文，回车译成英文…")
        self.btn_translate = QPushButton("译")
        self.btn_translate.setObjectName("primary")
        self.btn_translate.setCursor(Qt.PointingHandCursor)
        self.btn_translate.setFocusPolicy(Qt.NoFocus)
        self.btn_translate.setFixedWidth(46)
        self.input_row.addWidget(self.input, 1)
        self.input_row.addWidget(self.btn_translate)
        lay.addLayout(self.input_row)

        self.result_row = QWidget()
        rlay = QVBoxLayout(self.result_row)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(4)
        self.result = QTextBrowser()
        self.result.setObjectName("result")
        self.result.setMaximumHeight(96)
        self.result.setFrameShape(QFrame.NoFrame)
        rbar = QHBoxLayout()
        rbar.setSpacing(6)
        rbar.addStretch(1)
        self.btn_copy = QPushButton("复制")
        self.btn_copy.setObjectName("mini")
        self.btn_copy.setCursor(Qt.PointingHandCursor)
        self.btn_copy.setFocusPolicy(Qt.NoFocus)
        self.btn_hide_result = QPushButton("关闭")
        self.btn_hide_result.setObjectName("mini")
        self.btn_hide_result.setCursor(Qt.PointingHandCursor)
        self.btn_hide_result.setFocusPolicy(Qt.NoFocus)
        rbar.addWidget(self.btn_copy)
        rbar.addWidget(self.btn_hide_result)
        rlay.addWidget(self.result)
        rlay.addLayout(rbar)
        self.result_row.setVisible(False)
        lay.addWidget(self.result_row)

        # ---------------- footer ----------------
        footer = QHBoxLayout()
        footer.setContentsMargins(0, 0, 0, 0)
        self.notice_label = QLabel("")
        self.notice_label.setObjectName("notice")
        self.notice_label.setWordWrap(False)
        footer.addWidget(self.notice_label, 1)
        grip = QSizeGrip(card)
        grip.setFixedSize(14, 14)
        footer.addWidget(grip, 0, Qt.AlignRight | Qt.AlignBottom)
        lay.addLayout(footer)

        # ---------------- wiring ----------------
        self.btn_settings.clicked.connect(self.settings_requested.emit)
        self.banner.clicked.connect(self.settings_requested.emit)
        self.btn_region.clicked.connect(self.region_requested.emit)
        self.btn_pause.clicked.connect(self._toggle_pause)
        self.btn_collapse.clicked.connect(self._toggle_collapse)
        self.btn_close.clicked.connect(self._on_close)
        self.btn_translate.clicked.connect(self._do_translate)
        self.input.returnPressed.connect(self._do_translate)
        self.btn_copy.clicked.connect(self._copy_result)
        self.btn_hide_result.clicked.connect(lambda: self.result_row.setVisible(False))

        self.pipeline.state_changed.connect(self._on_state)
        self.pipeline.rows_updated.connect(self._render)
        self.pipeline.notice.connect(self._on_notice)
        self.pipeline.input_result.connect(self._on_input_result)
        self.pipeline.stats_changed.connect(self._on_stats)

        self._top_timer = QTimer(self)
        self._top_timer.timeout.connect(self._reassert_topmost)
        self._top_timer.start(3000)

        self.apply_config(cfg)
        self._restore_geometry()

    # ------------------------------------------------------------------ #
    def apply_config(self, cfg: dict) -> None:
        self.cfg = cfg
        self.setStyleSheet(_STYLE + f"QTextBrowser#body {{ font-size: {int(get(cfg, 'ui.font_size', 16) or 16)}px; }}")
        try:
            self.setWindowOpacity(float(get(cfg, "ui.opacity", 0.92) or 0.92))
        except Exception:  # noqa: BLE001
            self.setWindowOpacity(0.92)
        if get(cfg, "ui.collapsed"):
            self._set_collapsed(True)
        has_region = bool(get(cfg, "capture.region"))
        self.btn_region.setText("区域" if has_region else "选区域")
        self._refresh_banner()
        self._render([] if not hasattr(self, "_rows") else self._rows)

    def _refresh_banner(self) -> None:
        need_key = not bool(get_api_key(self.cfg))
        self.banner.setVisible(need_key)
        self.banner.setText("未配置 API Key — 点此填写（也可用环境变量 DEEPSEEK_API_KEY）")

    # ------------------------------------------------------------------ #
    def _restore_geometry(self) -> None:
        pos = get(self.cfg, "ui.pos")
        size = get(self.cfg, "ui.size") or [560, 340]
        try:
            w, h = int(size[0]), int(size[1])
        except Exception:  # noqa: BLE001
            w, h = 560, 340
        self.resize(max(420, w), max(220, h))
        if pos and len(pos) == 2:
            p = QPoint(int(pos[0]), int(pos[1]))
            for screen in QGuiApplication.screens():
                if screen.availableGeometry().contains(p):
                    self.move(p)
                    return
        screen = QGuiApplication.primaryScreen()
        if screen:
            geo = screen.availableGeometry()
            self.move(geo.right() - self.width() - 24, geo.top() + 24)

    def _save_geometry(self) -> None:
        from ..config import save_partial, set_

        set_(self.cfg, "ui.pos", [self.x(), self.y()])
        set_(self.cfg, "ui.size", [self.width(), self.height()])
        set_(self.cfg, "ui.collapsed", self._collapsed)
        try:
            # 只写回 ui.*：磁盘上可能已经有更新的 api/capture 配置，不能被内存旧副本覆盖
            save_partial(self.cfg, "ui.pos", "ui.size", "ui.collapsed")
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ #
    def _on_state(self, state: str, message: str) -> None:
        self._last_state = state
        text, color = _STATE_TEXT.get(state, (state, "#9aa0a6"))
        if message and state in (STATE_WORKING, STATE_ERROR):
            text = f"{text} · {message}"
        self.dot.setStyleSheet(f"color:{color}; font-size:11px;")
        self.status.setText(text)
        self._refresh_banner()
        self.btn_pause.setText("继续" if state == STATE_PAUSED else "暂停")

    def _on_notice(self, text: str) -> None:
        self._notice = text or ""
        self.notice_label.setText(self._notice[:90])

    def _on_stats(self, stats: dict) -> None:
        pass

    def _on_input_result(self, english: str, error: str) -> None:
        self.btn_translate.setEnabled(True)
        if error:
            self.result.setPlainText(f"翻译失败：{error}")
        else:
            self.result.setPlainText(english)
            if get(self.cfg, "ui.auto_copy", True):
                QApplication.clipboard().setText(english)
        self.result_row.setVisible(True)

    # ------------------------------------------------------------------ #
    def _render(self, rows: list) -> None:
        self._rows = rows
        show_src = bool(get(self.cfg, "ui.show_original", True))
        parts: list[str] = []
        for row in rows:
            dst = (row.get("dst") or "").strip()
            if show_src and row.get("src"):
                src = html.escape(str(row["src"])).replace("\n", "<br>")
                parts.append(f'<div style="color:#8f96a3;font-size:11px;margin-top:2px">{src}</div>')
            if dst:
                body = html.escape(dst).replace("\n", "<br>")
                parts.append(f'<div style="margin-bottom:8px">{body}</div>')
            else:
                parts.append('<div style="color:#6b7280;margin-bottom:8px">…</div>')
        if not parts:
            hint = (
                "点「选区域」框住聊天窗口的文字区域，之后会自动翻译新增内容。<br>"
                "下方输入框可以把中文翻成英文。"
            )
            parts.append(f'<div style="color:#8f96a3">{hint}</div>')
        sb = self.body.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 4
        self.body.setHtml("".join(parts))
        if at_bottom:
            sb.setValue(sb.maximum())

    def _toggle_pause(self) -> None:
        paused = self.pipeline.toggle_pause()
        self.btn_pause.setText("继续" if paused else "暂停")

    def _toggle_collapse(self) -> None:
        self._set_collapsed(not self._collapsed)

    def _set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self.body.setVisible(not collapsed)
        self.input.setVisible(not collapsed)
        self.btn_translate.setVisible(not collapsed)
        self.result_row.setVisible(False if collapsed else self.result_row.isVisible())
        self.notice_label.setVisible(not collapsed)
        self.btn_collapse.setText("展开" if collapsed else "收起")
        if collapsed:
            self.resize(max(self.width(), 380), 52)
        else:
            size = get(self.cfg, "ui.size") or [560, 340]
            self.resize(max(420, int(size[0])), max(220, int(size[1])))

    def _do_translate(self) -> None:
        text = self.input.text().strip()
        if not text:
            return
        self.btn_translate.setEnabled(False)
        self.result.setPlainText("翻译中…")
        self.result_row.setVisible(True)
        self.pipeline.submit_input(text)

    def _copy_result(self) -> None:
        text = self.result.toPlainText().strip()
        if text:
            QApplication.clipboard().setText(text)
            self.btn_copy.setText("已复制")
            QTimer.singleShot(1200, lambda: self.btn_copy.setText("复制"))

    def _on_close(self) -> None:
        self._save_geometry()
        self.quit_requested.emit()

    def closeEvent(self, event) -> None:  # noqa: N802
        self._save_geometry()
        super().closeEvent(event)

    def _reassert_topmost(self) -> None:
        if not self.isVisible():
            return
        keep_topmost(hwnd_of(self))

    # ------------------------------------------------------------------ #
    def set_click_through(self, enabled: bool) -> None:
        set_click_through(hwnd_of(self), enabled)

    # -- 拖动 --------------------------------------------------------- #
    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and event.position().y() <= 44:
            self._drag_origin = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_origin is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_origin)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._drag_origin is not None:
            self._drag_origin = None
            self._save_geometry()
            return
        super().mouseReleaseEvent(event)
