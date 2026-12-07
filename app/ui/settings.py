"""设置窗口。"""

from __future__ import annotations

import copy
import threading

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..config import config_dir, config_path, get, get_api_key, set_, set_api_key, save
from ..translate import ApiSettings, Translator
from ..winutil import enum_visible_windows
from .theme import BAD, DIALOG, GOOD, MUTED, WARN, theme_name, themed


class SettingsDialog(QDialog):
    config_changed = Signal(dict)
    region_requested = Signal()
    preview_requested = Signal()

    _ping_done = Signal(bool, str)

    def __init__(self, cfg: dict, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("屏译 · 设置")
        self.setMinimumWidth(575)
        self._themed_labels = []
        self._ping_color = MUTED
        self.cfg = copy.deepcopy(cfg)
        self._ping_done.connect(self._on_ping_done)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        title = QLabel("屏译设置", objectName="dialogTitle")
        lay.addWidget(title)
        tip = QLabel("本地识别屏幕；只有文字会发往你配置的翻译服务。")
        self._themed_labels.append((tip, f"color:{MUTED};padding-bottom:5px;"))
        lay.addWidget(tip)
        tabs = QTabWidget(self)
        lay.addWidget(tabs, 1)

        tabs.addTab(self._tab_api(), "接口")
        tabs.addTab(self._tab_capture(), "捕获")
        tabs.addTab(self._tab_ui(), "外观")
        tabs.addTab(self._tab_hotkeys(), "热键")
        tabs.addTab(self._tab_about(), "关于")

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel, self)
        buttons.button(QDialogButtonBox.Save).setText("保存")
        buttons.button(QDialogButtonBox.Save).setObjectName("primary")
        buttons.button(QDialogButtonBox.Cancel).setText("取消")
        self.lbl_save = QLabel("")
        self.lbl_save.setWordWrap(True)
        self._themed_labels.append((self.lbl_save, f"color:{WARN};"))
        lay.addWidget(self.lbl_save)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.cb_theme.currentIndexChanged.connect(self._preview_theme)
        self._preview_theme()

    def _preview_theme(self) -> None:
        name = theme_name(self.cb_theme.currentData())
        self.setStyleSheet(themed(DIALOG, name))
        for label, style in self._themed_labels:
            label.setStyleSheet(themed(style, name))
        self.lbl_ping.setStyleSheet(themed(f"color:{self._ping_color};", name))

    def _set_ping_style(self, color: str) -> None:
        self._ping_color = color
        self.lbl_ping.setStyleSheet(themed(f"color:{color};", theme_name(self.cb_theme.currentData())))

    # ------------------------------------------------------------------ #
    def _tab_api(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        self.ed_base = QLineEdit(str(get(self.cfg, "api.base_url", "")))
        self.ed_model = QLineEdit(str(get(self.cfg, "api.model", "")))
        self.ed_key = QLineEdit()
        self.ed_key.setEchoMode(QLineEdit.Password)
        placeholder = "已保存（留空表示不修改）" if get(self.cfg, "api.api_key_enc") else "sk-... 或使用环境变量"
        self.ed_key.setPlaceholderText(placeholder)
        form.addRow("接口地址", self.ed_base)
        form.addRow("模型", self.ed_model)
        form.addRow("API Key", self.ed_key)

        row = QHBoxLayout()
        self.btn_ping = QPushButton("测试连接")
        self.btn_ping.clicked.connect(self._do_ping)
        self.lbl_ping = QLabel("")
        self.lbl_ping.setWordWrap(True)
        row.addWidget(self.btn_ping)
        row.addWidget(self.lbl_ping, 1)
        form.addRow("", self._wrap(row))

        tip = QLabel(
            "支持任何 OpenAI 兼容的 /chat/completions 接口（DeepSeek、Kimi、通义、本地 Ollama 等）。\n"
            "Key 用 Windows DPAPI 加密后保存在 config.json，不写入日志。"
        )
        tip.setWordWrap(True)
        self._themed_labels.append((tip, f"color:{MUTED}; font-size:12px;"))
        form.addRow("", tip)
        return page

    def _tab_capture(self) -> QWidget:
        page = QWidget()
        box = QVBoxLayout(page)

        form = QFormLayout()
        self._form_capture = form

        self.cb_mode = QComboBox()
        self.cb_mode.addItem("固定区域（推荐）", "region")
        self.cb_mode.addItem("跟随窗口（窗口移动也能跟住）", "window")
        idx_mode = self.cb_mode.findData(str(get(self.cfg, "capture.mode", "region") or "region"))
        self.cb_mode.setCurrentIndex(max(0, idx_mode))
        form.addRow("捕获方式", self.cb_mode)

        self.cmb_window = QComboBox()
        self.cmb_window.setEditable(True)
        self.cmb_window.setInsertPolicy(QComboBox.NoInsert)
        self.cmb_window.setCurrentText(str(get(self.cfg, "capture.window_title", "") or ""))
        seen: set[str] = set()
        for _hwnd, _title in enum_visible_windows():
            name = _title.strip()
            if name and name not in seen and len(name) > 2:
                seen.add(name)
                self.cmb_window.addItem(name)
        form.addRow("窗口标题包含", self.cmb_window)

        self.ed_region = QLineEdit(self._region_text())
        self.ed_region.setReadOnly(True)
        row = QHBoxLayout()
        row.addWidget(self.ed_region, 1)
        btn_pick = QPushButton("重新框选")
        btn_pick.clicked.connect(self._pick_region)
        row.addWidget(btn_pick)
        self._row_region = self._wrap(row)
        form.addRow("捕获区域", self._row_region)
        self.cb_mode.currentIndexChanged.connect(self._sync_capture_mode)
        self._sync_capture_mode()

        self.sp_interval = QSpinBox()
        self.sp_interval.setRange(700, 20000)
        self.sp_interval.setSingleStep(100)
        self.sp_interval.setSuffix(" ms")
        self.sp_interval.setValue(int(get(self.cfg, "capture.interval_ms", 1000) or 1000))
        form.addRow("刷新间隔", self.sp_interval)

        self.sp_threshold = QDoubleSpinBox()
        self.sp_threshold.setDecimals(4)
        self.sp_threshold.setRange(0.0, 0.2)
        self.sp_threshold.setSingleStep(0.001)
        self.sp_threshold.setValue(float(get(self.cfg, "capture.diff_threshold", 0.004) or 0.004))
        form.addRow("画面变化阈值", self.sp_threshold)

        self.cb_engine = QComboBox()
        self.cb_engine.addItem("自动（推荐）", "auto")
        self.cb_engine.addItem("RapidOCR（离线）", "rapid")
        self.cb_engine.addItem("Windows OCR（需安装组件）", "windows")
        idx = self.cb_engine.findData(str(get(self.cfg, "ocr.engine", "auto")))
        self.cb_engine.setCurrentIndex(max(0, idx))
        form.addRow("OCR 引擎", self.cb_engine)

        self.sp_scale = QDoubleSpinBox()
        self.sp_scale.setRange(1.0, 3.0)
        self.sp_scale.setSingleStep(0.5)
        self.sp_scale.setValue(float(get(self.cfg, "ocr.scale", 2.0) or 2.0))
        form.addRow("OCR 放大倍数", self.sp_scale)

        self.sp_score = QDoubleSpinBox()
        self.sp_score.setRange(0.0, 0.99)
        self.sp_score.setSingleStep(0.05)
        self.sp_score.setValue(float(get(self.cfg, "ocr.min_score", 0.5) or 0.5))
        form.addRow("置信度下限", self.sp_score)

        self.sp_threads = QSpinBox()
        self.sp_threads.setRange(0, 4)
        self.sp_threads.setSpecialValueText("自动（最多 2 线程）")
        self.sp_threads.setValue(int(get(self.cfg, "ocr.threads", 2) if get(self.cfg, "ocr.threads", 2) is not None else 2))
        self.sp_threads.setToolTip(
            "RapidOCR 最多 4 线程；0 自动使用最多 2 线程，不能让后台 OCR 吃满所有核心。"
        )
        form.addRow("OCR 线程数", self.sp_threads)

        box.addLayout(form)

        btn = QPushButton("捕获自检（看看现在能抓到什么）")
        btn.clicked.connect(self.preview_requested.emit)
        box.addWidget(btn)
        hint = QLabel(
            "追求低延迟建议 1000 ms，低功耗可调到 2000–3000 ms；小字号建议只框文字。\n"
            "OCR 线程数保持 2 即可；调到 0 会占满 CPU 且识别更慢。\n"
            "若捕获区域全黑，说明该窗口有硬件加速保护，请改用其它窗口。"
        )
        hint.setWordWrap(True)
        self._themed_labels.append((hint, f"color:{MUTED}; font-size:12px;"))
        box.addWidget(hint)
        box.addStretch(1)
        return page

    def _tab_ui(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)

        self.cb_theme = QComboBox()
        self.cb_theme.setAccessibleName("界面主题")
        self.cb_theme.addItem("暖白 · 陶土橙", "paper")
        self.cb_theme.addItem("深色 · 靛蓝", "dark")
        self.cb_theme.setCurrentIndex(self.cb_theme.findData(theme_name(get(self.cfg, "ui.theme"))))
        form.addRow("界面主题", self.cb_theme)

        self.sl_opacity = QSlider(Qt.Horizontal)
        self.sl_opacity.setRange(50, 100)
        self.sl_opacity.setValue(int(float(get(self.cfg, "ui.opacity", 0.92) or 0.92) * 100))
        form.addRow("不透明度", self.sl_opacity)

        self.sp_font = QSpinBox()
        self.sp_font.setRange(10, 30)
        self.sp_font.setValue(int(get(self.cfg, "ui.font_size", 16) or 16))
        form.addRow("字号", self.sp_font)

        self.cb_src = QCheckBox("同时显示英文原文")
        self.cb_src.setChecked(bool(get(self.cfg, "ui.show_original", True)))
        form.addRow("", self.cb_src)

        self.cb_copy = QCheckBox("中文转英文后自动复制到剪贴板")
        self.cb_copy.setChecked(bool(get(self.cfg, "ui.auto_copy", True)))
        form.addRow("", self.cb_copy)

        self.cb_click = QCheckBox("鼠标穿透（点不到按钮，用托盘或热键恢复）")
        self.cb_click.setChecked(bool(get(self.cfg, "ui.click_through", False)))
        form.addRow("", self.cb_click)

        hint = QLabel("悬浮条可以直接拖动；右下角拖拽改大小。")
        self._themed_labels.append((hint, f"color:{MUTED}; font-size:12px;"))
        form.addRow("", hint)
        return page

    def _tab_hotkeys(self) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        self.ed_hk_region = QLineEdit(str(get(self.cfg, "hotkeys.region", "")))
        self.ed_hk_pause = QLineEdit(str(get(self.cfg, "hotkeys.pause", "")))
        self.ed_hk_focus = QLineEdit(str(get(self.cfg, "hotkeys.focus_input", "")))
        self.ed_hk_toggle = QLineEdit(str(get(self.cfg, "hotkeys.toggle", "")))
        form.addRow("框选区域", self.ed_hk_region)
        form.addRow("暂停 / 继续", self.ed_hk_pause)
        form.addRow("跳到输入框", self.ed_hk_focus)
        form.addRow("显示 / 隐藏", self.ed_hk_toggle)
        hint = QLabel("格式如 Ctrl+Alt+R。修改后需要重启程序生效。")
        self._themed_labels.append((hint, f"color:{MUTED}; font-size:12px;"))
        form.addRow("", hint)
        return page

    def _tab_about(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addWidget(QLabel(f"屏译 Timely Translation {__version__}"))
        lay.addWidget(QLabel(f"配置文件：{config_path()}"))
        btn = QPushButton("打开配置目录")
        btn.clicked.connect(self._open_config_dir)
        lay.addWidget(btn)
        lay.addWidget(QLabel("OCR：RapidOCR（PaddleOCR 模型，离线、本地推理）"))
        lay.addWidget(QLabel("翻译：OpenAI 兼容 /chat/completions（流式）"))
        lay.addStretch(1)
        return page

    # ------------------------------------------------------------------ #
    def _wrap(self, layout: QHBoxLayout) -> QWidget:
        w = QWidget()
        layout.setContentsMargins(0, 0, 0, 0)
        w.setLayout(layout)
        return w

    def _region_text(self) -> str:
        region = get(self.cfg, "capture.region")
        if not region or len(region) != 4:
            return "（未选择）"
        return f"x={region[0]}  y={region[1]}  {region[2]}×{region[3]} 物理像素"

    def _sync_capture_mode(self, *_args) -> None:
        window_mode = self.cb_mode.currentData() == "window"
        for widget, visible in ((self._row_region, not window_mode),
                                (self.cmb_window, window_mode)):
            widget.setVisible(visible)
            label = self._form_capture.labelForField(widget)
            if label is not None:
                label.setVisible(visible)

    def set_region(self, region: list[int]) -> None:
        set_(self.cfg, "capture.region", list(region))
        self.ed_region.setText(self._region_text())

    def _pick_region(self) -> None:
        self.region_requested.emit()

    def _open_config_dir(self) -> None:
        import os

        os.startfile(str(config_dir()))  # noqa: S606

    def _do_ping(self) -> None:
        base = self.ed_base.text().strip()
        model = self.ed_model.text().strip()
        cfg = copy.deepcopy(self.cfg)
        set_(cfg, "api.base_url", base)
        set_(cfg, "api.model", model)
        settings = ApiSettings.from_config(cfg)
        entered = self.ed_key.text().strip()
        settings.api_key = entered or get_api_key(cfg) or ""
        if not settings.api_key:
            self._set_ping_style(BAD)
            self.lbl_ping.setText("请先填写 API Key")
            return
        self.btn_ping.setEnabled(False)
        self._set_ping_style(MUTED)
        self.lbl_ping.setText("测试中…")

        def run() -> None:
            translator = Translator(settings)
            try:
                cost = translator.ping()
                self._ping_done.emit(True, f"连接正常（{cost * 1000:.0f} ms）")
            except Exception as exc:  # noqa: BLE001
                self._ping_done.emit(False, f"失败：{exc}")

        threading.Thread(target=run, daemon=True).start()

    def _on_ping_done(self, ok: bool, message: str) -> None:
        self.btn_ping.setEnabled(True)
        color = GOOD if ok else BAD
        self._set_ping_style(color)
        self.lbl_ping.setText(message)

    # ------------------------------------------------------------------ #
    def _save(self) -> None:
        cfg = self.cfg
        set_(cfg, "api.base_url", self.ed_base.text().strip())
        set_(cfg, "api.model", self.ed_model.text().strip())
        key = self.ed_key.text().strip()
        if key:
            try:
                set_api_key(cfg, key)
            except OSError as exc:
                self.lbl_save.setText(str(exc))
                return
        set_(cfg, "capture.mode", self.cb_mode.currentData() or "region")
        set_(cfg, "capture.window_title", self.cmb_window.currentText().strip())
        set_(cfg, "capture.interval_ms", int(self.sp_interval.value()))
        set_(cfg, "capture.diff_threshold", float(self.sp_threshold.value()))
        set_(cfg, "ocr.engine", self.cb_engine.currentData())
        set_(cfg, "ocr.scale", float(self.sp_scale.value()))
        set_(cfg, "ocr.min_score", float(self.sp_score.value()))
        set_(cfg, "ocr.threads", int(self.sp_threads.value()))
        set_(cfg, "ui.theme", theme_name(self.cb_theme.currentData()))
        set_(cfg, "ui.opacity", round(self.sl_opacity.value() / 100.0, 2))
        set_(cfg, "ui.font_size", int(self.sp_font.value()))
        set_(cfg, "ui.show_original", bool(self.cb_src.isChecked()))
        set_(cfg, "ui.auto_copy", bool(self.cb_copy.isChecked()))
        set_(cfg, "ui.click_through", bool(self.cb_click.isChecked()))
        set_(cfg, "hotkeys.region", self.ed_hk_region.text().strip())
        set_(cfg, "hotkeys.pause", self.ed_hk_pause.text().strip())
        set_(cfg, "hotkeys.focus_input", self.ed_hk_focus.text().strip())
        set_(cfg, "hotkeys.toggle", self.ed_hk_toggle.text().strip())
        set_(cfg, "onboarding_done", True)
        try:
            save(cfg)
        except Exception as exc:  # noqa: BLE001
            self.lbl_save.setText(f"保存失败：{exc}")
            return
        self.config_changed.emit(cfg)
        self.accept()
