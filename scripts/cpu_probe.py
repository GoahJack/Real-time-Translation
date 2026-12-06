# -*- coding: utf-8 -*-
"""量一下主程序到底吃多少 CPU。

两种场景：
  static —— 模拟窗内容不动（用户在看上一段回复）
  stream —— 每 2 秒追加一行（Claude 正在输出）

输出 artifacts/cpu_<mode>.json：进程 CPU%（单核百分比 = 100 表示跑满一个核）
以及 stats（抓帧数、被跳过数、OCR 次数）。

    python scripts/cpu_probe.py --mode static --seconds 30
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

os.environ.setdefault("TT_CONFIG_DIR", tempfile.mkdtemp(prefix="tt-cpu-"))

from PySide6.QtCore import QEventLoop, Qt, QTimer  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from app.config import get, load, save, set_  # noqa: E402
from app.pipeline import Pipeline  # noqa: E402
from demo.corpus import PAIRS  # noqa: E402
from demo.fake_api import FakeApi  # noqa: E402
from demo.mock_chat import MockChatWindow  # noqa: E402

OUT = ROOT / "artifacts"

STREAM_LINES = [
    "First, check that the interpreter you are using is the one in the virtual environment.",
    "Run pip list to see whether the package is really installed there.",
    "If it is missing, install it again and print the resulting path.",
    "You can also compare sys.executable with the path of the python command.",
    "That usually explains why the import keeps failing in the editor.",
    "After that, restart the kernel so the new package is picked up.",
]


def wait(ms: int) -> None:
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["static", "stream"], default="static")
    ap.add_argument("--seconds", type=float, default=30.0)
    ap.add_argument("--interval", type=int, default=2500)
    ap.add_argument("--threads", type=int, default=None, help="覆盖 ocr.threads（0=不限，-1 表示用配置值）")
    args = ap.parse_args(argv)

    app = QApplication.instance() or QApplication(sys.argv)
    api = FakeApi(port=0)
    api.start()

    window = MockChatWindow()
    window.setWindowFlag(Qt.WindowStaysOnTopHint, True)
    window.move(60, 40)
    window.set_conversation([PAIRS[0][0], PAIRS[1][0]])
    window.show()
    window.raise_()
    window.activateWindow()
    app.processEvents()

    dpr = window.windowHandle().devicePixelRatio() if window.windowHandle() else 1.0
    rect = window.text_rect()
    region = [
        int(round(rect.x() * dpr)),
        int(round(rect.y() * dpr)),
        int(round(rect.width() * dpr)),
        int(round(rect.height() * dpr)),
    ]

    cfg = load()
    set_(cfg, "capture.mode", "region")
    set_(cfg, "capture.region", region)
    set_(cfg, "capture.interval_ms", args.interval)
    if args.threads is not None and args.threads >= 0:
        set_(cfg, "ocr.threads", args.threads)
    set_(cfg, "api.base_url", api.base_url)
    set_(cfg, "api.model", "fake-translator")
    save(cfg)
    os.environ["DEEPSEEK_API_KEY"] = "fake-key-for-cpu-probe"

    pipe = Pipeline(load())
    pipe.apply_config(load())
    pipe.start()

    rows = {"n": 0}
    pipe.rows_updated.connect(lambda _rows: rows.__setitem__("n", rows["n"] + 1))

    app.processEvents()
    wait(1500)  # 让 OCR 引擎加载完，别把初始化算进稳态

    print(f"mode={args.mode} seconds={args.seconds} region={region} dpr={dpr}", flush=True)
    cpu0 = time.process_time()
    wall0 = time.perf_counter()

    appended = 0
    next_append = 2.0
    samples = []
    start_wall = time.perf_counter()
    while time.perf_counter() - start_wall < args.seconds:
        wait(500)
        el = time.perf_counter() - start_wall
        samples.append(
            {
                "t": round(el, 2),
                "cpu_pct": round((time.process_time() - cpu0) / max(1e-6, time.perf_counter() - wall0) * 100, 1),
                "rows": rows["n"],
                **{k: pipe.stats.get(k) for k in ("frames", "skipped", "ocr_calls")},
            }
        )
        if args.mode == "stream" and el >= next_append and appended < len(STREAM_LINES):
            window.append_line(STREAM_LINES[appended])
            appended += 1
            next_append += 2.0

    wall = time.perf_counter() - wall0
    cpu = time.process_time() - cpu0
    result = {
        "mode": args.mode,
        "seconds": round(wall, 1),
        "cpu_seconds": round(cpu, 2),
        "cpu_avg_pct": round(cpu / wall * 100, 1),
        "cpu_peak_pct": max(s["cpu_pct"] for s in samples) if samples else 0,
        "frames": pipe.stats.get("frames"),
        "skipped": pipe.stats.get("skipped"),
        "ocr_calls": pipe.stats.get("ocr_calls"),
        "ocr_ms_last": pipe.stats.get("ocr_ms"),
        "rows_events": rows["n"],
        "interval_ms": args.interval,
        "threads": (lambda v: 2 if v is None else int(v))(get(load(), "ocr.threads", 2)),
        "samples": samples,
    }
    print(json.dumps({k: v for k, v in result.items() if k != "samples"}, ensure_ascii=False, indent=2), flush=True)

    OUT.mkdir(exist_ok=True)
    path = OUT / f"cpu_{args.mode}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"-> {path}", flush=True)

    pipe.stop()
    window.close()
    pipe.deleteLater()
    window.deleteLater()
    app.processEvents()
    api.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
