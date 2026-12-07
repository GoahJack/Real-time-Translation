"""纯逻辑单测：OCR 行归一化、增量差分、段落缓冲。"""

from __future__ import annotations

from app.textdiff import (
    SegmentBuffer,
    chunk_lines,
    normalize_ocr_lines,
    plan_update,
    split_sentences,
)


# --------------------------------------------------------------------------- #
# 归一化
# --------------------------------------------------------------------------- #
def test_normalize_merges_hard_wrapped_sentences():
    raw = ["I think the", "problem is your Python", "version is too old."]
    assert normalize_ocr_lines(raw) == ["I think the problem is your Python version is too old."]


def test_normalize_keeps_separate_sentences():
    raw = ["Sure, let us debug it.", "What error do you see?"]
    assert normalize_ocr_lines(raw) == [
        "Sure, let us debug it.",
        "What error do you see?",
    ]


def test_normalize_repairs_hyphen_break():
    assert normalize_ocr_lines(["inter-", "national"]) == ["international"]


def test_normalize_merges_cjk_lines():
    assert normalize_ocr_lines(["你好", "世界"]) == ["你好世界"]


def test_normalize_drops_noise_rows():
    raw = ["", "   ", "|", "。", "hello"]
    assert normalize_ocr_lines(raw) == ["hello"]


def test_normalize_collapses_inner_spaces():
    assert normalize_ocr_lines(["  hello    world  "]) == ["hello world"]


# --------------------------------------------------------------------------- #
# 句子切分 / 分块
# --------------------------------------------------------------------------- #
def test_split_sentences_keeps_short_lines():
    lines = ["short line", "another one"]
    assert split_sentences(lines) == lines


def test_split_sentences_breaks_long_line():
    line = "A" * 50 + ". " + "B" * 50 + "."
    out = split_sentences([line], max_len=60)
    assert len(out) == 2
    assert out[0].endswith(".")
    assert out[1].startswith("B")


def test_chunk_lines_respects_max_chars():
    chunks = chunk_lines(["aaa", "bbb", "ccc"], max_chars=5)
    assert chunks == [["aaa"], ["bbb"], ["ccc"]]


def test_chunk_lines_keeps_order():
    chunks = chunk_lines(["a" * 4, "b" * 4, "c" * 4], max_chars=10)
    assert [item for chunk in chunks for item in chunk] == ["a" * 4, "b" * 4, "c" * 4]


# --------------------------------------------------------------------------- #
# plan_update
# --------------------------------------------------------------------------- #
def test_plan_none_when_identical():
    plan = plan_update(["a", "b"], ["a", "b"])
    assert plan.mode == "none"
    assert not plan.needs_translation


def test_plan_reset_when_old_empty():
    plan = plan_update([], ["a"])
    assert plan.mode == "reset"
    assert plan.start == 0
    assert plan.lines == ["a"]


def test_plan_append_when_growing():
    plan = plan_update(["a", "b"], ["a", "b", "c", "d"])
    assert (plan.mode, plan.start, plan.lines) == ("append", 2, ["c", "d"])


def test_plan_tail_when_last_line_changes():
    plan = plan_update(["hello", "wor"], ["hello", "world"])
    assert (plan.mode, plan.start, plan.lines) == ("tail", 1, ["world"])


def test_plan_none_when_text_shrinks():
    plan = plan_update(["a", "b", "c"], ["a"])
    assert plan.mode == "none"


def test_plan_none_for_ocr_jitter():
    old = ["line1", "line2", "line3", "line4"]
    new = ["line1", "line2x", "line3", "line4y"]
    assert plan_update(old, new).mode == "none"


def test_plan_reset_for_whole_new_content():
    plan = plan_update(["aaa", "bbb", "ccc"], ["xxx", "yyy", "zzz"])
    assert plan.mode == "reset"
    assert plan.lines == ["xxx", "yyy", "zzz"]


def test_plan_ignores_empty_lines():
    plan = plan_update(["a"], ["a", "", "b"])
    assert (plan.mode, plan.lines) == ("append", ["b"])


# --------------------------------------------------------------------------- #
# SegmentBuffer
# --------------------------------------------------------------------------- #
def test_buffer_add_and_update():
    buf = SegmentBuffer()
    idx = buf.add(0, ["a", "b"])
    assert idx == 0
    buf.set_dst(idx, "甲")
    buf.append_dst(idx, "乙")
    assert buf.snapshot() == [{"start": 0, "count": 2, "src": "a\nb", "dst": "甲乙"}]
    assert buf.last_dst() == "甲乙"


def test_buffer_truncate_returns_effective_start():
    buf = SegmentBuffer()
    buf.add(0, ["a", "b"])
    buf.add(2, ["c", "d"])
    # 第二段与 line_index=3 相交 -> 删掉，需要从 2 重翻
    assert buf.truncate_at(3) == 2
    assert len(buf) == 1


def test_buffer_truncate_keeps_earlier_segments():
    buf = SegmentBuffer()
    buf.add(0, ["a"])
    buf.add(1, ["b"])
    assert buf.truncate_at(5) == 5
    assert len(buf) == 2


def test_buffer_truncate_into_first_segment():
    buf = SegmentBuffer()
    buf.add(3, ["a", "b", "c"])
    assert buf.truncate_at(4) == 3
    assert buf.is_empty()


def test_buffer_is_empty_and_reset():
    buf = SegmentBuffer()
    assert buf.is_empty()
    buf.add(0, ["a"])
    buf.reset()
    assert buf.is_empty()
    assert buf.last_dst() == ""


def test_buffer_trim_keeps_tail():
    buf = SegmentBuffer(max_rows=3)
    for index in range(5):
        buf.add(index, [f"line{index}"])
    assert len(buf) == 3
    assert buf.rows[-1]["src"] == "line4"


def test_known_lines_detect_cropping_and_changed_wrap_but_preserve_new_content():
    from app.textdiff import known_line_indices

    history = [{"src": "The deployment checklist describes every required verification step.\nConfirm the server is running release 17.\nYes.", "dst": "已完成"}]
    lines = ["checklist describes every", "required verification step.", "Confirm the server is running release 18.", "Yes."]
    assert known_line_indices(lines, history, allow_clipped=True) == {0, 1}
    assert known_line_indices(["deployment checklist describes every required verification step"], history,
                              allow_clipped=True) == {0}
    assert not known_line_indices(["ployment checklist describes every required verification step"], history,
                                 allow_clipped=True)
    assert not known_line_indices(["deployment checklist describes every required verification step"],
                                 [{"src": history[0]["src"], "dst": ""}], allow_clipped=True)


def test_detached_reference_digits_do_not_defeat_known_lines_or_hide_new_values():
    from app.textdiff import known_line_indices, subtitle_key

    old = "The model scored 93.8 in the reasoning tests."
    title = "Reasoning: Example model edges ahead"
    rows = [{"src": title + "\n" + old, "dst": "译文"}]
    assert subtitle_key(old + " 7") == old
    assert subtitle_key(old + " [7]") == old
    assert subtitle_key("The test ran for 7 seconds.") == "The test ran for 7 seconds."
    assert known_line_indices(["10", title, old + " 7"], rows, allow_clipped=True) == {0, 1, 2}
    assert known_line_indices([old + " 7", "The model scored 94.1 in the reasoning tests."],
                              rows, allow_clipped=True) == {0}
