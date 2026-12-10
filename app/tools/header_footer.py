"""Header & footer tool with left/center/right slots and template variables."""
from __future__ import annotations

import fitz
from PyQt6.QtGui import QColor

from app.state.document_state import DocumentState
from app.tools._util import font_name, rgb, substitute

SLOTS = (
    "header_left", "header_center", "header_right",
    "footer_left", "footer_center", "footer_right",
)


def add_header_footer(
    state: DocumentState,
    segments: dict[str, str],
    *,
    fontsize: float = 10,
    color: QColor | tuple = (0.1, 0.1, 0.1),
    font: str = "Helvetica",
    margin: float = 36,
    preview_only: bool = False,
    page_index: int | None = None,
) -> None:
    """Draw header/footer text. When *preview_only* is set, draw without
    snapshotting undo (used for the live dialog preview on a temp copy)."""
    fn = font_name(font)
    col = rgb(color)
    total = state.page_count
    filename = state.display_name
    pages = [page_index] if page_index is not None else range(total)

    # The box must be tall enough for one line or insert_textbox draws nothing
    # and silently returns a negative value. fontsize * 1.6 is too short.
    box_h = fontsize * 2.0
    if not preview_only:
        state.begin_edit()
    for i in pages:
        page = state.doc[i]
        rect = page.rect
        for slot in SLOTS:
            template = segments.get(slot, "").strip()
            if not template:
                continue
            text = substitute(template, i, total, filename)
            is_header = slot.startswith("header")
            align = _align(slot)
            if is_header:
                top = max(0.0, margin - fontsize)
            else:
                # Anchor near the bottom margin, but never run off the page.
                top = min(rect.height - margin, rect.height - box_h)
            box = fitz.Rect(margin, top, rect.width - margin, top + box_h)
            page.insert_textbox(box * page.derotation_matrix, text, rotate=page.rotation,
                                fontsize=fontsize, fontname=fn,
                                color=col, align=align)
    if not preview_only:
        state.mark_modified()


def _align(slot: str) -> int:
    if slot.endswith("left"):
        return fitz.TEXT_ALIGN_LEFT
    if slot.endswith("right"):
        return fitz.TEXT_ALIGN_RIGHT
    return fitz.TEXT_ALIGN_CENTER
