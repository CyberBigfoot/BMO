"""Text-selection geometry.

Pure helpers that turn PyMuPDF word boxes into a text selection: mapping drag
points to positions in reading order, snapping the span to whole words, and
merging the chosen words into per-line rectangles for drawing the selection.
Coordinates follow the same convention as ``page.search_for`` (the space the
canvas maps mouse positions into), so results can be drawn like search hits
and passed to the text-markup annotation helpers unchanged.

Kept free of Qt and of the canvas so the logic is unit-testable headlessly.
"""
from __future__ import annotations

import fitz

# A PyMuPDF word entry: (x0, y0, x1, y1, text, block_no, line_no, word_no).
Word = tuple


def page_words(page: fitz.Page) -> list[Word]:
    """All words on *page* in reading order."""
    try:
        return page.get_text("words", sort=True)
    except Exception:
        return []


def word_at(words: list[Word], p) -> int | None:
    """Index of the word whose box contains *p*, or ``None``."""
    for i, (x0, y0, x1, y1, *_rest) in enumerate(words):
        if x0 <= p.x <= x1 and y0 <= p.y <= y1:
            return i
    return None


def caret_index(words: list[Word], p) -> int:
    """How many words come before *p* — above it, or left of it on its line."""
    count = 0
    for x0, y0, x1, y1, *_rest in words:
        if p.y > y1 or (p.y >= y0 and p.x >= x1):
            count += 1
    return count


def _position(words: list[Word], p) -> tuple[float, int, int]:
    """Order key plus the word range boundary *p* implies.

    Returns ``(sort_key, first_if_start, last_if_end)``: when *p* is inside a
    word that word is included from either end; between words the caret index
    decides which neighbours a drag from/to here selects.
    """
    inside = word_at(words, p)
    if inside is not None:
        return (inside + 0.5, inside, inside)
    caret = caret_index(words, p)
    return (float(caret), caret, caret - 1)


def span(words: list[Word], p0, p1) -> tuple[int, int] | None:
    """Inclusive word-index range selected by dragging *p0* → *p1*.

    Whole-word snapping: dragging from the middle of one word to the middle of
    another selects both in full. Returns ``None`` for an empty selection
    (e.g. a drag entirely in the page margin).
    """
    if not words:
        return None
    a, b = _position(words, p0), _position(words, p1)
    if a[0] > b[0]:
        a, b = b, a
    lo, hi = max(0, a[1]), min(len(words) - 1, b[2])
    if lo > hi:
        return None
    return lo, hi


def line_rects(selected: list[Word]) -> list[fitz.Rect]:
    """Merge *selected* words into one rectangle per text line."""
    rects: list[fitz.Rect] = []
    current_key = None
    for x0, y0, x1, y1, _text, block, line, _word in selected:
        key = (block, line)
        if key == current_key and rects:
            rects[-1] |= fitz.Rect(x0, y0, x1, y1)
        else:
            rects.append(fitz.Rect(x0, y0, x1, y1))
            current_key = key
    return rects


def text_of(selected: list[Word]) -> str:
    """Selected text: words joined by spaces, lines separated by newlines."""
    lines: list[str] = []
    current_key = None
    for *_box, text, block, line, _word in selected:
        key = (block, line)
        if key == current_key and lines:
            lines[-1] += " " + text
        else:
            lines.append(text)
            current_key = key
    return "\n".join(lines)
