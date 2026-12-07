"""文本归一化与增量差分（纯逻辑，无 IO，可单测）。"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

_SENTENCE_END = set(".!?:;。！？：；…\"'”』）)]}】")
_BULLET_PREFIX = ("-", "*", "•", "·", "▪", ">", "1.", "2.", "3.")


# --------------------------------------------------------------------------- #
# 归一化
# --------------------------------------------------------------------------- #
def normalize_ocr_lines(raw: list[str], break_before: frozenset[int] = frozenset()) -> list[str]:
    """清洗 OCR 原始行：去空白、合并被硬换行切断的句子、修复 - 断词。"""
    cleaned: list[tuple[str, bool]] = []
    boundary = False
    for i, line in enumerate(raw or []):
        boundary = boundary or i in break_before or not str(line).strip()
        text = " ".join(str(line).split())
        if not text:
            continue
        if len(text) == 1 and not text.isalnum():  # 纯噪声（"|" "。" 之类）
            continue
        cleaned.append((text, boundary))
        boundary = False

    merged: list[str] = []
    for text, boundary in cleaned:
        if not merged:
            merged.append(text)
            continue
        if boundary:
            merged.append("\n" + text)
            continue
        prev = merged[-1]
        starts_lower = text[:1].islower()
        starts_cjk = _is_cjk(text[:1])
        prev_open = prev[-1] not in _SENTENCE_END
        prev_hyphen = prev.endswith("-") and len(prev) > 1

        if prev_hyphen and starts_lower:
            merged[-1] = prev[:-1] + text
        elif (
            prev_open
            and starts_lower
            and not text.startswith(_BULLET_PREFIX)
            and len(text) < 140
        ):
            merged[-1] = prev + " " + text
        elif prev_open and starts_cjk and prev[-1] not in _SENTENCE_END and len(text) < 40:
            # 中英混排被切断
            merged[-1] = prev + text
        else:
            merged.append(text)
    return merged


def _is_cjk(ch: str) -> bool:
    return bool(ch) and "\u4e00" <= ch <= "\u9fff"


def split_sentences(lines: list[str], max_len: int = 400) -> list[str]:
    """把长行按句号切开，便于送翻。"""
    out: list[str] = []
    for line in lines:
        if len(line) <= max_len:
            out.append(line)
            continue
        buf = ""
        for ch in line:
            buf += ch
            if ch in ".!?。！？" and len(buf) >= 40:
                out.append(buf.strip())
                buf = ""
        if buf.strip():
            out.append(buf.strip())
    return out


def chunk_lines(lines: list[str], max_chars: int = 1500) -> list[list[str]]:
    """按字符数切块，保持行完整。"""
    chunks: list[list[str]] = []
    current: list[str] = []
    size = 0
    for line in lines:
        if current and size + len(line) + 1 > max_chars:
            chunks.append(current)
            current, size = [], 0
        current.append(line)
        size += len(line) + 1
    if current:
        chunks.append(current)
    return chunks


# --------------------------------------------------------------------------- #
# 增量差分
# --------------------------------------------------------------------------- #
@dataclass
class UpdatePlan:
    """mode: none / append / tail / reset"""

    mode: str
    start: int = 0
    lines: list[str] = field(default_factory=list)

    @property
    def needs_translation(self) -> bool:
        return self.mode != "none" and bool(self.lines)


def plan_update(old: list[str], new: list[str], jitter_ratio: float = 0.9) -> UpdatePlan:
    """比较两次 OCR 的行列表，决定要翻译什么。

    - 只增长 → append
    - 末尾一两行变化（流式输出 / OCR 抖动）→ tail
    - 中间多行变化但整体高度相似 → none（视作噪声，避免重复花钱）
    - 否则 → reset
    """
    new = [ln for ln in (new or []) if ln]
    old = [ln for ln in (old or []) if ln]
    if not new:
        return UpdatePlan("none")
    if not old:
        return UpdatePlan("reset", 0, list(new))

    lim = min(len(old), len(new))
    k = 0
    while k < lim and old[k] == new[k]:
        k += 1

    if k == len(new) and len(old) == len(new):
        return UpdatePlan("none")
    if k == len(old):
        return UpdatePlan("append", k, list(new[k:]))
    if k == len(new):
        return UpdatePlan("none")  # 文本变短：保留已有译文

    changed_new = new[k:]
    if len(changed_new) <= 2:
        if k == 0:
            # One or two visible lines are common when a window scrolls. A
            # completely unrelated short viewport isn't an edit of the tail.
            a, b = old[0].strip(), new[0].strip()
            if not (b.startswith(a) or a.startswith(b) or
                    difflib.SequenceMatcher(None, a, b, autojunk=False).ratio() >= 0.68):
                return UpdatePlan("reset", 0, list(new))
        return UpdatePlan("tail", k, list(changed_new))

    ratio = difflib.SequenceMatcher(
        None, "\n".join(old[k:]), "\n".join(changed_new), autojunk=False
    ).ratio()
    if ratio >= jitter_ratio:
        return UpdatePlan("none")
    return UpdatePlan("reset", 0, list(new))


_DETACHED_REF = re.compile(r"(?<=[.!?。！？])[ \t]+(?:[1-9][0-9]?|\[[1-9][0-9]?\])(?=[ \t]*$)", re.M)
_SUPERSCRIPT_REF = re.compile(r"(?<=[.!?。！？])[ \t]*[¹²³⁴⁵⁶⁷⁸⁹⁰]{1,2}(?=[ \t]*$)", re.M)
_BARE_REF = re.compile(r"[1-9][0-9]?|\[[1-9][0-9]?\]")


def subtitle_key(text: str) -> str:
    """Comparison only: ignore layout and citation-like marks after a sentence.

    Keep versions, prices, decimal scores, and list numbers in the text.
    Never rewrite the text sent to the user or the stored translation.
    """
    return " ".join(_SUPERSCRIPT_REF.sub("", _DETACHED_REF.sub("", text)).split())


def is_reference_number(text: str) -> bool:
    return bool(_BARE_REF.fullmatch(text.strip()))


def has_subtitle_context(text: str) -> bool:
    words = re.findall(r"\w+", text)
    return ((len(words) >= 4 and len(text) >= 18)
            or sum("\u4e00" <= char <= "\u9fff" for char in text) >= 9)


def _word_char(char: str) -> bool:
    return (char.isalnum() and not "\u4e00" <= char <= "\u9fff") or char == "_"


def _contains_fragment(original: str, fragment: str) -> bool:
    at = original.find(fragment)
    while at >= 0:
        end = at + len(fragment)
        if (at == 0 or not (_word_char(original[at - 1]) and _word_char(fragment[0]))) and (
            end == len(original) or not (_word_char(original[end]) and _word_char(fragment[-1]))
        ):
            return True
        at = original.find(fragment, at + 1)
    return False


def known_line_indices(lines: list[str], rows: list[dict], *, allow_clipped: bool) -> set[int]:
    """Conservatively identify OCR lines already represented in readable subtitles.

    Overlapping screens or changed wraps need not generate another request.
    Short acknowledgements on their own aren't evidence of repeated context.
    """
    originals = set()
    exact_lines = set()
    for row in rows[-96:]:
        if not row.get("dst") or not row.get("src"):
            continue
        src = row["src"]
        originals.add(subtitle_key(src))
        exact_lines.update(subtitle_key(line) for line in src.splitlines() if line.strip())
        # Aligned cards give us exact boundaries that don't depend on how
        # many paragraphs happened to enter the same OCR batch.
        exact_lines.update(subtitle_key(pair[0]) for pair in row.get("cards", ()))
    if not originals:
        return set()
    canonical = [subtitle_key(line) for line in lines]
    covered = set()
    for i, line in enumerate(canonical):
        if not line or i in covered:
            continue
        if has_subtitle_context(line) and (line in exact_lines or (
            allow_clipped and any(_contains_fragment(src, line) for src in originals)
        )):
            covered.add(i)
        elif allow_clipped:
            # A run of small wrapped lines can collectively be unambiguous.
            for end in range(min(len(canonical), i + 4), i + 1, -1):
                piece = " ".join(canonical[i:end])
                if has_subtitle_context(piece) and any(_contains_fragment(src, piece) for src in originals):
                    covered.update(range(i, end))
                    break
    # A small number is only treated as a detached citation when bracketed
    # by confirmed repeated lines, or next to a repeated run at the crop edge.
    for i, line in enumerate(canonical):
        if is_reference_number(line) and (
            {i-1, i+1} <= covered
            or (i == 0 and {1, 2} <= covered)
            or (i == len(canonical)-1 and {i-2, i-1} <= covered)
        ):
            covered.add(i)
    return covered


# --------------------------------------------------------------------------- #
# 译文段落缓冲区：一段 = 一次增量翻译（可能包含多行原文）
# --------------------------------------------------------------------------- #
class SegmentBuffer:
    """每段记录：覆盖的原文行区间 [start, start+count)、原文、译文。

    UI 直接按顺序渲染这段列表；翻译流式回来时原地更新最后一段。
    """

    def __init__(self, max_rows: int = 200) -> None:
        self.rows: list[dict] = []
        self.max_rows = max_rows

    def __len__(self) -> int:
        return len(self.rows)

    def reset(self) -> None:
        self.rows = []

    def truncate_at(self, line_index: int) -> int:
        """删掉与 line_index 相交及之后的段落，返回实际需要重翻的行号。"""
        effective = int(line_index)
        keep: list[dict] = []
        for row in self.rows:
            start, count = row["start"], row["count"]
            if start + count <= line_index:
                keep.append(row)
            else:
                effective = min(effective, start)
        self.rows = keep
        return effective

    def add(self, start: int, lines: list[str], *, count: int | None = None) -> int:
        self.rows.append(
            {"start": int(start), "count": len(lines) if count is None else count,
             "src": "\n".join(lines), "dst": ""}
        )
        self._trim()
        return len(self.rows) - 1

    def set_dst(self, index: int, text: str, *, cards=()) -> None:
        if 0 <= index < len(self.rows):
            self.rows[index]["dst"] = text
            if cards:
                self.rows[index]["cards"] = cards

    def append_dst(self, index: int, delta: str) -> None:
        if 0 <= index < len(self.rows):
            self.rows[index]["dst"] += delta

    def is_empty(self) -> bool:
        return not self.rows

    def last_dst(self) -> str:
        for row in reversed(self.rows):
            if row.get("dst"):
                return row["dst"]
        return ""

    def snapshot(self) -> list[dict]:
        return [dict(r) for r in self.rows]

    def _trim(self) -> None:
        if len(self.rows) > self.max_rows:
            self.rows = self.rows[-self.max_rows:]
