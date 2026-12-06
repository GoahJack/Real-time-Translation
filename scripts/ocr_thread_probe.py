# -*- coding: utf-8 -*-
"""OCR 线程数 vs 单次耗时 / CPU 时间。

    python scripts/ocr_thread_probe.py --image artifacts/real_screen_shot.png
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from app.ocr.base import preprocess  # noqa: E402


def run_once(img, threads: int):
    from rapidocr_onnxruntime import RapidOCR

    kwargs = {}
    if threads > 0:
        kwargs["intra_op_num_threads"] = threads
        kwargs["inter_op_num_threads"] = 1
    t0 = time.perf_counter()
    engine = RapidOCR(**kwargs)
    init = time.perf_counter() - t0

    cpu0 = time.process_time()
    t0 = time.perf_counter()
    result, _ = engine(img)
    wall = time.perf_counter() - t0
    cpu = time.process_time() - cpu0
    return {
        "threads": threads,
        "init_s": round(init, 2),
        "wall_s": round(wall, 2),
        "cpu_s": round(cpu, 2),
        "avg_cores": round(cpu / max(wall, 1e-6), 2),
        "lines": len(result or []),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default=str(ROOT / "artifacts" / "real_screen_shot.png"))
    ap.add_argument("--threads", default="1,2,4,0")
    args = ap.parse_args(argv)

    img = cv2.imread(args.image)
    if img is None:
        raise SystemExit(f"读不到图片：{args.image}")
    img = preprocess(img, scale=2.0)
    print(f"image={args.image} processed={img.shape} cores={__import__('os').cpu_count()}", flush=True)

    rows = []
    for item in args.threads.split(","):
        threads = int(item)
        try:
            rows.append(run_once(img, threads))
        except Exception as exc:  # noqa: BLE001
            rows.append({"threads": threads, "error": f"{type(exc).__name__}: {exc}"})
        print(json.dumps(rows[-1], ensure_ascii=False), flush=True)

    out = ROOT / "artifacts" / "ocr_threads.json"
    out.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"-> {out}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
