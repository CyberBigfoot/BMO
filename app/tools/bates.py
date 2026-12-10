"""Bates numbering — sequential legal-style page identifiers."""
from __future__ import annotations

import fitz
from PyQt6.QtGui import QColor

from app.state.document_state import DocumentState
from app.tools._util import font_name, rgb

# (x-anchor, y-anchor) factors used to place the label within the page margin.
_POSITIONS = {
    "bottom_right": (1.0, 1.0),
    "bottom_left": (0.0, 1.0),
    "bottom_center": (0.5, 1.0),
    "top_right": (1.0, 0.0),
    "top_left": (0.0, 0.0),
    "top_center": (0.5, 0.0),
}


def add_bates(
    state: DocumentState,
    *,
    prefix: str = "",
    suffix: str = "",
    start: int = 1,
    digits: int = 6,
    position: str = "bottom_right",
    fontsize: float = 9,
    color: QColor | tuple = (0.1, 0.1, 0.1),
    font: str = "Helvetica",
    margin: float = 24,
) -> str:
    """Stamp sequential numbers; returns a human description of the range."""
    fn = font_name(font)
    col = rgb(color)
    ax, ay = _POSITIONS.get(position, _POSITIONS["bottom_right"])
    state.begin_edit()
    last = start
    for i, page in enumerate(state.doc):
        number = start + i
        last = number
        label = f"{prefix}{number:0{max(1, digits)}d}{suffix}"
        rect = page.rect
        box_w = max(140, fontsize * len(label))
        # Box must clear one line of text or insert_textbox renders nothing.
        box_h = fontsize * 2.0
        x = rect.x0 + margin + ax * (rect.width - 2 * margin - box_w)
        y = rect.y0 + margin + ay * (rect.height - 2 * margin - box_h)
        box = fitz.Rect(x, y, x + box_w, y + box_h)
        align = fitz.TEXT_ALIGN_RIGHT if ax == 1.0 else (
            fitz.TEXT_ALIGN_CENTER if ax == 0.5 else fitz.TEXT_ALIGN_LEFT)
        page.insert_textbox(box * page.derotation_matrix, label, rotate=page.rotation,
                            fontsize=fontsize, fontname=fn, color=col, align=align)
    state.mark_modified()
    first = f"{prefix}{start:0{max(1, digits)}d}{suffix}"
    lastl = f"{prefix}{last:0{max(1, digits)}d}{suffix}"
    return f"{first} – {lastl}"
