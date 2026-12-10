"""Map text/regex matches back to the rectangles they occupy on a page.

This is the one correct implementation, shared by search and by redaction.
Redaction previously had its own, which called ``page.search_for(token)`` once
per *match* rather than once per distinct token and extended the result with
every hit each time — so a term appearing three times on a line produced five
marks, and a name appearing 200 times produced tens of thousands. It also
reported that inflated number back to the user as the match count.

The ordinal bookkeeping below is what makes it correct: each distinct token is
located once, and successive matches of that token consume successive rects.

``rect=None`` matters. ``page.search_for`` cannot locate text that is
line-wrapped, hyphenated, or split across spans, so a pattern can match the
extracted text with no rectangle to draw on. Those matches are returned with
``rect=None`` rather than dropped: for search they are merely unnavigable, but
for redaction a silently discarded match is content the user believes was
removed and wasn't.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

import fitz

SNIPPET_CONTEXT = 52


@dataclass(frozen=True)
class Match:
    page: int                      # zero-based
    rect: fitz.Rect | None         # None when the text couldn't be located
    text: str                      # the matched text itself
    snippet: str                   # bounded single-line context

    @property
    def locatable(self) -> bool:
        return self.rect is not None


def compact(text: str) -> str:
    return " ".join(text.split())


def snippet(text: str, start: int, end: int) -> str:
    """A single-line, bounded bit of context around a match."""
    left = max(0, start - SNIPPET_CONTEXT)
    right = min(len(text), end + SNIPPET_CONTEXT)
    prefix = compact(text[left:start])
    body = compact(text[start:end])
    suffix = compact(text[end:right])
    beginning = "…" if left else ""
    ending = "…" if right < len(text) else ""
    return f"{beginning}{prefix} {body} {suffix}{ending}".strip()


def rect_matches_case(page: fitz.Page, rect: fitz.Rect, needle: str) -> bool:
    """Filter PyMuPDF's ASCII case-insensitive results when case matters."""
    return compact(page.get_textbox(rect)) == compact(needle)


def find_matches(
    page: fitz.Page,
    page_number: int,
    needle: str | re.Pattern[str],
    *,
    case_sensitive: bool = False,
    interrupted: Callable[[], bool] | None = None,
    text: str | None = None,
) -> list[Match]:
    """Locate every occurrence of *needle* (literal string or compiled regex)."""
    if text is None:
        text = page.get_text("text")
    stop = interrupted or (lambda: False)
    out: list[Match] = []

    if isinstance(needle, re.Pattern):
        pattern = needle
    else:
        if not needle:
            return out
        flags = 0 if case_sensitive else re.IGNORECASE
        pattern = re.compile(re.escape(needle), flags)

    # Locate each distinct token once; successive matches consume successive
    # rects so repeated terms line up with their own occurrence.
    candidates: dict[str, list[fitz.Rect]] = {}
    used: dict[str, int] = {}

    for match in pattern.finditer(text):
        if stop():
            return out
        token = match.group(0)
        if not token.strip():
            continue
        if token not in candidates:
            rects = page.search_for(token)
            if case_sensitive:
                rects = [r for r in rects if rect_matches_case(page, r, token)]
            candidates[token] = rects
            used[token] = 0
        position = used[token]
        rects = candidates[token]
        # Past the end means search_for found fewer rects than the text had
        # occurrences (wrapped or split text) — keep it, flagged as unlocatable.
        rect = rects[position] if position < len(rects) else None
        used[token] += 1
        out.append(Match(page_number, rect, token,
                         snippet(text, match.start(), match.end())))
    return out


def find_in_document(
    doc: fitz.Document,
    needle: str | re.Pattern[str],
    *,
    case_sensitive: bool = False,
    pages: tuple[int, ...] | None = None,
    interrupted: Callable[[], bool] | None = None,
    progress: Callable[[int, int], bool] | None = None,
) -> list[Match]:
    """Run :func:`find_matches` across a document."""
    indices = pages if pages is not None else tuple(range(doc.page_count))
    stop = interrupted or (lambda: False)
    out: list[Match] = []
    for done, page_number in enumerate(indices):
        if stop():
            break
        # Bind the page to a name: iterating annots/rects off a temporary page
        # lets PyMuPDF garbage-collect it mid-use and crash.
        page = doc[page_number]
        out.extend(find_matches(page, page_number, needle,
                                case_sensitive=case_sensitive, interrupted=stop))
        if progress is not None and progress(done + 1, len(indices)):
            break
    return out
