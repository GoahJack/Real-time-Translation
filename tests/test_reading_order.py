from fractions import Fraction

from app.reading_order import viewport_order

A = "One paragraph that describes the approach."
B = "Another paragraph with an exact benchmark."
C = "One later reply in a different discussion."
FRESH = "This sentence was not captured before."


def _history(*lines):
    return [{"ocr_lines": lines, "line_order": tuple(map(Fraction, range(1, len(lines) + 1)))}]


def test_clipped_anchor_uses_original_document_position():
    ranks = viewport_order([FRESH, "paragraph that describes the approach.", B], _history(A, B, C))
    assert ranks[0] < ranks[1] == 1 < ranks[2] == 2


def test_new_line_between_anchors_uses_the_gap():
    ranks = viewport_order([A, FRESH, B], _history(A, B, C))
    assert ranks[0] == 1 < ranks[1] < ranks[2] == 2


def test_no_reordering_if_overlap_is_ambiguous_or_conflicting():
    assert viewport_order([FRESH, A], _history(A, B, A)) == [4, 5]
    assert viewport_order([B, FRESH, A], _history(A, B, C)) == [4, 5, 6]
    assert viewport_order([FRESH], _history(A, B, C)) == [4]
