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
    set_(cfg, "api.api_key_enc", "offline-demo-not-a-real-key")
    set_(cfg, "ui.opacity", 1.0)
    pipeline = Pipeline(cfg)

    overlay = Overlay(pipeline, cfg)
    overlay.resize(376, 550)
    rows = [
        {"start": 0, "count": 1, "src": "I found why the test was failing.", "dst": "我找到测试失败的原因了。"},
        {"start": 1, "count": 2, "src": "The module is loaded before the config is ready.", "dst": "配置还没准备好，模块就已经加载了。"},
        {"start": 3, "count": 1, "src": "I will add a regression test.", "dst": "我会补一个回归测试。"},
    ]
    overlay._render(rows)
    pipeline._paused = False  # demo state; do not start capture or network
    overlay._on_state("monitoring", "监听中")
    overlay.show()
    app.processEvents()

    shot = overlay.grab()
    path = OUT / "overlay_offscreen.png"
    area, mean = stats(shot, path)
    print(f"overlay {shot.width()}x{shot.height()} px={area} mean={mean:.1f} -> {path.name}")

    overlay._render([
        {"src": "The issue is in the startup order. The module reads the configuration before the project settings are loaded, so the first run uses defaults. Later runs can appear to work because the settings are already cached.",
         "dst": "问题出在启动顺序：模块在项目设置加载前就读取了配置，所以第一次运行会使用默认值。之后看起来又恢复正常，是因为设置已经被缓存。"},
        {"src": "I’ll move the configuration read into the startup function. This keeps imports free of side effects and leaves the command-line interface unchanged. Then I’ll add a test that starts with an empty cache.",
         "dst": "我会把读取配置的步骤移到启动函数里。这样导入模块时不会产生副作用，命令行用法也不变。然后补一个从空缓存启动的测试。"},
        {"src": "To verify the fix, run python -m pytest -q. Check that the first run uses the project settings, and that an explicit command-line flag still takes precedence.",
         "dst": "可以运行 python -m pytest -q 验证。确认第一次运行就用上项目设置，同时检查显式传入的命令行参数仍然优先。"},
    ])
    overlay.btn_reader.click()
    app.processEvents()
    wide = overlay.grab()
    warea, wmean = stats(wide, OUT / "overlay_reader.png")
    reader_ok = wide.width() > shot.width() and warea > area and wmean > 5
    print(f"reader {wide.width()}x{wide.height()} px={warea} mean={wmean:.1f}")
    overlay.btn_reader.click()
    overlay._render(rows)
    app.processEvents()
    reader_ok = reader_ok and overlay.size() == shot.size()

    overlay.focus_input()
    overlay.input.setText("先修这个问题，再跑测试。")
    set_(cfg, "ui.auto_copy", False)
    overlay._on_input_result("Fix this first, then run the tests.", "")
    app.processEvents()
    stats(overlay.grab(), OUT / "overlay_reply.png")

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

    ok = area > 0 and mean > 5 and darea > 0 and dmean > 5 and carea > 0 and cmean > 5 and reader_ok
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
