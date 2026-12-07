"""Pipeline 装配：中文输入框、无 Key / 无区域等分支。"""

from __future__ import annotations

import pytest
from PySide6.QtCore import QEventLoop, QTimer

from app.config import load, set_, set_api_key
from app.pipeline import Pipeline
from demo.fake_api import FakeApi


@pytest.fixture
def fake_api():
    server = FakeApi(0).start()
    yield server
    server.stop()


def _cfg(server: FakeApi | None = None, with_key: bool = True, with_region: bool = True) -> dict:
    cfg = load()
    set_(cfg, "capture.interval_ms", 500)
    if with_region:
        set_(cfg, "capture.region", [0, 0, 200, 120])
    if server is not None:
        set_(cfg, "api.base_url", server.base_url)
        set_(cfg, "api.model", "fake-translator")
    if with_key:
        set_(cfg, "api.api_key_enc", "test-key")  # legacy fixture, no secrets written
    return cfg


def test_submit_input_returns_english(qapp, fake_api):
    pipeline = Pipeline(_cfg(fake_api))
    results: list[tuple[str, str]] = []
    loop = QEventLoop()
    pipeline.input_result.connect(lambda en, err: (results.append((en, err)), loop.quit()))
    pipeline.submit_input("请帮我看看这个报错")
    QTimer.singleShot(15000, loop.quit)
    loop.exec()
    assert results, "没有收到 input_result 信号"
    english, error = results[0]
    assert error == ""
    assert english.strip()


def test_submit_input_without_key_reports_error(qapp):
    pipeline = Pipeline(_cfg(with_key=False))
    results: list[tuple[str, str]] = []
    pipeline.input_result.connect(lambda en, err: results.append((en, err)))
    pipeline.submit_input("你好")
    assert results == [("", "尚未配置 API Key")]


def test_submit_blank_input_is_ignored(qapp):
    pipeline = Pipeline(_cfg(with_key=False))
    results: list[tuple[str, str]] = []
    pipeline.input_result.connect(lambda en, err: results.append((en, err)))
    pipeline.submit_input("   ")
    assert results == []


def test_capture_preview_without_region_raises(qapp):
    from app.capture import CaptureError

    pipeline = Pipeline(_cfg(with_region=False))
    with pytest.raises(CaptureError):
        pipeline.capture_preview()


def test_ping_api_ok_and_not_ok(qapp, fake_api):
    good = Pipeline(_cfg(fake_api))
    ok, message = good.ping_api()
    assert ok, message

    bad = Pipeline(_cfg(fake_api, with_key=False))
    ok, message = bad.ping_api()
    assert not ok
    assert "Key" in message


def test_apply_config_hot_updates_interval(qapp):
    pipeline = Pipeline(_cfg())
    cfg = _cfg()
    set_(cfg, "capture.interval_ms", 1200)
    pipeline.apply_config(cfg)
    assert pipeline._timer.interval() == 1200

def test_window_mode_with_missing_window_reports_clear_error():
    from app.capture import CaptureError

    cfg = _cfg(with_key=True, with_region=False)
    set_(cfg, "capture.mode", "window")
    set_(cfg, "capture.window_title", "NoSuchWindow-TT-xyzq")
    pipe = Pipeline(cfg)
    with pytest.raises(CaptureError, match="定位窗口失败"):
        pipe.capture_preview()
    pipe.deleteLater()


@pytest.mark.parametrize("mode", ["accept", "ignore", "off"])
def test_paragraph_translation_uses_one_stream_and_falls_back(qapp, fake_api, monkeypatch, mode):
    import demo.fake_api as service

    cfg = _cfg(fake_api)
    set_(cfg, "ui.paragraph_cards", mode != "off")
    pipeline = Pipeline(cfg)
    pipeline._paused = False
    source = ["Check the logs.", "\nRun the tests."]
    monkeypatch.setattr(pipeline, "_recognize", lambda *_: source)
    requests = []
    updates = []
    pipeline.rows_updated.connect(updates.append)

    def respond(text):
        requests.append(text)
        if mode == "accept":
            return "[[TT:1]]\n检查日志。\n\n[[TT:2]]\n运行测试。"
        return "先检查日志，再运行测试。"

    monkeypatch.setattr(service, "translate_block", respond)
    try:
        pipeline._process(pipeline._generation, None, pipeline._engine_cfg)
        assert len(requests) == pipeline._translator.request_count == 1
        row = pipeline.buffer.snapshot()[0]
        assert "[[TT:" not in row["dst"]
        assert not any("[[TT:" in row["dst"] for batch in updates for row in batch)
        if mode == "accept":
            assert row["cards"] == (("Check the logs.", "检查日志。"), ("Run the tests.", "运行测试。"))
        else:
            assert "cards" not in row and row["dst"] == "先检查日志，再运行测试。"
        assert ("[[TT:1]]" in requests[0]) == (mode != "off")
    finally:
        pipeline.stop()


def test_viewport_revisit_skips_clipped_history_and_translates_only_unseen_lines(qapp, fake_api, monkeypatch):
    import demo.fake_api as service

    cfg = _cfg(fake_api)
    set_(cfg, "ui.paragraph_cards", False)
    pipeline = Pipeline(cfg)
    pipeline._paused = False
    monkeypatch.setattr(pipeline, "_recognize", lambda lines, *_: lines)
    requests, batches = [], []
    pipeline.rows_updated.connect(batches.append)

    def reply(source):
        requests.append(source)
        return "Translation %s" % len(requests)

    monkeypatch.setattr(service, "translate_block", reply)

    def see(*lines):
        pipeline._process(pipeline._generation, list(lines), pipeline._engine_cfg)

    initial = "The deployment checklist describes every required verification step."
    current = "Finally the summary records reproducible evidence for each fix."
    clipped = "checklist describes every required verification step."
    fresh = "Now run the additional test on Windows 11."
    fresh2 = "Also review the logs from build 152."
    try:
        see(initial)
        see(current)
        before = list(batches)
        see(clipped)  # Mixed-width revisit, already translated as part of initial.
        assert batches == before and pipeline._last_lines == [current]
        assert requests == [initial, current]
        see(clipped, fresh)  # A two-line scroll can otherwise look like a tail revision.
        assert requests == [initial, current, fresh]
        assert pipeline.buffer.rows[0]["start"] == 1
        see(clipped, fresh, fresh2)
        assert requests == [initial, current, fresh, fresh2]
        see("Now run the additional test on Windows 12.")
        assert requests[-1] == "Now run the additional test on Windows 12."
        assert pipeline._translator.request_count == len(requests) == 5
        assert initial in [row["src"] for row in batches[-1]]
    finally:
        pipeline.stop()


def test_replayed_view_with_reference_digits_does_not_call_translation_again(qapp, fake_api, monkeypatch):
    import demo.fake_api as service

    cfg = _cfg(fake_api)
    pipeline = Pipeline(cfg)
    pipeline._paused = False
    monkeypatch.setattr(pipeline, "_recognize", lambda lines, *_: lines)
    requests = []

    def reply(source):
        requests.append(source)
        if "[[TT:1]]" in source:
            return "[[TT:1]]\nReasoning title\n[[TT:2]]\nReasoning score"
        return "Translation"

    monkeypatch.setattr(service, "translate_block", reply)
    title = "# Reasoning: Example model edges ahead"
    score = "The model scored 93.8 in the reasoning tests."
    try:
        pipeline._process(pipeline._generation, [title, "\n" + score], None)
        assert pipeline.buffer.rows[0]["cards"]
        pipeline._process(pipeline._generation, ["10", title, score + " 7"], None)
        assert len(requests) == pipeline._translator.request_count == 1
        assert pipeline._last_lines == [title, "\n" + score]
    finally:
        pipeline.stop()


def test_scrolling_inserts_missing_heading_and_list_items_in_document_order(qapp, fake_api, monkeypatch):
    import re
    import demo.fake_api as service
    from app.ui.overlay import Overlay

    cfg = _cfg(fake_api)
    pipeline = Pipeline(cfg)
    pipeline._paused = False
    overlay = Overlay(pipeline, cfg)
    monkeypatch.setattr(pipeline, "_recognize", lambda lines, *_: lines)
    frames, requests = [], []
    pipeline.rows_updated.connect(frames.append)

    heading = "# Validate the release on Windows"
    first = "1. First inspect current system availability."
    second = "2. Then start the Windows integration tests."
    third = "3. Check the logs for each failed operation."
    last = "4. Record the test evidence in the report."
    other = "Here is an unrelated later reply about spreadsheets."
    text = {heading: "验证 Windows 版本", first: "1. 检查系统状态", second: "2. 启动集成测试",
            third: "3. 检查失败日志", last: "4. 记录测试结果", other: "另一条回复"}

    def respond(source):
        requests.append(source)
        parts = re.split(r"\[\[TT:(\d+)\]\]\n", source)
        if len(parts) == 1:
            return text[source.strip()]
        # Some compatible servers return complete IDs in reverse order.
        return "\n\n".join(f"[[TT:{i}]]\n{text[part.strip()]}"
                           for i, part in reversed(list(zip(parts[1::2], parts[2::2]))))

    monkeypatch.setattr(service, "translate_block", respond)

    def see(*lines):
        pipeline._process(pipeline._generation, list(lines), pipeline._engine_cfg)

    def rendered():
        return [card.target.text() for card in overlay._cards]

    try:
        see(first, "\n" + third, "\n" + last)
        assert rendered() == [text[key] for key in (first, third, last)]
        see(other)
        before = len(frames)
        see(heading, "\n" + first, "\n" + second, "\n" + third)
        assert rendered() == [text[key] for key in (heading, first, second, third, last, other)]
        assert len(frames) == before + 1  # no temporary backfill card out of order
        assert first not in requests[-1] and third not in requests[-1]
        assert pipeline.buffer.last_dst() == text[heading] + "\n\n" + text[second]
        see(first, "\n" + second, "\n" + third, "\n" + last)
        assert rendered() == [text[key] for key in (heading, first, second, third, last, other)]
        assert len(requests) == pipeline._translator.request_count == 3
    finally:
        pipeline.stop()
        overlay.close()
