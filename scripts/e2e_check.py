"""端到端自测：真实截屏 + 真实 OCR + 本地假翻译接口 + 真实界面渲染。

不需要虚拟机，也不需要真的 API Key。运行约 35 秒：

    .venv\\Scripts\\python.exe scripts\\e2e_check.py
"""

from __future__ import annotations

import copy
import gc
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# 这个脚本会用假 Key / 假接口跑完整流水线，界面保存几何信息时会写配置。
# 必须先把配置目录指到临时目录，否则会覆盖用户真实的 config.json（曾经踩过一次）。
os.environ["TT_CONFIG_DIR"] = tempfile.mkdtemp(prefix="tt-e2e-")

from demo.corpus import PAIRS  # noqa: E402
from demo.fake_api import FakeApi  # noqa: E402
from demo.mock_chat import MockChatWindow  # noqa: E402

from PySide6.QtCore import QCoreApplication, QEvent, QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.config import DEFAULT_CONFIG, set_, set_api_key  # noqa: E402
from app.pipeline import Pipeline  # noqa: E402
from app.ui.overlay import Overlay  # noqa: E402

OUT = ROOT / "artifacts"


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def main() -> int:
    OUT.mkdir(exist_ok=True)
    app = QApplication(sys.argv[:1])

    api = FakeApi(0).start()

    window = MockChatWindow()
    window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    window.move(70, 60)
    window.set_conversation([PAIRS[0][0], PAIRS[1][0]])
    window.show()
    window.raise_()
    window.activateWindow()
    app.processEvents()
    wait(400)

    dpr = float(app.primaryScreen().devicePixelRatio())
    rect = window.text_rect()
    region = [
        int(round(rect.x() * dpr)),
        int(round(rect.y() * dpr)),
        int(round(rect.width() * dpr)),
        int(round(rect.height() * dpr)),
    ]
    print(f"dpr={dpr} 窗口文本区(逻辑)={rect.x()},{rect.y()},{rect.width()}x{rect.height()}"
          f" 捕获区(物理)={region}")

    cfg = copy.deepcopy(DEFAULT_CONFIG)
    set_(cfg, "capture.region", region)
    set_(cfg, "capture.interval_ms", 1500)
    set_(cfg, "api.base_url", api.base_url)
    set_(cfg, "api.model", "fake-translator")
    set_api_key(cfg, "test-key-not-real")

    started = time.time()
    pipeline = Pipeline(cfg)
    overlay = Overlay(pipeline, cfg)
    overlay.move(900, 80)
    overlay.resize(520, 330)
    overlay.show()

    snapshots: list[list] = []
    states: list[tuple[str, str]] = []
    notices: list[str] = []
    pipeline.rows_updated.connect(lambda rows: snapshots.append(rows))
    pipeline.state_changed.connect(lambda s, m: states.append((s, m)))
    pipeline.notice.connect(notices.append)

    app.processEvents()
    wait(500)
    pipeline.start()

    # 抓屏一次，确认不是全黑
    frame = pipeline.capture_preview()
    mean = float(frame[:, :, :3].mean())
    print(f"抓帧 {frame.shape[1]}x{frame.shape[0]} 平均亮度 {mean:.1f}")

    wait(9000)
    window.append_line(PAIRS[2][0])
    print("追加第 3 句")
    wait(9000)
    window.append_line(PAIRS[3][0])
    print("追加第 4 句")
    wait(10000)

    overlay.grab().save(str(OUT / "e2e_overlay.png"))
    pipeline.stop()
    api.stop()
    window.close()
    overlay.close()

    rows = snapshots[-1] if snapshots else []
    joined = "\n".join((row.get("dst") or "") for row in rows)
    src_joined = "\n".join((row.get("src") or "") for row in rows)
    expect_1 = PAIRS[2][1]
    expect_2 = PAIRS[3][1]
    hit_1 = expect_1 in joined
    hit_2 = expect_2 in joined
    non_empty = sum(1 for row in rows if (row.get("dst") or "").strip())

    result = {
        "seconds": round(time.time() - started, 1),
        "dpr": dpr,
        "region": region,
        "frame_mean_brightness": round(mean, 1),
        "updates": len(snapshots),
        "rows": len(rows),
        "rows_with_text": non_empty,
        "expect_1": expect_1,
        "hit_1": hit_1,
        "expect_2": expect_2,
        "hit_2": hit_2,
        "notices": notices[-5:],
        "states_tail": states[-5:],
        "sample_src": src_joined[:600],
        "sample_dst": joined[:600],
        "screenshot": "artifacts/e2e_overlay.png",
    }
    (OUT / "e2e_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({k: v for k, v in result.items() if not k.startswith("sample")},
                     ensure_ascii=False, indent=2))
    print("---- 原文样本 ----")
    print(result["sample_src"])
    print("---- 译文样本 ----")
    print(result["sample_dst"])

    ok = bool(rows) and non_empty >= 1 and (hit_1 or hit_2)
    print("E2E", "PASS" if ok else "FAIL")

    # 显式销毁 Qt 对象，避免解释器退出时偶发 0xC0000005（会污染退出码）
    overlay.deleteLater()
    window.deleteLater()
    pipeline.deleteLater()
    app.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    app.processEvents()
    app.quit()
    del overlay, window, pipeline, api
    gc.collect()
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
