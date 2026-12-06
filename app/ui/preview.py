"""捕获自检对话框：看抓到的图 + OCR 结果。"""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication, QImage, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
)

from ..pipeline import Pipeline


class CapturePreviewDialog(QDialog):
    def __init__(self, pipeline: Pipeline, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("捕获自检")
        self.resize(760, 540)
        self.pipeline = pipeline
        self._lines: list[str] = []

        lay = QVBoxLayout(self)
        bar = QHBoxLayout()
        self.btn_refresh = QPushButton("重新抓取")
        self.btn_refresh.clicked.connect(self.refresh)
        self.btn_copy = QPushButton("复制 OCR 文本")
        self.btn_copy.clicked.connect(self._copy)
        self.lbl_info = QLabel("")
        bar.addWidget(self.btn_refresh)
        bar.addWidget(self.btn_copy)
        bar.addWidget(self.lbl_info, 1)
        lay.addLayout(bar)

        self.image = QLabel("还没有抓取")
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setMinimumHeight(240)
        self.image.setStyleSheet("background:#1b1d22; color:#888;")
        lay.addWidget(self.image, 3)

        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setPlaceholderText("OCR 结果")
        lay.addWidget(self.text, 2)

        self.refresh()

    def refresh(self) -> None:
        self.lbl_info.setText("抓取中…")
        QGuiApplication.processEvents()
        try:
            frame = self.pipeline.capture_preview()
        except Exception as exc:  # noqa: BLE001
            self.lbl_info.setText(f"抓取失败：{exc}")
            return
        bgr = np.ascontiguousarray(frame[:, :, :3])
        h, w = bgr.shape[:2]
        image = QImage(bgr.data, w, h, 3 * w, QImage.Format_BGR888).copy()
        pixmap = QPixmap.fromImage(image)
        self.image.setPixmap(
            pixmap.scaled(self.image.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation)
        )
        self.lbl_info.setText(f"抓取 {w}×{h} px，识别中…")
        QGuiApplication.processEvents()
        try:
            lines = self.pipeline.ocr_preview(frame)
        except Exception as exc:  # noqa: BLE001
            self.lbl_info.setText(f"OCR 失败：{exc}")
            return
        self._lines = lines
        self.text.setPlainText("\n".join(lines))
        self.lbl_info.setText(f"抓取 {w}×{h} px，识别到 {len(lines)} 行")

    def _copy(self) -> None:
        QGuiApplication.clipboard().setText("\n".join(self._lines))
