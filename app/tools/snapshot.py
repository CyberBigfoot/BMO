"""Snapshot — render a marquee-selected page region to a PNG.

The region arrives in *visual* page coordinates (the space ``page.rect`` lives
in), which is exactly what ``get_pixmap(clip=...)`` expects, so rotated pages
come out the way they look on screen. Returns raw PNG bytes so the module has
no Qt dependency and stays headless-testable.
"""
from __future__ import annotations

import fitz

from app.state.document_state import DocumentState

DEFAULT_DPI = 300
# Upper bound on output pixels; huge drags at 600 DPI scale down instead of
# exhausting memory.
MAX_PIXELS = 40_000_000


def capture_png(
    state: DocumentState,
    page_index: int,
    rect: fitz.Rect,
    dpi: int = DEFAULT_DPI,
    max_pixels: int = MAX_PIXELS,
) -> tuple[bytes, int, int]:
    """Render *rect* of a page at *dpi*; returns ``(png_bytes, width, height)``."""
    page = state.doc[page_index]
    clip = fitz.Rect(rect) & page.rect
    if clip.is_empty or clip.width < 1 or clip.height < 1:
        raise ValueError("Snapshot area is empty")
    scale = max(72, int(dpi)) / 72.0
    if clip.width * clip.height * scale * scale > max_pixels:
        scale = (max_pixels / (clip.width * clip.height)) ** 0.5
    matrix = fitz.Matrix(scale, scale)
    pix = page.get_pixmap(matrix=matrix, clip=clip, alpha=False)
    return pix.tobytes("png"), pix.width, pix.height
