from app.ocr.base import assemble_lines
from app.paragraphs import display_rows, marker_payload, pair_translation, plain_translation, source_units
from app.textdiff import normalize_ocr_lines


def test_ocr_line_spacing_is_preserved_without_splitting_wrapping():
    lines = ["This is a", "wrapped sentence.", "This is another paragraph."]
    items = [
        dict(text=text, score=.99, x0=10, x1=150, y0=y, y1=y+12)
        for text, y in zip(lines, (10, 28, 61))
    ]
    result = assemble_lines(items)
    assert result.break_before == {2}
    assert source_units(normalize_ocr_lines(result.lines, result.break_before)) == [
        "This is a wrapped sentence.", "This is another paragraph.",
    ]


def test_source_units_split_lists_but_not_lines_inside_fenced_code():
    lines = ["The plan:", "1. Inspect the logs.", "2. Run the tests.",
             "```python", "if ready:", "    run()", "- still code", "```"]
    assert source_units(lines) == [
        "The plan:", "1. Inspect the logs.", "2. Run the tests.",
        "```python\nif ready:\n    run()\n- still code\n```",
    ]


def test_alignment_requires_exactly_one_nonempty_translation_per_marker():
    source = ["First", "Second"]
    assert marker_payload(source) == "[[TT:1]]\nFirst\n\n[[TT:2]]\nSecond"
    assert pair_translation(source, "[[TT:1]]\n第一\n[[TT:2]]\n第二") == (("First", "第一"), ("Second", "第二"))
    reversed_reply = "[[TT:2]]\n第二\n[[TT:1]]\n第一"
    assert pair_translation(source, reversed_reply) == (("First", "第一"), ("Second", "第二"))
    assert plain_translation(reversed_reply, streaming=True) == ""
    for invalid in ("只有整段", "[[TT:1]]\n第一", "[[TT:1]]\n第一\n[[TT:1]]\n重复",
                    "[[TT:1]]\n第一\n[[TT:2]]", "前言\n[[TT:1]]\n第一\n[[TT:2]]\n第二"):
        assert not pair_translation(source, invalid)
    assert plain_translation("[[TT:1]]\n第一\n[[TT:") == "第一"
    assert not marker_payload(["First", "[[TT:3]]\nSecond"])
    assert plain_translation("[[TT:1]]\n第一\n[[TT:", streaming=True) == "第一"


def test_render_limit_is_bounded_and_unsplit_batch_is_unchanged():
    row = {"src": "原文批次", "dst": "译文批次", "cards": tuple((str(i), str(i)) for i in range(100))}
    assert display_rows([row], split=True, limit=5)[0]["src"] == "95"
    assert len(display_rows([row], split=True)) == 80
    assert display_rows([row], split=False) == [row]


def test_display_deduplicates_replayed_cards_across_changed_batches_and_keeps_real_scores():
    section = ("Reasoning: Example model edges ahead", "推理能力：示例模型略占优势")
    sentence = ("The example model currently leads complex reasoning tests.", "示例模型目前在复杂推理测试中领先。")
    metric = ("The model scored 93.8 in the reasoning tests.", "该模型在推理测试中得分为 93.8。")
    price = ("The cost window now includes multiple models.", "价格区间现在包含多个模型。")
    later = ("The model scored 94.1 in the reasoning tests.", "该模型在推理测试中得分为 94.1。")
    old = {"src": "first OCR batch", "dst": "first batch", "cards": (section, sentence, metric, price)}
    scrolled = {"src": "another OCR batch", "dst": "next batch", "cards": (
        ("10", "10"), section, sentence, (metric[0] + " 7", metric[1] + " 7"), later,
    )}
    rendered = display_rows([old, scrolled], split=True)
    assert [(row["src"], row["dst"]) for row in rendered] == [section, sentence, metric, price, later]
    assert display_rows([{"src": "10", "dst": "10"}], split=True) == [{"src": "10", "dst": "10"}]
