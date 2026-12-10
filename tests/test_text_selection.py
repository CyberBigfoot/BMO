"""Text-selection geometry: word snapping, spans, line merging."""
from __future__ import annotations

import fitz

from app.viewer import text_selection as textsel
from tests.conftest import build_pdf

# Two lines of one block, laid out like:
#   Alpha bravo
#   charlie delta
WORDS = [
    (10, 10, 50, 22, "Alpha", 0, 0, 0),
    (55, 10, 100, 22, "bravo", 0, 0, 1),
    (10, 30, 62, 42, "charlie", 0, 1, 0),
    (68, 30, 105, 42, "delta", 0, 1, 1),
]


def P(x, y):
    return fitz.Point(x, y)


def selected(p0, p1):
    rng = textsel.span(WORDS, p0, p1)
    return WORDS[rng[0]:rng[1] + 1] if rng else []


def test_word_at():
    assert textsel.word_at(WORDS, P(12, 15)) == 0
    assert textsel.word_at(WORDS, P(70, 35)) == 3
    assert textsel.word_at(WORDS, P(52, 15)) is None    # gap between words


def test_drag_within_one_word_snaps_to_it():
    assert textsel.text_of(selected(P(15, 15), P(30, 16))) == "Alpha"


def test_drag_across_line():
    assert textsel.text_of(selected(P(15, 15), P(60, 16))) == "Alpha bravo"


def test_drag_across_lines_joins_with_newline():
    text = textsel.text_of(selected(P(15, 15), P(30, 35)))
    assert text == "Alpha bravo\ncharlie"


def test_backwards_drag_equals_forwards():
    assert selected(P(30, 35), P(15, 15)) == selected(P(15, 15), P(30, 35))


def test_drag_in_margin_selects_nothing():
    assert selected(P(200, 200), P(300, 300)) == []
    assert textsel.span([], P(0, 0), P(5, 5)) is None


def test_drag_from_line_start_margin():
    # Start left of "charlie", end inside "delta" → the whole second line.
    assert textsel.text_of(selected(P(2, 35), P(70, 35))) == "charlie delta"


def test_line_rects_merge_per_line():
    rects = textsel.line_rects(WORDS)
    assert len(rects) == 2
    assert rects[0] == fitz.Rect(10, 10, 100, 22)
    assert rects[1] == fitz.Rect(10, 30, 105, 42)


def test_page_words_on_real_page():
    doc = build_pdf(texts=("Alpha bravo charlie",))
    try:
        words = textsel.page_words(doc[0])
        assert [w[4] for w in words] == ["Alpha", "bravo", "charlie"]
        # A drag over the middle word selects exactly it.
        mid = words[1]
        centre = fitz.Point((mid[0] + mid[2]) / 2, (mid[1] + mid[3]) / 2)
        rng = textsel.span(words, centre, centre)
        assert textsel.text_of(words[rng[0]:rng[1] + 1]) == "bravo"
    finally:
        doc.close()
