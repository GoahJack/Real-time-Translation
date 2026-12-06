"""End-to-end cloud-safe tests of the presentation and processing lifecycle."""

import threading
import time

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from app import pipeline as module
from app.config import load, set_
from app.ocr.base import OcrResult
from app.pipeline import Pipeline
from app.translate import TranslateError
from app.ui.overlay import Overlay
from demo.fake_api import FakeApi


def cfg():
    c = load()
    set_(c, "capture.region", [0, 0, 400, 200])
    set_(c, "api.api_key_enc", "test-not-real")
    return c


def until(qapp, condition, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        qapp.processEvents()
        if condition():
            return
        QTest.qWait(10)
    assert condition()


def frame(text):
    pic = Image.new("RGB", (440, 112), "white")
    font = ImageFont.truetype("DejaVuSans.ttf", 32)
    ImageDraw.Draw(pic).text((10, 28), text, fill="black", font=font)
    a = np.asarray(pic)
    return np.dstack((a[..., ::-1], np.full(a.shape[:2], 255, dtype=np.uint8)))


def test_capture_and_ocr_end_to_end(qapp, monkeypatch):
    import sys
    import pytest

    if sys.platform == "win32":
        pytest.skip("This Linux cloud fixture uses the installed DejaVu font")
    source = frame("Please check the logs.")

    class Screen:
        def grab(self):
            return source

        def close(self):
            pass

    server = FakeApi(0).start()
    c = cfg()
    set_(c, "api.base_url", server.base_url)
    set_(c, "api.model", "fake-translator")
    set_(c, "capture.interval_ms", 500)
    p = Pipeline(c)
    monkeypatch.setattr(p, "_make_capturer", lambda spec: Screen())
    o = Overlay(p, c)
    o.show()
    try:
        p.start()
        until(qapp, lambda: bool(p.buffer.last_dst()), timeout=20)
        assert "check the logs" in p.buffer.snapshot()[0]["src"].lower()
        assert p._translator.request_count == 1
        QTest.qWait(700)
        assert p._translator.request_count == 1
        assert p.stats["skipped"] >= 1
        assert any(c.target.text() == p.buffer.last_dst() for c in o._cards)
        o.focus_input()
        o.input.setText("帮我看看日志")
        QTest.keyClick(o.input, Qt.Key_Return)
        until(qapp, lambda: bool(o._result_text))
        assert o.btn_copy.isEnabled()
    finally:
        p.stop()
        o.close()
        server.stop()


def test_pause_drops_in_flight_result_and_resumes(qapp, monkeypatch):
    p = Pipeline(cfg())
    entered = threading.Event()
    release = threading.Event()
    source = frame_stub()

    class Screen:
        def grab(self):
            return source

        def close(self):
            pass

    class OCR:
        def recognize(self, frame):
            return OcrResult(["Please check the logs."])

    def translate(*args, **kwargs):
        entered.set()
        release.wait(3)
        return "请查看日志。"

    monkeypatch.setattr(p, "_make_capturer", lambda spec: Screen())
    monkeypatch.setattr(module, "create_engine", lambda *args: (OCR(), "fake OCR"))
    monkeypatch.setattr(p._translator, "translate", translate)
    try:
        p.start()
        until(qapp, entered.is_set)
        p.set_paused(True)
        release.set()
        QTest.qWait(180)
        assert p.buffer.snapshot() == []
        assert p.state == module.STATE_PAUSED
        p.start()
        until(qapp, lambda: p.buffer.last_dst() == "请查看日志。")
    finally:
        release.set()
        p.stop()


def test_failed_translation_does_not_mark_text_done(qapp, monkeypatch):
    p = Pipeline(cfg())
    calls = []
    class Screen:
        def grab(self):
            return frame_stub()

        def close(self):
            pass

    class OCR:
        def recognize(self, frame):
            return OcrResult(["The same line."])

    def translate(*args, **kwargs):
        calls.append(args[0])
        if len(calls) == 1:
            kwargs["on_delta"]("半个")
            raise TranslateError("transient")
        return "同一句话。"
    monkeypatch.setattr(p, "_make_capturer", lambda spec: Screen())
    monkeypatch.setattr(module, "create_engine", lambda *args: (OCR(), "fake OCR"))
    monkeypatch.setattr(p._translator, "translate", translate)
    p._timer.setInterval(500)
    try:
        p.start()
        until(qapp, lambda: p.state == module.STATE_ERROR)
        assert not p.buffer.snapshot()
        until(qapp, lambda: p.buffer.last_dst() == "同一句话。", timeout=6)
        assert calls == ["The same line.", "The same line."]
    finally:
        p.stop()


def frame_stub():
    a = np.full((32, 32, 4), 250, dtype=np.uint8)
    a[3:14, 3:14, :3] = 10
    return a


def test_card_reuses_widget_during_stream_update(qapp):
    p = Pipeline(cfg())
    o = Overlay(p, cfg())
    row = {"src": "<code>", "dst": "一"}
    o._render([row])
    first = o._cards[0]
    o._render([{**row, "dst": "一二"}])
    assert o._cards[0] is first
    assert first.source.text() == "<code>"
    assert first.target.text() == "一二"
    o.close()
    p.stop()


def test_latest_frame_waits_without_canceling_active_translation(qapp, monkeypatch):
    p = Pipeline(cfg())
    started = threading.Event()
    release = threading.Event()
    seen = []

    class OCR:
        def recognize(self, number):
            return OcrResult([f"Statement {number}"])

    def translate(source, direction, *, on_delta, should_cancel):
        seen.append(source)
        if len(seen) == 1:
            started.set()
            release.wait(3)
            assert not should_cancel()
        return f"译文 {source}"

    monkeypatch.setattr(module, "create_engine", lambda *args: (OCR(), "fake OCR"))
    monkeypatch.setattr(p._translator, "translate", translate)
    monkeypatch.setattr(p, "_capture_loop", lambda: p._stop_flag.wait())
    try:
        p.start()
        with p._lock:
            p._offer((p._generation, 1, p._engine_cfg))
        until(qapp, started.is_set)
        with p._lock:
            for number in range(2, 9):
                p._offer((p._generation, number, p._engine_cfg))
        release.set()
        until(qapp, lambda: p.buffer.last_dst() == "译文 Statement 8")
        assert seen == ["Statement 1", "Statement 8"]
    finally:
        release.set()
        p.stop()


def test_preview_reuses_ocr_model_and_reload_releases_old(qapp, monkeypatch):
    import weakref
    calls = []
    p = Pipeline(cfg())

    class OCR:
        def recognize(self, _frame):
            return OcrResult(["Same model."])

    def make(*options):
        if calls:
            assert calls[-1]() is None, "old model must be released before allocating a new one"
        engine = OCR()
        calls.append(weakref.ref(engine))
        return engine, "test"

    monkeypatch.setattr(module, "create_engine", make)
    sample = frame_stub()
    spec = p._engine_cfg
    assert p._recognize(sample, spec) == ["Same model."]
    assert p.ocr_preview(sample) == ["Same model."]
    assert len(calls) == 1
    updated = cfg()
    set_(updated, "ocr.scale", 1.5)
    p.apply_config(updated)
    assert p.ocr_preview(sample) == ["Same model."]
    assert len(calls) == 2
    p.stop()
