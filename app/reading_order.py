"""Recover document order from overlapping OCR viewports, without an API call."""
from __future__ import annotations

from bisect import bisect_left, bisect_right
from fractions import Fraction

from .textdiff import _contains_fragment, has_subtitle_context, subtitle_key

_MAX_ANCHORS = 1024


def viewport_order(lines: list[str], rows: list[dict]) -> list[Fraction]:
    """Place fresh lines between unique, sequential anchors in the visible source.

    Capture offsets reset on scroll, so they cannot be used as document offsets.
    If the screen has no trustworthy overlap, keep observation order instead of
    guessing from topics, headings or numbers that can repeat in separate replies.
    """
    exact: dict[str, set[Fraction]] = {}
    occupied: set[Fraction] = set()
    for row in reversed(rows):
        positions = row.get("line_order", ())
        if not positions:
            continue
        # Keep the most recently observed source when the history is very long.
        for text, pos in zip(row["ocr_lines"], positions):
            occupied.add(pos)
            key = subtitle_key(text)
            if has_subtitle_context(key):
                exact.setdefault(key, set()).add(pos)
        if len(occupied) >= _MAX_ANCHORS:
            break

    anchors: list[tuple[int, Fraction]] = []
    for i, line in enumerate(lines):
        key = subtitle_key(line)
        if not has_subtitle_context(key):
            continue
        matches = exact.get(key)
        if matches is None:
            # A scroll crop can expose only part of a line; require a unique
            # containing line, and preserve word boundaries and numeric facts.
            matches = set()
            for original, positions in exact.items():
                if _contains_fragment(original, key):
                    matches.update(positions)
                    if len(matches) > 1:
                        break
        if len(matches) == 1:
            anchors.append((i, next(iter(matches))))

    taken = sorted(occupied)
    last = taken[-1] if taken else Fraction(0)
    if not anchors or any(a >= b for (_, a), (_, b) in zip(anchors, anchors[1:])):
        return [last + i for i in range(1, len(lines) + 1)]

    result = [Fraction(0)] * len(lines)
    for i, pos in anchors:
        result[i] = pos
    # Preserve the existing order of text outside the viewport. Insert into
    # the nearest free gap, preferring the preceding anchor when both exist.
    for (start, left), (end, right) in zip(
        [(-1, None), *anchors], [*anchors, (len(lines), None)]
    ):
        count = end - start - 1
        if not count:
            continue
        if left is None:
            j = bisect_left(taken, right)
            low, high = (taken[j-1] if j else right - 1), right
        else:
            j = bisect_right(taken, left)
            low, high = left, (taken[j] if j < len(taken) else left + count + 1)
        step = (high - low) / (count + 1)
        result[start+1:end] = [low + step*i for i in range(1, count + 1)]
    return result
