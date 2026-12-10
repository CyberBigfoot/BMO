"""Crop tool — applies a crop box to the current page or the whole document."""
from __future__ import annotations

import fitz

from app.state.document_state import DocumentState


def set_crop(state: DocumentState, rect: fitz.Rect, *, all_pages: bool,
             page_index: int) -> None:
    targets = range(state.page_count) if all_pages else [page_index]
    state.begin_edit()
    for i in targets:
        page = state.doc[i]
        clamped = fitz.Rect(rect) & page.mediabox
        if clamped.is_empty or clamped.width < 5 or clamped.height < 5:
            continue
        page.set_cropbox(clamped)
    state.mark_modified()


def reset_crop(state: DocumentState, *, all_pages: bool, page_index: int) -> None:
    targets = range(state.page_count) if all_pages else [page_index]
    state.begin_edit()
    for i in targets:
        page = state.doc[i]
        page.set_cropbox(page.mediabox)
    state.mark_modified()
