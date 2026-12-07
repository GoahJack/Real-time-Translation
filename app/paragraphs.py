"""Presentation-sized translation units for terminal OCR.

Only split bilingual output when the same request returns the exact sequence
of paragraph markers. A provider that ignores the protocol still yields one
ordinary subtitle, with no follow-up request.
"""
from __future__ import annotations

import re
from difflib import SequenceMatcher
from itertools import islice

from .textdiff import has_subtitle_context, is_reference_number, subtitle_key

_MAX_CARDS = 24
_ITEM = re.compile(r"^\s*(?:[-*+•·▪]\s+|\d{1,3}[.)、]\s+|#{1,6}\s+|[❯⏺]\s+)")
_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_TAG = re.compile(r"(?m)^[ \t]*\[\[TT:(\d{1,2})\]\][ \t]*\r?$")
_PARTIAL = re.compile(r"(?m)^[ \t]*(?:\[|\[\[|\[\[T|\[\[TT|\[\[TT:\d{0,2}\]?)$")


def source_units(lines: list[str]) -> list[str]:
    """Group visual lines using spacing and explicit list/heading boundaries."""
    groups: list[str] = []
    group: list[str] = []
    fence = ""
    for line in lines:
        for raw in line.split("\n"):
            part = raw.strip()
            match = _FENCE.match(part)
            if fence:
                group.append(raw.rstrip())
                if match and part.rstrip(fence[0]) == "" and len(match[1]) >= len(fence):
                    fence = ""
                continue
            if not part or match or _ITEM.match(part):
                if group:
                    groups.append("\n".join(group).strip())
                    group = []
                if not part:
                    continue
            if match:
                fence = match[1]
            group.append(part)
    if group:
        groups.append("\n".join(group).strip())
    if len(groups) > _MAX_CARDS:
        groups[_MAX_CARDS - 1:] = ["\n\n".join(groups[_MAX_CARDS - 1:])]
    return groups


def marker_payload(units: list[str]) -> str:
    if any(_TAG.search(unit) for unit in units):
        return ""
    return "\n\n".join(f"[[TT:{i}]]\n{unit}" for i, unit in enumerate(units, 1))


def plain_translation(text: str, *, streaming: bool = False) -> str:
    clean = _TAG.sub("", text)
    if streaming:
        clean = _PARTIAL.sub("", clean)
    else:
        clean = re.sub(r"(?:^|\n)[ \t]*\[\[TT:\d{0,2}\]?[ \t]*\Z", "", clean)
    return re.sub(r"\n{3,}", "\n\n", clean).strip()


def pair_translation(units: list[str], text: str) -> tuple[tuple[str, str], ...]:
    matches = list(_TAG.finditer(text))
    if not matches or len(matches) != len(units) or text[:matches[0].start()].strip():
        return ()
    if [int(marker[1]) for marker in matches] != list(range(1, len(units) + 1)):
        return ()
    outputs = [
        text[marker.end(): matches[i+1].start() if i+1 < len(matches) else len(text)].strip()
        for i, marker in enumerate(matches)
    ]
    return tuple(zip(units, outputs)) if all(outputs) else ()


def display_rows(rows: list[dict], *, split: bool, limit: int = 80) -> list[dict]:
    if limit <= 0:
        return []

    def latest_first():
        for row in reversed(rows):
            cards = row.get("cards") if split else None
            if not cards:
                yield row
            else:
                for src, dst in reversed(cards):
                    yield {"src": src, "dst": dst}

    # A captured batch and its later overlap can have different boundaries.
    # Deduplicate the visible cards as well as the OCR lines, with bounded work.
    recent = list(reversed(list(islice(latest_first(), 3 * limit))))
    seen_source = set()
    seen_translation: dict[str, str] = {}
    duplicates = set()
    for i, row in enumerate(recent):
        src = subtitle_key(row.get("src", ""))
        dst = subtitle_key(row.get("dst", ""))
        if not dst:
            continue
        if has_subtitle_context(src) and src in seen_source:
            duplicates.add(i)
            continue
        # OCR can change a letter even when a retranslation produces the
        # same sentence. Require matching numeric facts and close source text.
        previous_src = seen_translation.get(dst)
        if (previous_src and has_subtitle_context(dst) and has_subtitle_context(src)
                and re.findall(r"\d+(?:\.\d+)?", src) == re.findall(r"\d+(?:\.\d+)?", previous_src)
                and SequenceMatcher(None, previous_src, src).ratio() >= 0.94):
            duplicates.add(i)
            continue
        if not row.get("pending"):
            seen_source.add(src)
            seen_translation.setdefault(dst, src)
    for i, row in enumerate(recent):
        if (is_reference_number(row.get("src", "")) and is_reference_number(row.get("dst", ""))
                and ({i+1, i+2} <= duplicates or {i-1, i+1} <= duplicates or {i-2, i-1} <= duplicates)):
            duplicates.add(i)
    return [row for i, row in enumerate(recent) if i not in duplicates][-limit:]
