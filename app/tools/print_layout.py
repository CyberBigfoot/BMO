"""Where each PDF page lands on each printed sheet.

This is the arithmetic behind the Print dialog's *Page sizing & handling*,
matching Acrobat's four choices:

* **Size**: one page per sheet, fitted, actual size, shrunk only when too
  big, or at a custom scale.
* **Poster**: one page enlarged across several sheets, with optional overlap,
  cut marks and labels.
* **Multiple**: several pages per sheet (2, 4, 6, 9, 16 or custom), in a
  chosen order, with optional borders.
* **Booklet**: saddle-stitch order, two pages per side, for folding.

Everything here is plain numbers, so it is tested without a printer. Sheet
units are the printer's device units; ``unit`` is how many of them make one
PDF point (1/72 inch).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.tools.imposition import booklet_order

#: Space between pages on a Multiple sheet, in points.
NUP_GAP = 9.0
#: Margin kept for poster cut marks and labels, in points.
POSTER_BAND = 18.0
#: Height kept at the bottom of a sheet for page information, in points.
INFO_BAND = 14.0

GRIDS = {2: (2, 1), 4: (2, 2), 6: (3, 2), 9: (3, 3), 16: (4, 4)}
ORDERS = ("horizontal", "horizontal_reversed", "vertical", "vertical_reversed")


@dataclass(frozen=True)
class Placement:
    """One page drawn on a sheet."""
    page: int                       # 0-based page index in the document
    x: float                        # top-left of the drawn page on the sheet
    y: float
    scale: float                    # sheet units per PDF point
    turn: bool = False              # turned 90° clockwise to fit its cell
    clip: tuple[float, float, float, float] | None = None   # visible part, in page points
    border: bool = False


@dataclass
class Sheet:
    """One side of paper. ``rotated`` sheets are laid out across the paper."""
    rotated: bool
    width: float                    # layout size, after rotation
    height: float
    placements: list[Placement] = field(default_factory=list)
    label: str = ""                 # poster tile label
    marks: tuple[float, float, float, float] | None = None   # poster cut-mark rectangle


def parse_page_range(text: str, total: int) -> list[int]:
    """"1-3, 5, 8-" -> 0-based pages, in the order typed. Raises ValueError."""
    pages: list[int] = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        first, dash, last = part.partition("-")
        try:
            start = int(first) if first.strip() else 1
            end = (int(last) if last.strip() else total) if dash else start
        except ValueError:
            raise ValueError(f"“{part}” is not a page number or range.") from None
        if not (1 <= start <= total and 1 <= end <= total) or end < start:
            raise ValueError(f"Pages must be between 1 and {total}, with ranges written low to high.")
        pages.extend(range(start - 1, end))
    if not pages:
        raise ValueError("Type at least one page number.")
    return pages


def choose_pages(pages, subset: str = "all", reverse: bool = False) -> list[int]:
    """Odd or even page numbers only, and/or back to front (Acrobat's More options)."""
    chosen = list(pages)
    if subset == "odd":
        chosen = [p for p in chosen if (p + 1) % 2 == 1]
    elif subset == "even":
        chosen = [p for p in chosen if (p + 1) % 2 == 0]
    return chosen[::-1] if reverse else chosen


def plan(sizes, pages, sheet_w: float, sheet_h: float, unit: float, options) -> list[Sheet]:
    """Lay out *pages* (0-based, in print order) on sheets of *sheet_w* × *sheet_h*.

    *sizes(page)* returns a page's (width, height) in points. *options* is a
    ``PrintOptions``-like object; see :mod:`app.ui.dialogs.print_dialog`.
    """
    mode = getattr(options, "mode", "size")
    if getattr(options, "sizing", "fit") == "poster":
        mode = "poster"                   # earlier callers chose Poster as a sizing
    bottom = INFO_BAND * unit if getattr(options, "page_info", False) else 0.0
    pages = list(pages)
    if mode == "poster":
        return _poster(sizes, pages, sheet_w, sheet_h, unit, options, bottom)
    if mode == "multiple":
        return _multiple(sizes, pages, sheet_w, sheet_h, unit, options, bottom)
    if mode == "booklet":
        return _booklet(sizes, pages, sheet_w, sheet_h, options, bottom)
    return _size(sizes, pages, sheet_w, sheet_h, unit, options, bottom)


def _turned(page_w, page_h, sheet_w, sheet_h, auto_rotate) -> bool:
    return bool(auto_rotate) and (page_w - page_h) * (sheet_w - sheet_h) < 0


def _clip(x, y, scale, page_w, page_h, area_w, area_h):
    """The part of an unturned page that lands inside the sheet, in page points."""
    x0, y0 = max(0.0, -x / scale), max(0.0, -y / scale)
    x1, y1 = min(page_w, (area_w - x) / scale), min(page_h, (area_h - y) / scale)
    return (x0, y0, x1, y1) if x1 > x0 and y1 > y0 else (0.0, 0.0, 0.0, 0.0)


def _size(sizes, pages, sheet_w, sheet_h, unit, options, bottom) -> list[Sheet]:
    sizing = getattr(options, "sizing", "fit")
    percent = max(1, int(getattr(options, "percent", 100)))
    sheets = []
    for page in pages:
        w, h = sizes(page)
        rotated = _turned(w, h, sheet_w, sheet_h, getattr(options, "auto_rotate", True))
        lw, lh = (sheet_h, sheet_w) if rotated else (sheet_w, sheet_h)
        area_h = lh - bottom
        fit = min(lw / w, area_h / h)
        scale = {"actual": unit, "custom": unit * percent / 100,
                 "shrink": min(fit, unit)}.get(sizing, fit)
        x, y = (lw - w * scale) / 2, (area_h - h * scale) / 2
        sheets.append(Sheet(rotated, lw, lh, [
            Placement(page, x, y, scale, clip=_clip(x, y, scale, w, h, lw, area_h))]))
    return sheets


def _poster(sizes, pages, sheet_w, sheet_h, unit, options, bottom) -> list[Sheet]:
    scale = unit * max(1, int(getattr(options, "percent", 100))) / 100
    marked = getattr(options, "cut_marks", False) or getattr(options, "labels", False)
    band = POSTER_BAND * unit if marked else 0.0
    sheets = []
    for page in pages:
        w, h = sizes(page)
        rotated = _turned(w, h, sheet_w, sheet_h, getattr(options, "auto_rotate", True))
        lw, lh = (sheet_h, sheet_w) if rotated else (sheet_w, sheet_h)
        inner_w, inner_h = lw - 2 * band, lh - 2 * band - bottom
        overlap = min(max(0.0, float(getattr(options, "overlap", 0.0))) * unit,
                      inner_w / 2, inner_h / 2)
        pw, ph = w * scale, h * scale
        if getattr(options, "large_only", False) and pw <= inner_w + 0.01 and ph <= inner_h + 0.01:
            x, y = (lw - pw) / 2, (lh - bottom - ph) / 2
            sheets.append(Sheet(rotated, lw, lh, [Placement(page, x, y, scale)]))
            continue
        step_x, step_y = inner_w - overlap, inner_h - overlap
        cols = max(1, math.ceil((pw - overlap) / step_x - 1e-7))
        rows = max(1, math.ceil((ph - overlap) / step_y - 1e-7))
        for row in range(rows):
            for col in range(cols):
                x, y = band - col * step_x, band - row * step_y
                clip = (max(0.0, (band - x) / scale), max(0.0, (band - y) / scale),
                        min(w, (band + inner_w - x) / scale), min(h, (band + inner_h - y) / scale))
                label = (f"Page {page + 1}, row {row + 1} of {rows}, column {col + 1} of {cols}"
                         if getattr(options, "labels", False) else "")
                marks = ((band, band, band + inner_w, band + inner_h)
                         if getattr(options, "cut_marks", False) else None)
                sheets.append(Sheet(rotated, lw, lh, [Placement(page, x, y, scale, clip=clip)],
                                    label, marks))
    return sheets


def _grid(options) -> tuple[int, int]:
    grid = getattr(options, "per_sheet", (2, 1))
    if isinstance(grid, int):
        grid = GRIDS.get(grid, (2, 1))
    cols, rows = (max(1, int(n)) for n in grid)
    return cols, rows


def _cells(lw, lh, cols, rows, gap):
    cw, ch = (lw - (cols - 1) * gap) / cols, (lh - (rows - 1) * gap) / rows
    return cw, ch


def _fit_in_cell(w, h, cw, ch, auto_rotate):
    plain = min(cw / w, ch / h)
    turned = min(cw / h, ch / w) if auto_rotate else 0.0
    return (turned, True) if turned > plain + 1e-9 else (plain, False)


def _positions(cols, rows, order):
    if order == "horizontal_reversed":
        return [(c, r) for r in range(rows) for c in reversed(range(cols))]
    if order == "vertical":
        return [(c, r) for c in range(cols) for r in range(rows)]
    if order == "vertical_reversed":
        return [(c, r) for c in reversed(range(cols)) for r in range(rows)]
    return [(c, r) for r in range(rows) for c in range(cols)]


def _multiple(sizes, pages, sheet_w, sheet_h, unit, options, bottom) -> list[Sheet]:
    if not pages:
        return []
    auto = getattr(options, "auto_rotate", True)
    a, b = _grid(options)
    gap = NUP_GAP * unit
    ref_w, ref_h = sizes(pages[0])
    # Try the grid both ways round, and (in Auto orientation) across the paper,
    # keeping whichever prints the pages largest; unturned pages win a tie.
    best = None
    for rotated in ((False, True) if auto else (False,)):
        lw, lh = (sheet_h, sheet_w) if rotated else (sheet_w, sheet_h)
        for cols, rows in {(a, b), (b, a)}:
            cw, ch = _cells(lw, lh - bottom, cols, rows, gap)
            scale, turn = _fit_in_cell(ref_w, ref_h, cw, ch, auto)
            key = (round(scale, 6), not turn, not rotated, (cols, rows) == (a, b))
            if best is None or key > best[0]:
                best = (key, rotated, lw, lh, cols, rows, cw, ch)
    _key, rotated, lw, lh, cols, rows, cw, ch = best
    order = getattr(options, "order", "horizontal")
    slots = _positions(cols, rows, order if order in ORDERS else "horizontal")
    border = getattr(options, "border", False)
    sheets = []
    per = cols * rows
    for start in range(0, len(pages), per):
        sheet = Sheet(rotated, lw, lh)
        for page, (col, row) in zip(pages[start:start + per], slots):
            w, h = sizes(page)
            scale, turn = _fit_in_cell(w, h, cw, ch, auto)
            dw, dh = (h * scale, w * scale) if turn else (w * scale, h * scale)
            x = col * (cw + gap) + (cw - dw) / 2
            y = row * (ch + gap) + (ch - dh) / 2
            sheet.placements.append(Placement(page, x, y, scale, turn, border=border))
        sheets.append(sheet)
    return sheets


def _booklet(sizes, pages, sheet_w, sheet_h, options, bottom) -> list[Sheet]:
    if not pages:
        return []
    rotated = sheet_w < sheet_h                 # a booklet side is landscape
    lw, lh = (sheet_h, sheet_w) if rotated else (sheet_w, sheet_h)
    half, area_h = lw / 2, lh - bottom
    subset = getattr(options, "booklet_subset", "both")
    right_bound = getattr(options, "binding", "left") == "right"
    sheets = []
    for side, (left, right) in enumerate(booklet_order(len(pages))):
        if (subset == "front" and side % 2) or (subset == "back" and not side % 2):
            continue
        if right_bound:
            left, right = right, left
        sheet = Sheet(rotated, lw, lh)
        for slot, index in enumerate((left, right)):
            if index is None:
                continue
            page = pages[index]
            w, h = sizes(page)
            scale = min(half / w, area_h / h)
            # Pages sit against the fold, like a printed booklet.
            x = half - w * scale if slot == 0 else half
            sheet.placements.append(Placement(page, x, (area_h - h * scale) / 2, scale))
        sheets.append(sheet)
    return sheets
