"""Snapshot region rendering (app.tools.snapshot)."""
from __future__ import annotations

import fitz
import pytest

from app.tools import snapshot as snapshot_tool


def test_capture_size_matches_dpi(make_state):
    state = make_state()
    rect = fitz.Rect(72, 72, 216, 144)   # 144 × 72 pt = 2 × 1 inch
    png, w, h = snapshot_tool.capture_png(state, 0, rect, dpi=300)
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    assert w == 600 and h == 300         # 2in × 300dpi, 1in × 300dpi


def test_capture_clamps_to_page(make_state):
    state = make_state()
    page_rect = state.doc[0].rect        # 612 × 792
    rect = fitz.Rect(500, 700, 900, 1000)  # extends past both edges
    png, w, h = snapshot_tool.capture_png(state, 0, rect, dpi=72)
    assert (w, h) == (int(page_rect.x1 - 500), int(page_rect.y1 - 700))


def test_capture_respects_pixel_budget(make_state):
    state = make_state()
    rect = fitz.Rect(0, 0, 612, 792)
    png, w, h = snapshot_tool.capture_png(state, 0, rect, dpi=600,
                                          max_pixels=1_000_000)
    assert w * h <= 1_100_000            # small slack for rounding


def test_empty_region_raises(make_state):
    state = make_state()
    with pytest.raises(ValueError):
        snapshot_tool.capture_png(state, 0, fitz.Rect(-50, -50, -10, -10))
