"""The per-revision serialization cache behind undo, rendering and search.

Before this cache every edit serialized the whole document twice on the GUI
thread — once in ``begin_edit`` and again when the canvas rebuilt its render
snapshot in response to ``changed``. On a large scan that was seconds of freeze
per annotation stroke, so the call-counting test below is the one that matters.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from PyQt6.QtWidgets import QApplication

from app.state.document_state import DocumentState
from app.viewer.pdf_canvas import PdfCanvas


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


def test_snapshot_is_cached_within_a_revision(make_state):
    state = make_state()

    first = state.snapshot()
    assert first is not None
    assert state.snapshot() is first, "repeat calls must reuse the cached bytes"

    state.mark_modified()
    assert state.snapshot() is not first, "a content change must invalidate it"


def test_snapshot_returns_none_without_a_document():
    assert DocumentState().snapshot() is None


def test_edit_cycle_serializes_the_document_only_once(qt_app, make_state, monkeypatch):
    """begin_edit + canvas re-snapshot must cost one tobytes(), not two."""
    state = make_state()
    canvas = PdfCanvas()
    canvas.set_document(state)
    try:
        calls = {"n": 0}
        real = fitz.Document.tobytes

        def counting(self, *args, **kwargs):
            calls["n"] += 1
            return real(self, *args, **kwargs)

        monkeypatch.setattr(fitz.Document, "tobytes", counting)

        # One complete edit, exactly as an annotation tool performs it.
        state.begin_edit()
        page = state.doc[0]
        page.add_highlight_annot(fitz.Rect(72, 90, 200, 110))
        state.mark_modified()
        qt_app.processEvents()

        assert calls["n"] == 1, f"expected 1 serialization per edit, got {calls['n']}"
    finally:
        canvas.shutdown()
        canvas.deleteLater()


def test_undo_history_is_evicted_on_total_bytes(make_state, monkeypatch):
    state = make_state()
    # Force the budget to bite after two snapshots of this small fixture.
    monkeypatch.setattr(DocumentState, "MAX_UNDO_BYTES", len(state.snapshot()) * 2)

    for _ in range(5):
        state.begin_edit()
        state.doc[0].add_highlight_annot(fitz.Rect(72, 90, 200, 110))
        state.mark_modified()

    # Evicted down to the budget, but never all the way to "no undo at all".
    assert state.can_undo, "the byte budget must always leave one undo level"
    assert len(state._undo) <= 2


def test_undo_still_restores_content_through_the_cache(make_state):
    state = make_state()
    before = state.doc[0].get_text("text")

    state.begin_edit()
    state.doc.delete_page(0)
    state.mark_modified()
    assert state.doc[0].get_text("text") != before

    assert state.undo()
    assert state.doc[0].get_text("text") == before
