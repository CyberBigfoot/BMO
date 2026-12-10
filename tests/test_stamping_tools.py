"""Bates numbering, watermarks, and markup-from-selection annotations."""
from __future__ import annotations

import fitz
from PyQt6.QtGui import QColor

from app.editor import annotation_tools as annot
from app.tools import bates as bates_tool
from app.tools import watermark as wm_tool


def test_bates_stamps_every_page(make_state):
    state = make_state()
    rng = bates_tool.add_bates(state, prefix="BMO-", start=7, digits=4)
    assert rng == "BMO-0007 – BMO-0009"
    for i, expected in enumerate(("BMO-0007", "BMO-0008", "BMO-0009")):
        assert expected in state.doc[i].get_text("text")
    assert state.is_modified


def test_bates_undoable(make_state):
    state = make_state()
    bates_tool.add_bates(state, prefix="X")
    assert state.undo()
    assert "X000001" not in state.doc[0].get_text("text")


def test_text_watermark_visible(make_state):
    state = make_state()
    wm_tool.add_text_watermark(state, "CONFIDENTIAL", rotation=0)
    for page in state.doc:
        assert "CONFIDENTIAL" in page.get_text("text")


def test_text_watermark_invisible_goes_to_metadata(make_state):
    state = make_state()
    wm_tool.add_text_watermark(state, "TRACER", invisible=True)
    assert "watermark:TRACER" in (state.doc.metadata or {}).get("keywords", "")
    assert "TRACER" not in state.doc[0].get_text("text")


def test_add_text_markup_single_annot_over_lines(make_state):
    state = make_state()
    page = state.doc[0]
    rects = page.search_for("Alpha") + page.search_for("bravo")
    assert rects
    a = annot.add_text_markup(page, "highlight", rects, QColor("#F2D544"))
    assert a is not None
    annots = list(page.annots())
    assert len(annots) == 1
    assert annots[0].type[0] == fitz.PDF_ANNOT_HIGHLIGHT


def test_add_text_markup_unknown_kind(make_state):
    state = make_state()
    page = state.doc[0]
    assert annot.add_text_markup(page, "sparkle", page.search_for("Alpha"),
                                 QColor("#F2D544")) is None
    assert annot.add_text_markup(page, "highlight", [], QColor("#F2D544")) is None
