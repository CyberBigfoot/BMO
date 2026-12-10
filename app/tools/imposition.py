"""Page imposition — N-up sheets and saddle-stitch booklet ordering.

Produces a *new* document (returned as bytes) with the source pages arranged
onto larger sheets via :meth:`Page.show_pdf_page`. The caller opens it in a
new tab and prints it with the normal print flow.

``show_pdf_page`` ignores annotations and form-field appearances, so the
source is snapshotted and :meth:`Document.bake`d first — what you see on
screen is what lands on the sheet.
"""
from __future__ import annotations

import fitz

from app.state.document_state import DocumentState

DEFAULT_MARGIN = 18.0   # pt (¼ inch) around every placed page


def booklet_order(n: int) -> list[tuple[int | None, int | None]]:
    """Saddle-stitch print order as ``(left, right)`` 0-based page pairs, one
    tuple per output side. Page count is padded to a multiple of 4 with
    ``None`` (blank) cells. 8 pages → ``[(7,0), (1,6), (5,2), (3,4)]``."""
    padded = max(4, (n + 3) // 4 * 4)

    def real(i: int) -> int | None:
        return i if i < n else None

    order: list[tuple[int | None, int | None]] = []
    left, right = padded - 1, 0
    while right < left:
        order.append((real(left), real(right)))        # front of the sheet
        order.append((real(right + 1), real(left - 1)))  # back of the sheet
        left -= 2
        right += 2
    return order


def _baked_copy(state: DocumentState) -> fitz.Document:
    """A standalone copy of the document with annotations/fields baked into
    the page content, so show_pdf_page reproduces what the user sees."""
    src = fitz.open("pdf", state.doc.tobytes())
    try:
        src.bake()
    except Exception:
        pass   # baking is best-effort; unbaked content still imposes fine
    return src


def _cells(sheet: fitz.Rect, cols: int, rows: int, margin: float) -> list[fitz.Rect]:
    cell_w = sheet.width / cols
    cell_h = sheet.height / rows
    out = []
    for r in range(rows):
        for c in range(cols):
            cell = fitz.Rect(c * cell_w, r * cell_h, (c + 1) * cell_w, (r + 1) * cell_h)
            out.append(cell + (margin, margin, -margin, -margin))
    return out


def _place(page: fitz.Page, cell: fitz.Rect, src: fitz.Document,
           pno: int | None) -> None:
    if pno is None:
        return
    try:
        page.show_pdf_page(cell, src, pno)
    except ValueError:
        pass   # completely empty source pages have nothing to show


def nup(state: DocumentState, per_sheet: int, sheet: str = "letter",
        margin: float = DEFAULT_MARGIN) -> bytes:
    """2-up (landscape, side by side) or 4-up (portrait, 2×2 grid)."""
    if per_sheet not in (2, 4):
        raise ValueError("per_sheet must be 2 or 4")
    base = fitz.paper_rect(sheet)
    if per_sheet == 2:
        sheet_rect = fitz.Rect(0, 0, base.height, base.width)   # landscape
        cols, rows = 2, 1
    else:
        sheet_rect = base
        cols, rows = 2, 2
    cells = _cells(sheet_rect, cols, rows, margin)

    src = _baked_copy(state)
    out = fitz.open()
    try:
        for start in range(0, src.page_count, per_sheet):
            page = out.new_page(width=sheet_rect.width, height=sheet_rect.height)
            for k, cell in enumerate(cells):
                pno = start + k
                _place(page, cell, src, pno if pno < src.page_count else None)
        return out.tobytes(garbage=3, deflate=True)
    finally:
        out.close()
        src.close()


def booklet(state: DocumentState, sheet: str = "letter",
            margin: float = DEFAULT_MARGIN) -> bytes:
    """Saddle-stitch booklet: landscape sheets, two pages per side, ordered so
    that duplex printing + a center fold gives a correctly paginated booklet."""
    base = fitz.paper_rect(sheet)
    sheet_rect = fitz.Rect(0, 0, base.height, base.width)       # landscape
    cells = _cells(sheet_rect, 2, 1, margin)

    src = _baked_copy(state)
    out = fitz.open()
    try:
        for left, right in booklet_order(src.page_count):
            page = out.new_page(width=sheet_rect.width, height=sheet_rect.height)
            _place(page, cells[0], src, left)
            _place(page, cells[1], src, right)
        return out.tobytes(garbage=3, deflate=True)
    finally:
        out.close()
        src.close()
