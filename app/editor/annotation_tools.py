"""PyMuPDF annotation primitives.

Thin, UI-agnostic helpers that the canvas and sidebar call to create, list and
remove annotations. All annotations are written into the PDF itself so they are
portable to Adobe Reader and others. Geometry is expected in *unrotated* page
coordinates (the canvas applies ``page.derotation_matrix`` before calling).
"""
from __future__ import annotations

import datetime
from typing import Any

import fitz
from PyQt6.QtGui import QColor

# Mapping of friendly stamp labels to PyMuPDF built-in rubber stamps.
_STAMPS = {
    "APPROVED": fitz.STAMP_Approved,
    "DRAFT": fitz.STAMP_Draft,
    "CONFIDENTIAL": fitz.STAMP_Confidential,
    "FINAL": fitz.STAMP_Final,
    "NOT APPROVED": fitz.STAMP_NotApproved,
    "FOR PUBLIC RELEASE": fitz.STAMP_ForPublicRelease,
    "EXPERIMENTAL": fitz.STAMP_Experimental,
}

_TYPE_NAMES = {
    fitz.PDF_ANNOT_HIGHLIGHT: "Highlight",
    fitz.PDF_ANNOT_UNDERLINE: "Underline",
    fitz.PDF_ANNOT_STRIKE_OUT: "Strikethrough",
    fitz.PDF_ANNOT_SQUARE: "Rectangle",
    fitz.PDF_ANNOT_CIRCLE: "Ellipse",
    fitz.PDF_ANNOT_LINE: "Line",
    fitz.PDF_ANNOT_INK: "Freehand",
    fitz.PDF_ANNOT_TEXT: "Note",
    fitz.PDF_ANNOT_FREE_TEXT: "Text box",
    fitz.PDF_ANNOT_STAMP: "Stamp",
    fitz.PDF_ANNOT_REDACT: "Redaction",
    fitz.PDF_ANNOT_POLYGON: "Polygon",
    fitz.PDF_ANNOT_POLY_LINE: "Polyline",
    fitz.PDF_ANNOT_SQUIGGLY: "Squiggly underline",
    fitz.PDF_ANNOT_CARET: "Inserted text",
    fitz.PDF_ANNOT_FILE_ATTACHMENT: "Attachment",
}


def _key(doc: fitz.Document, xref: int, key: str) -> str:
    try:
        kind, value = doc.xref_get_key(xref, key)
    except Exception:
        return ""
    return value if kind != "null" else ""


def annotation_kind(doc: fitz.Document, a: fitz.Annot) -> str:
    """The comment type a reader would name: a text box with a leader line is
    a Callout, a cloudy polygon a Cloud, a grouped strikeout Replace text."""
    code = a.type[0]
    if code == fitz.PDF_ANNOT_FREE_TEXT and _key(doc, a.xref, "CL"):
        return "Callout"
    if code in (fitz.PDF_ANNOT_POLYGON, fitz.PDF_ANNOT_SQUARE) and _key(doc, a.xref, "BE/S") == "/C":
        return "Cloud"
    if code == fitz.PDF_ANNOT_STRIKE_OUT and _key(doc, a.xref, "IT") == "/StrikeOutTextEdit":
        return "Replace text"
    if code == fitz.PDF_ANNOT_HIGHLIGHT and _key(doc, a.xref, "IT") == "/BMOArea":
        return "Area highlight"
    return _TYPE_NAMES.get(code, a.type[1] if len(a.type) > 1 else "Annotation")


def is_group_member(doc: fitz.Document, a: fitz.Annot) -> bool:
    """Part of another comment (``/RT /Group``), such as Replace text's caret."""
    return bool(a.irt_xref) and _key(doc, a.xref, "RT") == "/Group"


def _rgb(color: QColor) -> tuple[float, float, float]:
    r, g, b, _ = color.getRgbF()
    return (r, g, b)


def _author() -> str:
    import getpass
    try:
        return getpass.getuser()
    except Exception:
        return "BMO User"


def stamp_id(page: fitz.Page, a: fitz.Annot) -> str:
    """Give an annotation a stable ``/NM`` identity and return it.

    Annotation *xrefs are renumbered* whenever the document is written with
    ``garbage=3`` — which :meth:`DocumentState.save` always uses — so anything
    keyed by xref (review status in the ``.bmo`` sidecar) is misattributed
    after the first save. ``/NM`` survives that rewrite intact.

    PyMuPDF's own default is ``fitz-A0``, ``fitz-A1``… numbered per document,
    so it collides as soon as two files are merged; BMO mints its own.
    """
    existing = (a.info or {}).get("id") or ""
    if existing.startswith("bmo-"):
        return existing
    import uuid
    new_id = f"bmo-{uuid.uuid4().hex[:16]}"
    try:
        page.parent.xref_set_key(a.xref, "NM", f"({new_id})")
    except Exception:
        return existing
    return new_id


def visual_box(page: fitz.Page, point: fitz.Point, width: float,
               height: float) -> fitz.Rect:
    """Unrotated page rect for a *width* × *height* box as the page is shown.

    *point* is the box's top-left corner in displayed (rotated) coordinates.
    The box is kept on the page. Sizes laid out in unrotated space come out
    swapped and sideways on rotated sheets, which CAD exports often are.
    """
    shown = page.rect
    box = fitz.Rect(point.x, point.y, point.x + width, point.y + height)
    dx = min(0.0, shown.x1 - box.x1) or max(0.0, shown.x0 - box.x0)
    dy = min(0.0, shown.y1 - box.y1) or max(0.0, shown.y0 - box.y0)
    box += (dx, dy, dx, dy)
    rect = box * page.derotation_matrix
    rect.normalize()
    return rect


def label_box(page: fitz.Page, point: fitz.Point, label: str,
              fontsize: float) -> fitz.Rect:
    """A label rect at displayed *point*, tall enough that FreeText renders
    (at least 2× the font size)."""
    return visual_box(page, point, max(90.0, fontsize * 0.55 * len(label) + 10),
                      fontsize * 2.0)


def _upright_appearance(page: fitz.Page, a: fitz.Annot, rect: fitz.Rect) -> None:
    """Turn a stamp drawn at its displayed size so it reads upright.

    MuPDF builds stamp appearances unrotated; the appearance matrix rotates
    it and the rect gets the page-space shape. Moving the annotation later
    keeps the appearance stream, so this survives it.
    """
    a.set_apn_matrix(fitz.Matrix(page.rotation))
    pdf_rect = rect * ~page.transformation_matrix
    page.parent.xref_set_key(a.xref, "Rect",
                             "[" + " ".join(f"{v:.4f}" for v in pdf_rect) + "]")


def _finish(page: fitz.Page, a: fitz.Annot, title: str | None = None) -> fitz.Annot:
    """Shared tail for every helper: author, stable id, and update()."""
    a.set_info(title=title if title is not None else _author())
    stamp_id(page, a)
    a.update()
    return a


def add_rect_tool(page: fitz.Page, tool: str, rect: fitz.Rect, color: QColor,
                  width: float, opacity: float) -> fitz.Annot | None:
    rgb = _rgb(color)
    if tool == "highlight":
        a = page.add_highlight_annot(rect)
        a.set_colors(stroke=rgb)
    elif tool == "underline":
        a = page.add_underline_annot(rect)
        a.set_colors(stroke=rgb)
    elif tool == "strike":
        a = page.add_strikeout_annot(rect)
        a.set_colors(stroke=rgb)
    elif tool == "squiggly":
        a = page.add_squiggly_annot(rect)
        a.set_colors(stroke=rgb)
    elif tool == "area_highlight":
        # A highlight over a region (a picture, a table, a scan), not text.
        a = page.add_highlight_annot(rect)
        a.set_colors(stroke=rgb)
        page.parent.xref_set_key(a.xref, "IT", "/BMOArea")
    elif tool == "rect":
        a = page.add_rect_annot(rect)
        a.set_colors(stroke=rgb)
        a.set_border(width=width)
    elif tool == "ellipse":
        a = page.add_circle_annot(rect)
        a.set_colors(stroke=rgb)
        a.set_border(width=width)
    else:
        return None
    a.set_opacity(max(0.05, min(opacity, 1.0)))
    return _finish(page, a)


def add_text_markup(page: fitz.Page, kind: str, rects: list[fitz.Rect],
                    color: QColor, opacity: float = 1.0) -> fitz.Annot | None:
    """One highlight/underline/strikeout annotation covering all *rects*
    (the per-line boxes of a text selection)."""
    adders = {
        "highlight": page.add_highlight_annot,
        "underline": page.add_underline_annot,
        "strike": page.add_strikeout_annot,
        "squiggly": page.add_squiggly_annot,
    }
    adder = adders.get(kind)
    if adder is None or not rects:
        return None
    a = adder(rects)
    a.set_colors(stroke=_rgb(color))
    a.set_opacity(max(0.05, min(opacity, 1.0)))
    return _finish(page, a)


def add_line(page: fitz.Page, p0: fitz.Point, p1: fitz.Point, arrow: bool,
             color: QColor, width: float, opacity: float) -> fitz.Annot:
    a = page.add_line_annot(p0, p1)
    a.set_colors(stroke=_rgb(color))
    a.set_border(width=width)
    a.set_opacity(max(0.05, min(opacity, 1.0)))
    if arrow:
        a.set_line_ends(fitz.PDF_ANNOT_LE_NONE, fitz.PDF_ANNOT_LE_OPEN_ARROW)
    return _finish(page, a)


def add_ink(page: fitz.Page, segments: list[list[fitz.Point]], color: QColor,
            width: float, opacity: float) -> fitz.Annot:
    # add_ink_annot wants sequences of (x, y) float pairs, not Point objects.
    pairs = [[(p.x, p.y) if isinstance(p, fitz.Point) else tuple(p) for p in seg]
             for seg in segments]
    a = page.add_ink_annot(pairs)
    a.set_colors(stroke=_rgb(color))
    a.set_border(width=width)
    a.set_opacity(max(0.05, min(opacity, 1.0)))
    return _finish(page, a)


def add_poly(page: fitz.Page, kind: str, points: list[fitz.Point], color: QColor,
             width: float, opacity: float) -> fitz.Annot | None:
    """A "polygon", open "polyline" or "cloud" (a polygon with a cloudy edge)
    through *points*, in unrotated page coordinates."""
    pairs = [(p.x, p.y) for p in points]
    if kind == "polyline":
        if len(pairs) < 2:
            return None
        a = page.add_polyline_annot(pairs)
    else:
        if len(pairs) < 3:
            return None
        a = page.add_polygon_annot(pairs)
    a.set_colors(stroke=_rgb(color))
    if kind == "cloud":
        a.set_border(width=width, clouds=2)
    else:
        a.set_border(width=width)
    a.set_opacity(max(0.05, min(opacity, 1.0)))
    return _finish(page, a)


def add_insert_text(page: fitz.Page, point: fitz.Point, text: str, color: QColor,
                    opacity: float = 1.0) -> fitz.Annot:
    """Insert text: a caret (‸) where the text goes, holding the new text."""
    a = page.add_caret_annot(point)
    a.set_colors(stroke=_rgb(color))
    a.set_opacity(max(0.05, min(opacity, 1.0)))
    a.set_info(title=_author(), content=text or "", subject="Inserted Text")
    stamp_id(page, a)
    a.update()
    return a


def add_replace_text(page: fitz.Page, rects: list[fitz.Rect], text: str, color: QColor,
                     opacity: float = 1.0) -> fitz.Annot | None:
    """Replace text, as Acrobat marks it: the old words struck through and a
    caret holding the replacement, grouped (``/IRT`` + ``/RT /Group``) so
    readers show and delete them as one comment. *rects* are the selected
    lines in unrotated page space, as text extraction gives them; the
    strikeout is returned."""
    if not rects:
        return None
    strike = page.add_strikeout_annot(rects)
    strike.set_colors(stroke=_rgb(color))
    strike.set_opacity(max(0.05, min(opacity, 1.0)))
    strike.set_info(title=_author(), content=text or "", subject="Replace Text")
    page.parent.xref_set_key(strike.xref, "IT", "/StrikeOutTextEdit")
    stamp_id(page, strike)
    strike.update()
    last = rects[-1]
    end = fitz.Point(last.x1, last.y0 + last.height * .55)
    caret = page.add_caret_annot(end - (5, 5))
    caret.set_colors(stroke=_rgb(color))
    caret.set_info(title=_author(), content=text or "", subject="Inserted Text")
    try:
        caret.set_irt_xref(strike.xref)
        page.parent.xref_set_key(caret.xref, "RT", "/Group")
    except Exception:
        pass
    stamp_id(page, caret)
    caret.update()
    return strike


def add_attachment(page: fitz.Page, point: fitz.Point, data: bytes, filename: str,
                   color: QColor | None = None) -> fitz.Annot:
    """Attach file: the file is embedded in the comment (a paperclip icon)."""
    from pathlib import Path
    name = Path(filename).name or "attachment"
    a = page.add_file_annot(point, data, name, ufilename=name, desc=name, icon="Paperclip")
    if color is not None:
        a.set_colors(stroke=_rgb(color))
    a.set_info(title=_author(), content=name)
    stamp_id(page, a)
    a.update()
    return a


def callout_end(rect: fitz.Rect, tip: fitz.Point) -> fitz.Point:
    """Where a callout's leader line meets its text box: the box edge nearest
    the tip, at the middle of that side."""
    if tip.x < rect.x0:
        return fitz.Point(rect.x0, rect.y0 + rect.height / 2)
    if tip.x > rect.x1:
        return fitz.Point(rect.x1, rect.y0 + rect.height / 2)
    if tip.y < rect.y0:
        return fitz.Point(rect.x0 + rect.width / 2, rect.y0)
    return fitz.Point(rect.x0 + rect.width / 2, rect.y1)


def add_note(page: fitz.Page, point: fitz.Point, text: str, color: QColor,
             opacity: float = 1.0) -> fitz.Annot:
    a = page.add_text_annot(point, text or "", icon="Note")
    # The icon body takes the stroke color; a very dark color renders as a
    # near-black box, so fall back to a friendly amber for low-luminance picks.
    body = QColor(color)
    if body.lightnessF() < 0.25:
        body = QColor("#F2D544")
    a.set_colors(stroke=_rgb(body))
    a.set_opacity(opacity)
    a.set_info(title=_author(), content=text or "")
    stamp_id(page, a)
    a.update()
    return a


def set_note_text(a: fitz.Annot, text: str) -> None:
    """Update the text/comment stored on an existing sticky note."""
    a.set_info(content=text or "")
    a.update()


_FREETEXT_FONTS = {"helv", "hebo", "heit", "tiro", "tibo", "tiit",
                   "cour", "cobo", "coit"}


def add_freetext(page: fitz.Page, rect: fitz.Rect, text: str, fontsize: float,
                 color: QColor, fill: QColor | None = None, *,
                 align: int = 0, fontname: str = "helv", opacity: float = 1.0,
                 callout: fitz.Point | None = None) -> fitz.Annot:
    """A text box comment; with *callout* (the point it calls out, unrotated)
    it becomes a Callout: a bordered box with an arrow to that point."""
    kwargs: dict[str, Any] = {
        "fontsize": fontsize, "text_color": _rgb(color),
        "fontname": fontname if fontname in _FREETEXT_FONTS else "helv",
        "align": align,
        # Read upright on rotated pages; *rect* is the unrotated page box.
        "rotate": page.rotation,
    }
    if fill is not None:
        kwargs["fill_color"] = _rgb(fill)
    if callout is not None:
        tip = fitz.Point(callout)
        kwargs.update(callout=(tip, callout_end(fitz.Rect(rect), tip)),
                      line_end=fitz.PDF_ANNOT_LE_OPEN_ARROW, border_width=1,
                      fill_color=kwargs.get("fill_color", (1, 1, 1)))
    a = page.add_freetext_annot(rect, text or "", **kwargs)
    a.set_opacity(opacity)
    a.set_info(title=_author(), content=text or "")
    stamp_id(page, a)
    a.update()
    return a


def read_freetext_props(page: fitz.Page, a: fitz.Annot) -> dict[str, Any]:
    """Read back a FreeText's text, font, size, alignment and color so an edit
    dialog can be pre-filled. Values come from the annotation's ``DA``/``Q``
    keys; anything unreadable falls back to a sensible default."""
    doc = page.parent
    props: dict[str, Any] = {
        "text": a.info.get("content", "") or "",
        "fontsize": 14.0, "fontname": "helv", "align": 0,
        "color": QColor("#1A1F2E"),
    }
    try:
        _, da = doc.xref_get_key(a.xref, "DA")     # e.g. "0.1 0.2 0.6 rg /TiRo 18 Tf"
        parts = da.split()
        if "Tf" in parts:
            i = parts.index("Tf")
            props["fontsize"] = float(parts[i - 1])
            tag = parts[i - 2].lstrip("/").lower()
            if tag in _FREETEXT_FONTS:
                props["fontname"] = tag
        if "rg" in parts:
            i = parts.index("rg")
            props["color"] = QColor.fromRgbF(
                float(parts[i - 3]), float(parts[i - 2]), float(parts[i - 1]))
        elif "g" in parts:
            v = float(parts[parts.index("g") - 1])
            props["color"] = QColor.fromRgbF(v, v, v)
    except Exception:
        pass
    try:
        _, q = doc.xref_get_key(a.xref, "Q")
        props["align"] = int(q)
    except Exception:
        pass
    # A callout keeps its arrow when retyped: the first CL point is the tip.
    props["callout"] = None
    try:
        values = [float(v) for v in _key(doc, a.xref, "CL").strip("[] ").split()]
        if len(values) >= 4:
            props["callout"] = fitz.Point(values[0], values[1]) * page.transformation_matrix
    except Exception:
        pass
    return props


def add_stamp(page: fitz.Page, point: fitz.Point, label: str,
              color: QColor | None = None, opacity: float = 1.0) -> fitz.Annot:
    label = (label or "APPROVED").upper()
    if label not in _STAMPS:
        # Any other label is drawn as a stamp of its own (still a Stamp comment).
        return add_vector_stamp(page, point, label, color=color, opacity=opacity)
    # *point* is unrotated; the stamp's 160 × 46 shape is as displayed.
    rect = visual_box(page, point * page.rotation_matrix, 160, 46)
    a = page.add_stamp_annot(fitz.Rect(rect.x0, rect.y0, rect.x0 + 160, rect.y0 + 46),
                             stamp=_STAMPS[label])
    if color is not None:
        a.set_colors(stroke=_rgb(color))
    a.set_info(title=_author(), content=label)
    a.set_opacity(opacity)
    a.update()
    if page.rotation:
        # MuPDF fits the stamp to its artwork's proportions; keep that size.
        shown = rect * page.rotation_matrix
        shown.normalize()
        _upright_appearance(page, a, visual_box(page, shown.tl, a.rect.width, a.rect.height))
    return a


#: Stamp colors by meaning, as business stamps use them.
_STAMP_GREEN, _STAMP_RED = QColor(26, 128, 51), QColor(199, 31, 31)
_STAMP_BLUE, _STAMP_ORANGE = QColor(33, 82, 173), QColor(219, 92, 20)
_STAMP_COLORS = {
    "APPROVED": _STAMP_GREEN, "ACCEPTED": _STAMP_GREEN, "COMPLETED": _STAMP_GREEN,
    "FINAL": _STAMP_GREEN,
    "NOT APPROVED": _STAMP_RED, "REJECTED": _STAMP_RED, "VOID": _STAMP_RED,
    "CONFIDENTIAL": _STAMP_RED,
    "SIGN HERE": _STAMP_ORANGE, "INITIAL HERE": _STAMP_ORANGE,
}


def stamp_color(label: str) -> QColor:
    """The color a stamp has unless the user picks one."""
    return QColor(_STAMP_COLORS.get((label or "").upper(), _STAMP_BLUE))


def _pdf_text(text: str) -> tuple[str, bytes]:
    """*text* as the WinAnsi string a base-14 font shows (measurable, escaped)."""
    raw = text.encode("cp1252", errors="replace")
    escaped = raw.replace(b"\\", b"\\\\").replace(b"(", b"\\(").replace(b")", b"\\)")
    return raw.decode("cp1252"), b"(" + escaped + b")"


def _rounded_rect(x: float, y: float, w: float, h: float, r: float) -> str:
    k = 0.5523 * r
    return (f"{x + r:.2f} {y:.2f} m {x + w - r:.2f} {y:.2f} l "
            f"{x + w - r + k:.2f} {y:.2f} {x + w:.2f} {y + r - k:.2f} {x + w:.2f} {y + r:.2f} c "
            f"{x + w:.2f} {y + h - r:.2f} l "
            f"{x + w:.2f} {y + h - r + k:.2f} {x + w - r + k:.2f} {y + h:.2f} {x + w - r:.2f} {y + h:.2f} c "
            f"{x + r:.2f} {y + h:.2f} l "
            f"{x + r - k:.2f} {y + h:.2f} {x:.2f} {y + h - r + k:.2f} {x:.2f} {y + h - r:.2f} c "
            f"{x:.2f} {y + r:.2f} l {x:.2f} {y + r - k:.2f} {x + r - k:.2f} {y:.2f} {x + r:.2f} {y:.2f} c h")


def add_vector_stamp(page: fitz.Page, point: fitz.Point, label: str, detail: str = "", *,
                     shape: str = "box", color: QColor | None = None,
                     opacity: float = 1.0) -> fitz.Annot:
    """A Stamp comment drawn as vector artwork: a bordered *label*, with an
    optional second *detail* line (a dynamic stamp's name and time). The
    "arrow" *shape* is a filled Sign Here banner pointing right.

    *point* is the unrotated top-left; the stamp reads upright as displayed.
    """
    label = (label or "STAMP").upper()
    color = QColor(color) if color is not None else stamp_color(label)
    rgb = " ".join(f"{v:.3f}" for v in _rgb(color))
    label_text, label_pdf = _pdf_text(label)
    detail_text, detail_pdf = _pdf_text(detail)
    big, small, pad = 16.0, 7.0, 10.0
    label_w = fitz.get_text_length(label_text, fontname="hebo", fontsize=big)
    detail_w = fitz.get_text_length(detail_text, fontname="helv", fontsize=small) if detail else 0
    tip = 14.0 if shape == "arrow" else 0.0
    w = round(max(label_w, detail_w) + 2 * pad + tip, 2)
    h = 40.0 if detail else 30.0
    body = w - tip
    if shape == "arrow":
        outline = (f"1 1 m {body:.2f} 1 l {w - 1:.2f} {h / 2:.2f} l {body:.2f} {h - 1:.2f} l "
                   f"1 {h - 1:.2f} l h")
        art = f"q {rgb} rg {outline} f Q 1 1 1 rg"
    else:
        art = f"q {rgb} RG 2 w {_rounded_rect(1.5, 1.5, w - 3, h - 3, 5)} S Q {rgb} rg"
    label_y = h - 7 - big * .72 if detail else (h - big * .72) / 2
    lines = [art.encode(),
             b"BT /F1 %.1f Tf %.2f %.2f Td " % (big, (body - label_w) / 2, label_y) + label_pdf + b" Tj ET"]
    if detail:
        lines.append(b"BT /F2 %.1f Tf %.2f %.2f Td " % (small, (body - detail_w) / 2, 7.5)
                     + detail_pdf + b" Tj ET")
    rect = visual_box(page, point * page.rotation_matrix, w, h)
    doc = page.parent
    a = page.add_stamp_annot(fitz.Rect(rect.x0, rect.y0, rect.x0 + w, rect.y0 + h), stamp=0)
    fonts = []
    for base in ("Helvetica-Bold", "Helvetica"):
        xref = doc.get_new_xref()
        doc.update_object(xref, f"<</Type/Font/Subtype/Type1/BaseFont/{base}/Encoding/WinAnsiEncoding>>")
        fonts.append(xref)
    ap = int(doc.xref_get_key(a.xref, "AP/N")[1].split()[0])
    doc.update_stream(ap, b"\n".join(lines))
    doc.xref_set_key(ap, "BBox", f"[0 0 {w:.2f} {h:.2f}]")
    doc.xref_set_key(ap, "Matrix", "[1 0 0 1 0 0]")
    doc.xref_set_key(ap, "Resources", f"<</Font<</F1 {fonts[0]} 0 R/F2 {fonts[1]} 0 R>>>>")
    # Not one of the standard stamp names, so no reader replaces the artwork.
    doc.xref_set_key(a.xref, "Name", "/BMOStamp")
    a.set_info(title=_author(), content=f"{label} — {detail}" if detail else label)
    a.set_opacity(max(0.05, min(opacity, 1.0)))
    a.update()
    shown = rect * page.rotation_matrix
    shown.normalize()
    _upright_appearance(page, a, visual_box(page, shown.tl, w, h))
    stamp_id(page, a)
    return a


def add_image_stamp_annot(page: fitz.Page, point: fitz.Point, data: bytes, *, name: str = "",
                          width: float = 150.0, opacity: float = 1.0) -> fitz.Annot:
    """The user's own picture (a seal, a logo) as a Stamp comment.

    The stamp is *width* points wide as displayed, at the picture's
    proportions, with *point* (unrotated) its top-left corner.
    """
    picture = fitz.Pixmap(data)
    w = float(width)
    h = w * picture.height / max(1, picture.width)
    if h > 150:
        w, h = w * 150 / h, 150.0
    rect = visual_box(page, point * page.rotation_matrix, w, h)
    a = page.add_stamp_annot(fitz.Rect(rect.x0, rect.y0, rect.x0 + w, rect.y0 + h), stamp=data)
    a.set_info(title=_author(), content=name or "Image stamp")
    a.set_opacity(max(0.05, min(opacity, 1.0)))
    a.update()
    shown = rect * page.rotation_matrix
    shown.normalize()
    _upright_appearance(page, a, visual_box(page, shown.tl, a.rect.width, a.rect.height))
    stamp_id(page, a)
    return a


def add_image_stamp(page: fitz.Page, rect: fitz.Rect, image_path: str) -> None:
    """Place an image (used for image stamps / signatures) on the page."""
    page.insert_image(rect, filename=image_path, keep_proportion=True, overlay=True,
                      rotate=page.rotation)


def add_redaction(page: fitz.Page, rect: fitz.Rect) -> fitz.Annot:
    a = page.add_redact_annot(rect, fill=(0, 0, 0))
    return _finish(page, a)


def add_link(page: fitz.Page, rect: fitz.Rect, uri: str | None = None,
             target_page: int | None = None) -> fitz.Annot | None:
    rect = fitz.Rect(rect)
    rect.normalize()
    if uri:
        label = uri
        link = {"kind": fitz.LINK_URI, "from": rect, "uri": uri}
    elif target_page is not None:
        # Keep the destination within the document.
        target_page = max(0, min(target_page, page.parent.page_count - 1))
        label = f"Go to page {target_page + 1}"
        link = {"kind": fitz.LINK_GOTO, "from": rect,
                "page": target_page, "to": fitz.Point(0, 0)}
    else:
        return None
    # A bare PDF /Link is invisible to renderers, so the tool looked like it did
    # nothing but draw an empty blue box. Render the target as a blue text label
    # so the clickable region is actually visible (in the editor and on save).
    # Size the label as displayed: on a rotated page the unrotated height is
    # the box's displayed width.
    shown = rect * page.rotation_matrix
    shown.normalize()
    fontsize = max(7.0, min(12.0, shown.height * 0.7))
    # PyMuPDF silently renders nothing when the box is shorter than ~2x the font
    # height, so grow the region downward to guarantee the label shows up.
    min_h = fontsize * 2.0
    if shown.height < min_h:
        rect = visual_box(page, shown.tl, shown.width, min_h)
    link["from"] = rect          # keep the clickable area matched to the label
    page.insert_link(link)
    a = page.add_freetext_annot(
        rect, label, fontsize=fontsize,
        text_color=(0.13, 0.39, 0.78), fill_color=(0.91, 0.95, 0.99),
        rotate=page.rotation,
    )
    a.set_info(title=_author(), content=label)
    a.update()
    return a


def annot_at(page: fitz.Page, point: fitz.Point) -> fitz.Annot | None:
    hit = None
    for a in page.annots():
        # Hidden annotations (comment replies) are not on the page to click.
        if a.flags & fitz.PDF_ANNOT_IS_HIDDEN:
            continue
        if a.rect.contains(point):
            hit = a  # keep last (topmost) hit
    return hit


def erase_at(page: fitz.Page, point: fitz.Point) -> bool:
    target = annot_at(page, point)
    if target is not None:
        page.delete_annot(target)
        return True
    return False


def add_reply(page: fitz.Page, parent: fitz.Annot, text: str,
              author: str | None = None) -> fitz.Annot:
    """Reply to *parent*, as a real PDF comment thread.

    Uses the standard ``/IRT`` ("in reply to") and ``/RT /R`` keys, so Acrobat
    and other readers show the thread too — replies are not a BMO-local
    concept. The reply is hidden from the page itself so it doesn't stack a
    second sticky-note icon on top of its parent; readers pick it up from the
    comment list rather than the page.
    """
    parent_xref = parent.xref
    a = page.add_text_annot(parent.rect.tl, text or "", icon="Comment")
    a.set_info(title=author or _author(), content=text or "")
    try:
        a.set_irt_xref(parent_xref)
        page.parent.xref_set_key(a.xref, "RT", "/R")
    except Exception:
        pass
    a.set_flags(fitz.PDF_ANNOT_IS_HIDDEN)
    stamp_id(page, a)
    a.update()
    return a


def list_annotations(doc: fitz.Document) -> list[dict[str, Any]]:
    """Every annotation, each carrying its stable id and reply parent."""
    out: list[dict[str, Any]] = []
    by_xref: dict[int, str] = {}
    for pno in range(doc.page_count):
        # The native annotation index avoids loading ordinary text/image pages.
        if not doc.page_annot_xrefs(pno):
            continue
        # Bind the page: iterating annots off a temporary crashes PyMuPDF.
        page = doc[pno]
        for a in page.annots():
            info = a.info
            stable = info.get("id") or ""
            # Annotations made by other tools carry no BMO id (or PyMuPDF's
            # per-document "fitz-A0"). Fall back to the xref so ids stay
            # *unique within the session* — without this every foreign
            # annotation would share one empty key and collide in the review
            # list. Only "bmo-" ids survive a save.
            annot_id = stable if stable.startswith("bmo-") else f"xref-{a.xref}"
            by_xref[a.xref] = annot_id
            if is_group_member(doc, a):
                continue   # shown (and deleted) with the comment it belongs to
            out.append({
                "page": pno,
                "type": annotation_kind(doc, a),
                "author": info.get("title", ""),
                "content": info.get("content", ""),
                "date": _fmt_date(info.get("modDate") or info.get("creationDate", "")),
                "rect": a.rect,
                "xref": a.xref,
                "annotation_id": annot_id,
                "irt_xref": a.irt_xref or 0,
            })
    # Resolve reply parents to ids, which survive saves where xrefs don't.
    for entry in out:
        entry["reply_to"] = by_xref.get(entry["irt_xref"], "") if entry["irt_xref"] else ""
    return out


def list_threads(doc: fitz.Document) -> list[dict[str, Any]]:
    """Top-level annotations, each with its replies nested under ``replies``."""
    entries = list_annotations(doc)
    by_id = {e["annotation_id"]: e for e in entries if e["annotation_id"]}
    roots: list[dict[str, Any]] = []
    for entry in entries:
        entry.setdefault("replies", [])
    for entry in entries:
        parent = by_id.get(entry["reply_to"]) if entry["reply_to"] else None
        if parent is not None and parent is not entry:
            parent.setdefault("replies", []).append(entry)
        else:
            roots.append(entry)
    return roots


def summary_markdown(doc: fitz.Document, doc_name: str = "") -> str:
    """A Markdown report of every annotation, grouped by page — the classic
    "comment summary" reviewers attach to an email."""
    entries = list_annotations(doc)
    lines = [f"# Comment summary — {doc_name or 'document'}",
             f"{len(entries)} annotation(s)", ""]
    if not entries:
        lines.append("_No annotations._")
        return "\n".join(lines) + "\n"
    by_page: dict[int, list[dict[str, Any]]] = {}
    for e in entries:
        by_page.setdefault(e["page"], []).append(e)
    for page in sorted(by_page):
        lines.append(f"## Page {page + 1}")
        for e in by_page[page]:
            who = f" — {e['author']}" if e["author"] else ""
            when = f" ({e['date']})" if e["date"] else ""
            lines.append(f"- **{e['type']}**{who}{when}")
            if e["content"]:
                for text_line in str(e["content"]).splitlines():
                    lines.append(f"  > {text_line}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def _fmt_date(raw: str) -> str:
    if not raw:
        return ""
    try:
        # PDF date: D:YYYYMMDDHHmmSS...
        s = raw[2:16] if raw.startswith("D:") else raw[:14]
        dt = datetime.datetime.strptime(s, "%Y%m%d%H%M%S")
        return dt.strftime("%Y-%m-%d %H:%M")
    except Exception:
        return raw
