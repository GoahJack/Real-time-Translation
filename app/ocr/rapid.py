"""RapidOCR（onnxruntime，离线，中英混排）后端。"""

from __future__ import annotations

import numpy as np

from .base import OcrEngine, OcrResult, assemble_lines, preprocess


class RapidOcrEngine(OcrEngine):
    name = "rapidocr"

    def __init__(self, scale: float = 2.0, min_score: float = 0.5, threads: int = 2) -> None:
        self.scale = float(scale)
        self.min_score = float(min_score)
        self.threads = max(0, int(threads))
        self._engine = None

    def _ensure(self):
        if self._engine is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
            except ImportError as exc:  # pragma: no cover
                raise RuntimeError(
                    "未安装 rapidocr-onnxruntime，请运行：pip install rapidocr-onnxruntime"
                ) from exc
            kwargs = {}
            if self.threads > 0:
                # 关键：不限制的话 onnxruntime 会开满核心，既慢又吃满 CPU
                kwargs["intra_op_num_threads"] = self.threads
                kwargs["inter_op_num_threads"] = 1
            self._engine = RapidOCR(**kwargs)
        return self._engine

    def recognize(self, frame_bgra: np.ndarray) -> OcrResult:
        engine = self._ensure()
        image = preprocess(frame_bgra, self.scale)
        result, _elapse = engine(image)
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
