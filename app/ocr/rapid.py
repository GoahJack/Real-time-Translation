"""RapidOCR（onnxruntime，离线，中英混排）后端。"""

from __future__ import annotations

import os

import numpy as np

from .base import OcrEngine, OcrResult, assemble_lines, preprocess

# Bound the detector image and recognizer batch independently of screen size.
DETECTOR_MAX_SIDE = 1280
DETECTOR_MAX_PIXELS = 790_000


class RapidOcrEngine(OcrEngine):
    name = "rapidocr"

    def __init__(self, scale: float = 2.0, min_score: float = 0.5, threads: int = 2) -> None:
        self.scale = float(scale)
        self.min_score = float(min_score)
        cpu_count = os.cpu_count() or 1
        self.threads = min(cpu_count, 4, max(1, int(threads) or 2))
        self._engine = None

    def _ensure(self):
        if self._engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as exc:  # pragma: no cover
                raise RuntimeError(
                    "未安装 rapidocr-onnxruntime，请运行：pip install rapidocr-onnxruntime"
                ) from exc
            kwargs = {"det_limit_type": "max", "rec_batch_num": 2,
                      "use_cls": False,
                      "max_side_len": DETECTOR_MAX_SIDE,
                      "intra_op_num_threads": self.threads, "inter_op_num_threads": 1}
            self._engine = RapidOCR(**kwargs)
        return self._engine

    def recognize(self, frame_bgra: np.ndarray) -> OcrResult:
        engine = self._ensure()
        image = preprocess(frame_bgra, self.scale,
                           max_side=DETECTOR_MAX_SIDE, max_pixels=DETECTOR_MAX_PIXELS)
        # Prevent the upstream minimum-side resize from upscaling a thin strip.
        h, w = image.shape[:2]
        if min(h, w) < 32:
            image = np.pad(image, ((0, max(0, 32 - h)), (0, max(0, 32 - w)), (0, 0)),
                           mode="edge")
        result, _elapse = engine(image, use_cls=False)
        items: list[dict] = []
        for entry in result or []:
            try:
                box, text, score = entry[0], entry[1], entry[2]
            except Exception:  # noqa: BLE001
                continue
            if not text:
                continue
            xs = [float(p[0]) for p in box]
            ys = [float(p[1]) for p in box]
            items.append(
                {
                    "text": str(text),
                    "score": float(score),
                    "x0": min(xs),
                    "x1": max(xs),
                    "y0": min(ys),
                    "y1": max(ys),
                }
            )
        return assemble_lines(items, self.min_score)
