"""Run capture diagnostics off the Qt event loop."""

from __future__ import annotations

import threading

import numpy as np
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QVBoxLayout


from .theme import CONTROLS, MUTED, SURFACE, themed


class CapturePreviewDialog(QDialog):
    def set_theme(self, name: str) -> None:
        self.setStyleSheet(themed(CONTROLS, name))
        self.image.setStyleSheet(themed(f"background:{SURFACE}; color:{MUTED};", name))

    _ready = Signal(object, list, str)

    def __init__(self, pipeline, parent=None):
        super().__init__(parent)
        self.pipeline = pipeline
        self.setWindowTitle("屏译 · 捕获自检")
        self.resize(760, 540)
        self._active = True
        self.finished.connect(self._close)
        self._ready.connect(self._present)
        layout = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.refresh_button = QPushButton("重新抓取")
        self.refresh_button.clicked.connect(self.refresh)
        self.copy_button = QPushButton("复制 OCR 文本")
        self.copy_button.clicked.connect(self._copy)
        self.copy_button.setEnabled(False)
        self.info = QLabel("")
        self.info.setTextFormat(Qt.PlainText)
        for item in (self.refresh_button, self.copy_button, self.info):
            bar.addWidget(item)
        bar.addStretch()
        layout.addLayout(bar)
        self.image = QLabel("等待画面")
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setMinimumHeight(210)
        self.set_theme("paper")
        layout.addWidget(self.image, 3)
        self.text = QPlainTextEdit(readOnly=True)
        self.text.setPlaceholderText("识别出的原文只显示在这里，不会发送给翻译服务。")
        layout.addWidget(self.text, 2)
        self.refresh()

    def _close(self):
        self._active = False

    def refresh(self):
        self.refresh_button.setEnabled(False)
        self.info.setText("正在抓取与识别…")

        def work():
            frame = None
            lines = []
            msg = ""
            try:
                frame = self.pipeline.capture_preview()
                lines = self.pipeline.ocr_preview(frame)
            except Exception as exc:
                msg = str(exc)
            if self._active:
                try:
                    self._ready.emit(frame, lines, msg)
                except RuntimeError:  # dialog was closed while native OCR returned
                    pass

        threading.Thread(target=work, name="tt-diagnostics", daemon=True).start()

    def _present(self, frame, lines, msg):
        if not self._active:
            return
        self.refresh_button.setEnabled(True)
        self.text.setPlainText("\n".join(lines))
        self.copy_button.setEnabled(bool(lines))
        if frame is not None:
            bgr = np.ascontiguousarray(frame[:, :, :3])
            h, w = bgr.shape[:2]
            image = QImage(bgr.data, w, h, 3*w, QImage.Format_BGR888).copy()
            pixmap = QPixmap.fromImage(image)
            self.image.setPixmap(pixmap.scaled(self.image.size(), Qt.KeepAspectRatio,
                                              Qt.SmoothTransformation))
            self.info.setText(msg or f"{w} × {h} px · 识别到 {len(lines)} 行")
        else:
            self.image.setText("没有抓到画面")
            self.info.setText(msg)

    def _copy(self):
        QGuiApplication.clipboard().setText(self.text.toPlainText())
