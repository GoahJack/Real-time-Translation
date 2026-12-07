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
    for invalid in ("只有整段", "[[TT:1]]\n第一", "[[TT:2]]\n第二\n[[TT:1]]\n第一",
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
