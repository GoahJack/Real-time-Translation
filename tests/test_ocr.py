"""OCR：行拼装、预处理、真实引擎识别合成图片。"""

from __future__ import annotations

import numpy as np
import pytest

from app.ocr.base import OcrResult, assemble_lines, preprocess, to_rgb


def _item(text: str, x0: float, y0: float, x1: float, y1: float, score: float = 0.9):
    return {"text": text, "score": score, "x0": x0, "y0": y0, "x1": x1, "y1": y1}


# --------------------------------------------------------------------------- #
# 行拼装
# --------------------------------------------------------------------------- #
def test_assemble_same_row_joins_left_to_right():
    items = [
        _item("world", 120, 10, 200, 30),
        _item("hello", 10, 12, 100, 32),
    ]
    result = assemble_lines(items)
    assert result.lines == ["hello world"]


def test_assemble_separate_rows():
    items = [
        _item("first", 10, 0, 90, 20),
        _item("second", 10, 60, 100, 80),
    ]
    assert assemble_lines(items).lines == ["first", "second"]


def test_assemble_cjk_without_space():
    items = [_item("你好", 10, 0, 60, 20), _item("世界", 62, 0, 120, 20)]
    assert assemble_lines(items).lines == ["你好世界"]


def test_assemble_hyphen_join():
    items = [_item("inter-", 10, 0, 60, 20), _item("national", 62, 0, 140, 20)]
    assert assemble_lines(items).lines == ["international"]


def test_assemble_filters_low_score():
    items = [_item("keep", 10, 0, 60, 20, 0.9), _item("drop", 10, 60, 60, 80, 0.1)]
    result = assemble_lines(items, min_score=0.5)
    assert result.lines == ["keep"]
    assert result.scores == [0.9]


def test_assemble_empty_input():
    result = assemble_lines([])
    assert isinstance(result, OcrResult)
    assert not result
    assert result.text == ""


# --------------------------------------------------------------------------- #
# 预处理
# --------------------------------------------------------------------------- #
def test_to_rgb_reverses_channels():
    frame = np.zeros((2, 2, 4), dtype=np.uint8)
    frame[:, :, 0] = 30  # B
    frame[:, :, 2] = 200  # R
    rgb = to_rgb(frame)
    assert rgb[0, 0, 0] == 200 and rgb[0, 0, 2] == 30


def test_preprocess_scales_up():
    frame = np.full((50, 100, 4), 128, dtype=np.uint8)
    out = preprocess(frame, scale=2.0)
    assert out.shape == (100, 200, 3)


def test_preprocess_clamps_max_side():
    frame = np.full((100, 2000, 4), 128, dtype=np.uint8)
    out = preprocess(frame, scale=2.0, max_side=3200)
    assert out.shape[1] == 3200


# --------------------------------------------------------------------------- #
# 真实引擎（需要 rapidocr-onnxruntime 与模型文件）
# --------------------------------------------------------------------------- #
EXPECTED = "The module is not installed in this virtual environment."


def _render_text_png(path) -> np.ndarray:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QColor, QFont, QImage, QPainter

    image = QImage(900, 120, QImage.Format_RGB32)
    image.fill(QColor("#ffffff"))
    painter = QPainter(image)
    painter.setPen(QColor("#101010"))
    font = QFont("Segoe UI")
    font.setPixelSize(22)
    painter.setFont(font)
    painter.setRenderHint(QPainter.TextAntialiasing, True)
    painter.drawText(16, 60, EXPECTED)
    painter.end()
    assert image.save(str(path))

    from PIL import Image

    rgb = np.asarray(Image.open(path).convert("RGB"))
    return np.ascontiguousarray(rgb[:, :, ::-1])  # RGB -> BGR，模拟 mss 帧


def test_rapidocr_reads_rendered_text(qapp, tmp_path):
    pytest.importorskip("rapidocr_onnxruntime")
    from app.ocr.rapid import RapidOcrEngine

    bgr = _render_text_png(tmp_path / "ocr_sample.png")
    result = RapidOcrEngine(scale=2.0, min_score=0.3).recognize(bgr)
    text = " ".join(result.lines).lower()
    assert result.lines, "OCR 没有识别出任何行"
    assert "environment" in text or "installed" in text, f"识别结果异常：{result.lines}"


def test_create_engine_prefers_rapidocr():
    pytest.importorskip("rapidocr_onnxruntime")
    from app.ocr import create_engine

    engine, note = create_engine("auto")
    assert engine is not None
    assert engine.name
    assert isinstance(note, str)


def test_create_engine_passes_thread_limit():
    """线程数必须传进引擎：不限制的话 onnxruntime 会吃满所有核心。"""
    pytest.importorskip("rapidocr_onnxruntime")
    from app.ocr import create_engine
    from app.ocr.rapid import RapidOcrEngine

    engine, _note = create_engine("auto", 2.0, 0.5, 3)
    assert isinstance(engine, RapidOcrEngine)
    assert engine.threads == 3

    default_engine, _ = create_engine("auto")
    assert default_engine.threads == 2


def test_default_config_limits_ocr_threads():
    from app.config import DEFAULT_CONFIG, get

    assert int(get(DEFAULT_CONFIG, "ocr.threads", 0)) == 2


def test_preprocess_shrinks_large_input_to_pixel_budget():
    frame = np.zeros((1440, 2560, 4), dtype=np.uint8)
    image = preprocess(frame, scale=2, max_side=1280, max_pixels=790_000)
    height, width = image.shape[:2]
    assert width < frame.shape[1]
    assert max(height, width) <= 1280
    assert height * width <= 790_000
    assert abs(width / height - 16 / 9) < .01


def test_rapidocr_bounded_detector_and_recognizer(monkeypatch):
    import os

    from app.ocr.rapid import RapidOcrEngine

    pytest.importorskip("rapidocr_onnxruntime")
    import rapidocr_onnxruntime

    class Stub:
        def __init__(self, **options):
            self.options = options
            assert options["det_limit_type"] == "max"
            assert options["rec_batch_num"] == 2
            assert options["intra_op_num_threads"] <= min(4, os.cpu_count() or 1)

        def __call__(self, frame, **options):
            assert max(frame.shape[:2]) <= 1280
            assert min(frame.shape[:2]) >= 32
            assert options["use_cls"] is False
            return [], None

    monkeypatch.setattr(rapidocr_onnxruntime, "RapidOCR", Stub)
    engine = RapidOcrEngine(threads=100)
    assert not engine.recognize(np.zeros((12, 2560, 4), dtype=np.uint8))
    assert RapidOcrEngine(threads=0).threads == min(2, os.cpu_count() or 1)
