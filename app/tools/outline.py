"""Outline (table of contents) editing — read, repair, and write ``doc.set_toc``.

The UI edits the outline as the simple ``[level, title, 1-based page]`` list
that :meth:`Document.get_toc` returns. Writing goes through :func:`normalize`
first because ``set_toc`` raises on hierarchy jumps (a level-3 entry directly
under a level-1) and out-of-range pages.

Known v1 limitation: round-tripping the *simple* TOC drops per-entry zoom/XYZ
destinations — edited outlines land at the top of the target page.
"""
from __future__ import annotations

from app.state.document_state import DocumentState


def get_entries(state: DocumentState) -> list:
    """The document outline as ``[[level, title, 1-based page], ...]``."""
    try:
        return state.doc.get_toc(simple=True)
    except Exception:
        return []


def normalize(toc: list, page_count: int) -> list:
    """Repair a TOC so ``set_toc`` accepts it: first entry at level 1, no
    level increasing by more than 1, pages clamped to the document, and no
    empty titles."""
    out: list = []
    prev_level = 0
    for entry in toc:
        level, title, page = int(entry[0]), entry[1], int(entry[2])
        title = (str(title) or "").strip() or "(untitled)"
        page = max(1, min(page, max(1, page_count)))
        level = 1 if prev_level == 0 else max(1, min(level, prev_level + 1))
        out.append([level, title, page])
        prev_level = level
    return out


def set_entries(state: DocumentState, toc: list) -> None:
    """Replace the document outline (one undoable operation)."""
    state.begin_edit()
    state.doc.set_toc(normalize(toc, state.page_count))
    state.mark_modified()
