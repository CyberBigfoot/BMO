"""Booklet ordering and N-up sheet generation (app.tools.imposition)."""
from __future__ import annotations

import fitz

from app.tools import imposition as imposition_tool


def test_booklet_order_8_pages():
    assert imposition_tool.booklet_order(8) == [(7, 0), (1, 6), (5, 2), (3, 4)]


def test_booklet_order_pads_to_multiple_of_four():
    # 5..7 pages all pad to 8 cells; padding cells are None.
    for n in (5, 6, 7):
        order = imposition_tool.booklet_order(n)
        assert len(order) == 4                      # 8 cells → 4 sides
        cells = [c for pair in order for c in pair]
        real = [c for c in cells if c is not None]
        assert sorted(real) == list(range(n))
        assert cells.count(None) == 8 - n


def test_booklet_order_minimum():
    order = imposition_tool.booklet_order(1)
    assert order == [(None, 0), (1, None)] or order == [(None, 0), (None, None)]
    # exactly one real page in the layout
    assert sum(1 for pair in order for c in pair if c is not None) == 1


def _pages(data: bytes):
    doc = fitz.open("pdf", data)
    try:
        return doc.page_count, [(p.rect.width, p.rect.height) for p in doc]
    finally:
        doc.close()


def test_nup_2up_counts_and_landscape(make_state):
    state = make_state()                            # 3 pages
    count, dims = _pages(imposition_tool.nup(state, 2, sheet="letter"))
    assert count == 2                               # 3 pages → 2 sheets
    assert all(d == (792.0, 612.0) for d in dims)   # landscape letter


def test_nup_4up_single_sheet(make_state):
    state = make_state()                            # 3 pages fit one 2×2 sheet
    count, dims = _pages(imposition_tool.nup(state, 4, sheet="a4"))
    assert count == 1
    assert dims[0] == (595.0, 842.0)                # portrait A4


def test_booklet_8_pages_gives_4_sides(make_state):
    state = make_state(texts=[f"Page {i}" for i in range(1, 9)])
    count, dims = _pages(imposition_tool.booklet(state, sheet="letter"))
    assert count == 4
    assert all(d == (792.0, 612.0) for d in dims)


def test_booklet_content_is_baked_and_placed(make_state):
    state = make_state(texts=[f"Page {i}" for i in range(1, 5)])
    # Annotate page 0 so bake() has something to burn in.
    state.doc[0].add_highlight_annot(fitz.Rect(70, 90, 200, 110))
    data = imposition_tool.booklet(state)
    doc = fitz.open("pdf", data)
    try:
        # Front side holds (last, first): "Page 4" left, "Page 1" right.
        text = doc[0].get_text("text")
        assert "Page 4" in text and "Page 1" in text
        # A baked source has no live annotations in the output.
        assert not list(doc[0].annots())
    finally:
        doc.close()
