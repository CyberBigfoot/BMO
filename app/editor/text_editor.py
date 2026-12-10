"""Text & image insertion onto the current document.

Inserted text is stored as editable FreeText annotations (movable/resizable in
the canvas). Note: rewriting/reflowing *existing* body text in a PDF is not
generally possible without the source; BMO edits inserted elements and supports
redaction + re-insertion for corrections.
"""
from __future__ import annotations

from pathlib import Path

import fitz
from PyQt6.QtGui import QColor

from app.editor import annotation_tools as annot
from app.state.document_state import DocumentState


def insert_textbox(state: DocumentState, page_index: int, rect: fitz.Rect, text: str,
                   *, fontsize: float = 14, color: QColor | None = None,
                   fill: QColor | None = None) -> None:
    state.begin_edit()
    page = state.doc[page_index]
    annot.add_freetext(page, rect, text, fontsize, color or QColor("#1A1F2E"), fill)
    state.mark_modified()


def insert_image(state: DocumentState, page_index: int, rect: fitz.Rect,
                 image_path: str | Path) -> None:
    state.begin_edit()
    page = state.doc[page_index]
    page.insert_image(rect, filename=str(image_path), keep_proportion=True, overlay=True,
                      rotate=page.rotation)   # upright on rotated pages
    state.mark_modified()


def insert_image_from_clipboard(state: DocumentState, page_index: int,
                                rect: fitz.Rect) -> bool:
    """Paste a QImage from the clipboard onto the page. Returns success."""
    import tempfile

    from PyQt6.QtWidgets import QApplication

    clipboard = QApplication.clipboard()
    image = clipboard.image() if clipboard else None
    if image is None or image.isNull():
        return False
    tmp = Path(tempfile.mkstemp(suffix=".png")[1])
    if not image.save(str(tmp), "PNG"):
        return False
    try:
        insert_image(state, page_index, rect, tmp)
    finally:
        tmp.unlink(missing_ok=True)
    return True
