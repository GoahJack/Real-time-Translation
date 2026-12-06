"""跟随窗口模式验收：窗口移动后，抓到的画面要跟着窗口走。

    .venv\\Scripts\\python.exe scripts\\window_mode_check.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="tt-win-"))
os.environ["TT_CONFIG_DIR"] = str(TMP)

from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.capture import frame_stats  # noqa: E402
from app.pipeline import Pipeline  # noqa: E402
from app.winutil import find_window, window_rect  # noqa: E402
from demo.corpus import PAIRS  # noqa: E402
from demo.mock_chat import MockChatWindow  # noqa: E402

TITLE = "Claude — 演示窗口"
OUT = ROOT / "artifacts"


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def main() -> int:
    qt = QApplication([])
    win = MockChatWindow()
    win.setWindowTitle(TITLE)
    win.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    win.move(80, 90)
    win.set_conversation([PAIRS[0][1], PAIRS[0][0], PAIRS[1][1]])
    win.show()
    win.raise_()
    win.activateWindow()
    wait(700)

    cfg = {
        "capture": {"mode": "window", "window_title": TITLE, "interval_ms": 60000},
        "api": {"api_key_enc": "dpapi:demo"},
    }
    pipeline = Pipeline(cfg)
    first = pipeline.capture_preview()
    stats1 = frame_stats(first)
    hwnd = find_window(TITLE)
    rect1 = window_rect(hwnd) if hwnd else None

    expect1 = (rect1[0], rect1[1], rect1[2] - 0, rect1[3] - 0) if rect1 else None
    ok_size1 = expect1 is not None and abs(first.shape[1] - rect1[2]) <= 2 and abs(first.shape[0] - rect1[3]) <= 2

    win.move(80 + 160, 90 + 120)
    wait(600)
    second = pipeline.capture_preview()
    stats2 = frame_stats(second)
    rect2 = window_rect(hwnd) if hwnd else None
    ok_size2 = rect2 is not None and abs(second.shape[1] - rect2[2]) <= 2 and abs(second.shape[0] - rect2[3]) <= 2
    moved = rect1 is not None and rect2 is not None and (rect1[0], rect1[1]) != (rect2[0], rect2[1])

    ok = bool(hwnd and ok_size1 and ok_size2 and moved and stats1["mean"] > 80 and stats2["mean"] > 80)
    OUT.mkdir(exist_ok=True)
    (OUT / "window_mode_result.json").write_text(
        json.dumps(
            {
                "hwnd": hwnd,
                "rect_before": list(rect1) if rect1 else None,
                "rect_after": list(rect2) if rect2 else None,
                "frame_before": stats1,
                "frame_after": stats2,
                "size_match_before": ok_size1,
                "size_match_after": ok_size2,
                "moved": moved,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"rect_before={rect1} rect_after={rect2} moved={moved}")
    print(f"frame_before={stats1} frame_after={stats2}")
    print(f"size_match_before={ok_size1} size_match_after={ok_size2}")
    print("WINDOW_MODE", "PASS" if ok else "FAIL")

    pipeline.stop()
    pipeline.deleteLater()
    win.close()
    win.deleteLater()
    qt.processEvents()
    qt.quit()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
