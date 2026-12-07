"""OCR 引擎公共接口与预处理。"""

from __future__ import annotations

from dataclasses import dataclass, field
from statistics import median

import numpy as np


@dataclass
class OcrResult:
    lines: list[str] = field(default_factory=list)
    scores: list[float] = field(default_factory=list)
    raw: list[tuple] = field(default_factory=list)
    break_before: frozenset[int] = field(default_factory=frozenset)

    @property
    def text(self) -> str:
        return "\n".join(self.lines)

    def __bool__(self) -> bool:
        return bool(self.lines)


class OcrEngine:
    name = "base"

    def recognize(self, frame_bgra: np.ndarray) -> OcrResult:  # pragma: no cover
        raise NotImplementedError


def to_rgb(frame_bgra: np.ndarray) -> np.ndarray:
    """mss 的 BGRA/BGR → RGB。"""
    if frame_bgra.ndim == 3 and frame_bgra.shape[2] >= 3:
        return np.ascontiguousarray(frame_bgra[:, :, 2::-1])
    if frame_bgra.ndim == 2:
        return np.stack([frame_bgra] * 3, axis=-1)
    raise ValueError(f"unsupported frame shape: {frame_bgra.shape}")


def preprocess(
    frame_bgra: np.ndarray,
    scale: float = 2.0,
    enhance: bool = True,
    max_side: int = 3200,
    max_pixels: int | None = None,
) -> np.ndarray:
    """灰度化 + 放大 + 对比度增强。

    小字号屏幕文字直接送 OCR 识别率很低，放大 2 倍是准确率的关键。
    """
    from PIL import Image, ImageOps

    rgb = to_rgb(frame_bgra)
    img = Image.fromarray(rgb)
    width, height = img.size
    factor = max(1.0, float(scale or 1.0))
    factor = min(factor, max_side / float(max(width, height)))
    if max_pixels is not None:
        factor = min(factor, (max_pixels / (width * height)) ** 0.5)
    if abs(factor - 1) > 0.01:
        img = img.resize((max(1, int(width * factor)), max(1, int(height * factor))),
                         Image.Resampling.LANCZOS)
    if enhance:
        img = ImageOps.autocontrast(img.convert("L"), cutoff=1).convert("RGB")
    return np.asarray(img)


# --------------------------------------------------------------------------- #
# 行拼装：把检测框按视觉行合并
# --------------------------------------------------------------------------- #
def _join_text(left: str, right: str) -> str:
    if not left:
        return right
    if not right:
        return left
    if left.endswith("-") and len(left) > 1:
        return left[:-1] + right
    if _cjk(left[-1]) and _cjk(right[0]):
        return left + right
    return left + " " + right


def _cjk(ch: str) -> bool:
    return bool(ch) and "\u3000" <= ch <= "\u9fff"


def assemble_lines(items: list[dict], min_score: float = 0.5) -> OcrResult:
    """items: [{text, score, x0, y0, x1, y1}]"""
    kept = [it for it in items if it["text"] and it["score"] >= min_score]
    if not kept:
        return OcrResult()
    kept.sort(key=lambda it: ((it["y0"] + it["y1"]) / 2, it["x0"]))

    rows: list[list[dict]] = []
    for item in kept:
        cy = (item["y0"] + item["y1"]) / 2
        height = max(1.0, item["y1"] - item["y0"])
        placed = False
        for row in rows:
            row_cy = sum((r["y0"] + r["y1"]) / 2 for r in row) / len(row)
            row_h = max(max(1.0, r["y1"] - r["y0"]) for r in row)
            if abs(cy - row_cy) <= max(8.0, 0.6 * max(height, row_h)):
                row.append(item)
                placed = True
                break
        if not placed:
            rows.append([item])

    rows.sort(key=lambda row: sum((r["y0"] + r["y1"]) / 2 for r in row) / len(row))
    lines: list[str] = []
    scores: list[float] = []
    centers, heights = [], []
    for row in rows:
        row.sort(key=lambda it: it["x0"])
        text = ""
        for item in row:
            text = _join_text(text, item["text"].strip())
        if text.strip():
            lines.append(text.strip())
            scores.append(min(item["score"] for item in row))
            top = min(item["y0"] for item in row)
            bottom = max(item["y1"] for item in row)
            centers.append((top + bottom) / 2)
            heights.append(max(1.0, bottom - top))
    gaps = [b - a for a, b in zip(centers, centers[1:])]
    typical_height = median(heights) if heights else 1.0
    normal_steps = [g for g in gaps if g <= 1.8 * typical_height]
    threshold = max(1.9 * typical_height, 1.45 * median(normal_steps)) if normal_steps else 2.3 * typical_height
    # If every gap is similar and no ordinary line spacing is observable,
    # don't interpret uniformly loose line spacing as a string of paragraphs.
    breaks = frozenset(
        i for i, gap in enumerate(gaps, 1)
        if gap >= threshold and (normal_steps or len(gaps) == 1 or gap >= 1.45 * min(gaps))
    )
    return OcrResult(lines=lines, scores=scores, raw=[(i["text"], i["score"]) for i in kept],
                     break_before=breaks)
