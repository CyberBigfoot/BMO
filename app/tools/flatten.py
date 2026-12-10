"""Flatten — bake annotations and/or form fields permanently into page content."""
from __future__ import annotations

from app.state.document_state import DocumentState


def flatten_annotations(state: DocumentState) -> None:
    state.begin_edit()
    state.doc.bake(annots=True, widgets=False)
    state.mark_modified()


def flatten_forms(state: DocumentState) -> None:
    state.begin_edit()
    state.doc.bake(annots=False, widgets=True)
    state.mark_modified()


def flatten_all(state: DocumentState) -> None:
    state.begin_edit()
    state.doc.bake(annots=True, widgets=True)
    state.mark_modified()
