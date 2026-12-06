"""离屏渲染冒烟测试：不需要真实桌面，验证界面代码能跑起来并画出内容。

    .venv\\Scripts\\python.exe scripts\\smoke_ui.py
"""

from __future__ import annotations

import copy
import gc
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# 悬浮条关闭/移动时会把自身 cfg 落盘；这里用的是样例 cfg，必须隔离配置目录
os.environ["TT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="tt-smoke-")
if os.environ.get("TT_SMOKE_OFFSCREEN") == "1":
    os.environ["QT_QPA_PLATFORM"] = "offscreen"

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QTabWidget  # noqa: E402

from app.config import DEFAULT_CONFIG, set_  # noqa: E402
from app.pipeline import Pipeline  # noqa: E402
from app.ui.overlay import Overlay  # noqa: E402
from app.ui.settings import SettingsDialog  # noqa: E402

OUT = ROOT / "artifacts"


def stats(pixmap, path: Path) -> tuple[int, float]:
    pixmap.save(str(path))
    image = np.asarray(Image.open(path).convert("RGB"), dtype=np.float32)
    return image.shape[0] * image.shape[1], float(image.mean())


def main() -> int:
    OUT.mkdir(exist_ok=True)
    app = QApplication([])

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    set_(cfg, "capture.region", [200, 200, 900, 700])
    set_(cfg, "api.api_key_enc", "dpapi:demo")
    pipeline = Pipeline(cfg)

    overlay = Overlay(pipeline, cfg)
    overlay.resize(560, 380)
    rows = [
        {"start": 0, "count": 1, "src": "Sure, I can help with that. What's the error?", "dst": "当然，我可以帮你。报错是什么？"},
        {"start": 1, "count": 2, "src": "It says the module is not found.\nTry reinstalling it.", "dst": "它说找不到模块。\n试试重新安装。"},
        {"start": 3, "count": 1, "src": "Let me check the logs first.", "dst": ""},
    ]
    overlay._render(rows)
    overlay._on_state("monitoring", "监听中")
    overlay.show()
    app.processEvents()

    shot = overlay.grab()
    path = OUT / "overlay_offscreen.png"
    area, mean = stats(shot, path)
    print(f"overlay {shot.width()}x{shot.height()} px={area} mean={mean:.1f} -> {path.name}")

    dialog = SettingsDialog(cfg)
    dialog.show()
    app.processEvents()
    dshot = dialog.grab()
    dpath = OUT / "settings_offscreen.png"
    darea, dmean = stats(dshot, dpath)
    print(f"settings {dshot.width()}x{dshot.height()} px={darea} mean={dmean:.1f} -> {dpath.name}")

    # 捕获页单独截一张：新增的“捕获方式 / 窗口标题包含”要肉眼可查
    tabs = dialog.findChild(QTabWidget)
    if tabs is not None:
        tabs.setCurrentIndex(1)
        app.processEvents()
        cshot = dialog.grab()
        carea, cmean = stats(cshot, OUT / "settings_capture.png")
        print(f"settings#capture {cshot.width()}x{cshot.height()} mean={cmean:.1f} -> settings_capture.png")
    else:
        carea, cmean = 1, 255.0

    ok = area > 0 and mean > 5 and darea > 0 and dmean > 5 and carea > 0 and cmean > 5
    print("SMOKE", "PASS" if ok else "FAIL")

    # 显式按顺序销毁：否则解释器退出时才析构，偶发 0xC0000005 / 快速失败。
    try:
        pipeline.stop()
    except Exception:  # noqa: BLE001
        pass
    overlay.close()
    dialog.close()
    overlay.deleteLater()
    dialog.deleteLater()
    pipeline.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    app.quit()
    del pipeline, overlay, dialog
    gc.collect()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
