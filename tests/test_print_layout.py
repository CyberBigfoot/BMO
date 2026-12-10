"""Where pages land on printed sheets (app/tools/print_layout.py)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.tools import print_layout as pl

LETTER = (612.0, 792.0)


def opts(**kw):
    base = dict(mode="size", sizing="fit", percent=100, auto_rotate=True, overlap=0.0,
                cut_marks=False, labels=False, large_only=False, per_sheet=(2, 1),
                order="horizontal", border=False, booklet_subset="both", binding="left",
                page_info=False)
    base.update(kw)
    return SimpleNamespace(**base)


def letter(_page):
    return LETTER


def test_parse_page_range():
    assert pl.parse_page_range("1-3, 5", 8) == [0, 1, 2, 4]
    assert pl.parse_page_range("6-", 8) == [5, 6, 7]
    assert pl.parse_page_range(" 2 ", 8) == [1]
    for bad in ("", "0", "9", "4-2", "two"):
        with pytest.raises(ValueError):
            pl.parse_page_range(bad, 8)


def test_odd_even_and_reverse_use_page_numbers():
    pages = [0, 1, 2, 3, 4]
    assert pl.choose_pages(pages, "odd") == [0, 2, 4]          # pages 1, 3, 5
    assert pl.choose_pages(pages, "even", reverse=True) == [3, 1]


def test_fit_actual_and_shrink():
    big = lambda _p: (1224.0, 1584.0)                          # twice letter
    fit = pl.plan(big, [0], *LETTER, 1.0, opts())[0].placements[0]
    assert fit.scale == pytest.approx(0.5)
    actual = pl.plan(big, [0], *LETTER, 1.0, opts(sizing="actual"))[0].placements[0]
    assert actual.scale == 1.0 and actual.clip[2] < 1224        # cut off, not shrunk
    small = lambda _p: (300.0, 300.0)
    shrink = pl.plan(small, [0], *LETTER, 1.0, opts(sizing="shrink"))[0].placements[0]
    assert shrink.scale == 1.0                                  # never enlarged


def test_two_up_of_portrait_pages_goes_across_a_landscape_sheet():
    sheets = pl.plan(letter, [0, 1, 2], *LETTER, 1.0, opts(mode="multiple", per_sheet=(2, 1)))
    assert len(sheets) == 2
    first = sheets[0]
    assert first.rotated and first.width > first.height
    left, right = first.placements
    assert not left.turn and left.x < right.x and left.y == pytest.approx(right.y)


def test_page_orders():
    four = list(range(4))
    def corners(order):
        sheet = pl.plan(letter, four, *LETTER, 1.0,
                        opts(mode="multiple", per_sheet=(2, 2), order=order))[0]
        return [(p.x < LETTER[0] / 2, p.y < LETTER[1] / 2) for p in sheet.placements]
    # (left?, top?) for pages 1-4
    assert corners("horizontal") == [(True, True), (False, True), (True, False), (False, False)]
    assert corners("vertical") == [(True, True), (True, False), (False, True), (False, False)]
    assert corners("horizontal_reversed")[0] == (False, True)


def test_booklet_binding_and_subsets():
    eight = list(range(8))
    sheets = pl.plan(letter, eight, *LETTER, 1.0, opts(mode="booklet"))
    assert len(sheets) == 4
    assert [p.page for p in sheets[0].placements] == [7, 0]      # outside cover
    right = pl.plan(letter, eight, *LETTER, 1.0, opts(mode="booklet", binding="right"))
    assert [p.page for p in right[0].placements] == [0, 7]
    fronts = pl.plan(letter, eight, *LETTER, 1.0, opts(mode="booklet", booklet_subset="front"))
    assert len(fronts) == 2
    five = pl.plan(letter, list(range(5)), *LETTER, 1.0, opts(mode="booklet"))
    assert len(five) == 4 and sum(len(s.placements) for s in five) == 5   # 3 blank cells


def test_poster_overlap_and_large_only():
    sheets = pl.plan(letter, [0], *LETTER, 1.0, opts(mode="poster", percent=200))
    assert len(sheets) == 4
    overlapped = pl.plan(letter, [0], *LETTER, 1.0, opts(mode="poster", percent=200, overlap=72))
    assert len(overlapped) > 4
    small = pl.plan(letter, [0], *LETTER, 1.0, opts(mode="poster", percent=100, large_only=True))
    assert len(small) == 1


def test_page_info_leaves_a_band():
    plain = pl.plan(letter, [0], *LETTER, 1.0, opts())[0].placements[0]
    info = pl.plan(letter, [0], *LETTER, 1.0, opts(page_info=True))[0].placements[0]
    assert info.scale < plain.scale
    assert info.y + LETTER[1] * info.scale <= LETTER[1] - pl.INFO_BAND + 0.01
