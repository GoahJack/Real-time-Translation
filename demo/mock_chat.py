"""模拟聊天窗口：替代虚拟机里的 Claude 界面，用于离线端到端自测。

    python -m demo.mock_chat
"""

from __future__ import annotations

import sys

from PySide6.QtCore import QRect, QTimer, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication,
    QLabel,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .corpus import PAIRS


class MockChatWindow(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Claude — 演示窗口")
        self.resize(700, 560)
        self.setStyleSheet("QWidget { background: #ffffff; }")

        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)

        title = QLabel("Claude")
        font = QFont("Segoe UI")
        font.setPixelSize(15)
        font.setBold(True)
        title.setFont(font)
        title.setStyleSheet("color:#1f2328;")
        lay.addWidget(title)

        self.view = QTextBrowser()
        self.view.setObjectName("chat")
        self.view.setStyleSheet(
            "QTextBrowser#chat { background:#ffffff; border:1px solid #e5e7eb;"
            " border-radius:8px; padding:10px; color:#1f2328; }"
        )
        body = QFont("Segoe UI")
        body.setPixelSize(18)
        self.view.setFont(body)
        lay.addWidget(self.view, 1)

        self._html: list[str] = []
        self.set_conversation([])

    # ------------------------------------------------------------------ #
    def set_conversation(self, lines: list[str]) -> None:
        self._html = []
        for index, line in enumerate(lines):
            who = "你" if index % 2 == 0 else "Claude"
            color = "#0b5cad" if who == "Claude" else "#6b7280"
            self._html.append(
                f'<div style="color:{color}; font-size:13px; margin-top:8px">{who}</div>'
                f'<div style="margin:2px 0 10px 0; line-height:1.45">{line}</div>'
            )
        self.view.setHtml("".join(self._html))

    def append_line(self, line: str) -> None:
        index = len(self._html)
        who = "你" if index % 2 == 0 else "Claude"
        color = "#0b5cad" if who == "Claude" else "#6b7280"
        self._html.append(
            f'<div style="color:{color}; font-size:13px; margin-top:8px">{who}</div>'
            f'<div style="margin:2px 0 10px 0; line-height:1.45">{line}</div>'
        )
        self.view.setHtml("".join(self._html))
        bar = self.view.verticalScrollBar()
        bar.setValue(bar.maximum())

    def text_rect(self) -> QRect:
        """文本区域在屏幕上的位置（逻辑像素）。"""
        top_left = self.view.mapToGlobal(self.view.rect().topLeft())
        return QRect(top_left, self.view.size())


def main() -> int:
    app = QApplication(sys.argv)
    window = MockChatWindow()
    window.move(80, 80)
    window.show()

    state = {"i": 0}

    def step() -> None:
        if state["i"] >= len(PAIRS):
            state["i"] = 0
            window.set_conversation([])
        window.append_line(PAIRS[state["i"]][0])
        state["i"] += 1

    for index in range(2):
        window.append_line(PAIRS[index][0])
    state["i"] = 2

    timer = QTimer()
    timer.timeout.connect(step)
    timer.start(6000)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
