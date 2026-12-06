"""OCR 引擎工厂：auto 优先 RapidOCR，其次 Windows OCR。"""

from __future__ import annotations

from .base import OcrEngine, OcrResult, preprocess, to_rgb
from .rapid import RapidOcrEngine

__all__ = ["OcrEngine", "OcrResult", "RapidOcrEngine", "create_engine", "preprocess", "to_rgb"]


def create_engine(kind: str = "auto", scale: float = 2.0, min_score: float = 0.5, threads: int = 2):
    """返回 (engine, note)。note 用于 UI 提示。"""
    kind = (kind or "auto").lower()

    if kind in ("auto", "rapidocr", "rapid"):
        try:
            return RapidOcrEngine(scale, min_score, threads), "RapidOCR"
        except Exception as exc:  # noqa: BLE001
            if kind != "auto":
                raise
            note = f"RapidOCR 不可用（{exc}）"

    if kind in ("auto", "windows", "win"):
        try:
            from .windows_ocr import WindowsOcrEngine, available

            if available() or kind != "auto":
                return WindowsOcrEngine(scale, min_score), "Windows OCR"
        except Exception:  # noqa: BLE001
            pass

    raise RuntimeError(
        "没有可用的 OCR 引擎。请安装 rapidocr-onnxruntime："
        "pip install rapidocr-onnxruntime"
    )
