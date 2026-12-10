"""XFDF annotation interchange (Adobe XML Forms Data Format, annotations part).

Lets BMO exchange review comments with Adobe Acrobat / Foxit users without
sending the whole PDF: export the annotations to a small ``.xfdf`` file, or
import a reviewer's ``.xfdf`` back onto the open document.

Coordinates: XFDF uses the PDF coordinate system (origin bottom-left) while
PyMuPDF uses top-left; conversion goes through ``page.transformation_matrix``
in both directions.
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

import fitz

from app.state.document_state import DocumentState

XFDF_NS = "http://ns.adobe.com/xfdf/"

# fitz annot type -> xfdf element name
_EXPORT_TYPES = {
    fitz.PDF_ANNOT_HIGHLIGHT: "highlight",
    fitz.PDF_ANNOT_UNDERLINE: "underline",
    fitz.PDF_ANNOT_STRIKE_OUT: "strikeout",
    fitz.PDF_ANNOT_SQUIGGLY: "squiggly",
    fitz.PDF_ANNOT_SQUARE: "square",
    fitz.PDF_ANNOT_CIRCLE: "circle",
    fitz.PDF_ANNOT_LINE: "line",
    fitz.PDF_ANNOT_INK: "ink",
    fitz.PDF_ANNOT_TEXT: "text",
    fitz.PDF_ANNOT_FREE_TEXT: "freetext",
}
_MARKUP = {"highlight", "underline", "strikeout", "squiggly"}


# ------------------------------------------------------ coordinate conversion
def _to_pdf_point(page: fitz.Page, p: fitz.Point) -> fitz.Point:
    return fitz.Point(p) * ~page.transformation_matrix


def _from_pdf_point(page: fitz.Page, p: fitz.Point) -> fitz.Point:
    return fitz.Point(p) * page.transformation_matrix


def _to_pdf_rect(page: fitz.Page, r: fitz.Rect) -> fitz.Rect:
    out = fitz.Rect(r) * ~page.transformation_matrix
    out.normalize()
    return out


def _from_pdf_rect(page: fitz.Page, r: fitz.Rect) -> fitz.Rect:
    out = fitz.Rect(r) * page.transformation_matrix
    out.normalize()
    return out


def _color_hex(rgb) -> str:
    if not rgb:
        return "#000000"
    return "#" + "".join(f"{max(0, min(255, round(c * 255))):02X}" for c in rgb[:3])


def _hex_color(text: str) -> tuple[float, float, float]:
    text = (text or "").lstrip("#")
    if len(text) != 6:
        return (0.0, 0.0, 0.0)
    try:
        return tuple(int(text[i:i + 2], 16) / 255.0 for i in (0, 2, 4))
    except ValueError:
        return (0.0, 0.0, 0.0)


def _fmt(value: float) -> str:
    return f"{value:.2f}"


# --------------------------------------------------------------------- export
def export_xfdf(doc: fitz.Document, pdf_name: str = "") -> str:
    """Serialize all supported annotations to an XFDF document string."""
    ET.register_namespace("", XFDF_NS)
    root = ET.Element(f"{{{XFDF_NS}}}xfdf")
    root.set("xml:space", "preserve")
    if pdf_name:
        f_el = ET.SubElement(root, f"{{{XFDF_NS}}}f")
        f_el.set("href", pdf_name)
    annots_el = ET.SubElement(root, f"{{{XFDF_NS}}}annots")

    for pno in range(doc.page_count):
        page = doc[pno]
        for a in page.annots():
            kind = _EXPORT_TYPES.get(a.type[0])
            if kind is None:
                continue
            el = ET.SubElement(annots_el, f"{{{XFDF_NS}}}{kind}")
            el.set("page", str(pno))
            rect = _to_pdf_rect(page, a.rect)
            el.set("rect", ",".join(_fmt(v) for v in (rect.x0, rect.y0,
                                                      rect.x1, rect.y1)))
            info = a.info
            if info.get("title"):
                el.set("title", info["title"])
            if info.get("creationDate"):
                el.set("creationdate", info["creationDate"])
            if info.get("modDate"):
                el.set("date", info["modDate"])
            stroke = (a.colors or {}).get("stroke")
            el.set("color", _color_hex(stroke))
            if a.opacity is not None and 0 < a.opacity < 1:
                el.set("opacity", f"{a.opacity:.2f}")
            if kind in _MARKUP and a.vertices:
                pts = [_to_pdf_point(page, fitz.Point(p)) for p in a.vertices]
                el.set("coords", ",".join(_fmt(c) for p in pts for c in (p.x, p.y)))
            elif kind == "line" and a.vertices and len(a.vertices) >= 2:
                p0 = _to_pdf_point(page, fitz.Point(a.vertices[0]))
                p1 = _to_pdf_point(page, fitz.Point(a.vertices[1]))
                el.set("start", f"{_fmt(p0.x)},{_fmt(p0.y)}")
                el.set("end", f"{_fmt(p1.x)},{_fmt(p1.y)}")
            elif kind == "ink" and a.vertices:
                ink_el = ET.SubElement(el, f"{{{XFDF_NS}}}inklist")
                for stroke_pts in a.vertices:
                    pts = [_to_pdf_point(page, fitz.Point(p)) for p in stroke_pts]
                    g = ET.SubElement(ink_el, f"{{{XFDF_NS}}}gesture")
                    g.text = ";".join(f"{_fmt(p.x)},{_fmt(p.y)}" for p in pts)
            elif kind == "text":
                el.set("name", info.get("name") or "Note")
            if info.get("content"):
                c_el = ET.SubElement(el, f"{{{XFDF_NS}}}contents")
                c_el.text = info["content"]

    return ET.tostring(root, encoding="unicode", xml_declaration=True)


def save_xfdf(doc: fitz.Document, target: str | Path, pdf_name: str = "") -> Path:
    target = Path(target)
    target.write_text(export_xfdf(doc, pdf_name), encoding="utf-8")
    return target


# --------------------------------------------------------------------- import
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _floats(text: str | None) -> list[float]:
    if not text:
        return []
    try:
        return [float(v) for v in text.replace(";", ",").split(",") if v.strip()]
    except ValueError:
        return []


def import_xfdf(state: DocumentState, source: str | Path) -> int:
    """Recreate annotations from an XFDF file onto the open document.
    Returns the number of annotations imported (0 = nothing recognised)."""
    tree = ET.parse(str(source))
    annots_el = tree.getroot().find(f"{{{XFDF_NS}}}annots")
    if annots_el is None:      # tolerate files written without the namespace
        annots_el = tree.getroot().find("annots")
    if annots_el is None:
        return 0

    count = 0
    state.begin_edit()
    for el in list(annots_el):
        kind = _local(el.tag)
        try:
            page_no = int(el.get("page", "-1"))
        except ValueError:
            continue
        if not (0 <= page_no < state.page_count):
            continue
        page = state.doc[page_no]
        if _import_one(page, kind, el):
            count += 1
    if count:
        state.mark_modified()
    return count


def _import_one(page: fitz.Page, kind: str, el: ET.Element) -> bool:
    rect_vals = _floats(el.get("rect"))
    rect = None
    if len(rect_vals) == 4:
        rect = _from_pdf_rect(page, fitz.Rect(*rect_vals))

    a = None
    try:
        if kind in _MARKUP:
            coords = _floats(el.get("coords"))
            quads = []
            for i in range(0, len(coords) - 7, 8):
                pts = [_from_pdf_point(page, fitz.Point(coords[i + j],
                                                        coords[i + j + 1]))
                       for j in (0, 2, 4, 6)]
                box = fitz.Rect(min(p.x for p in pts), min(p.y for p in pts),
                                max(p.x for p in pts), max(p.y for p in pts))
                quads.append(box)
            target = quads or rect
            if target is None:
                return False
            adder = {"highlight": page.add_highlight_annot,
                     "underline": page.add_underline_annot,
                     "strikeout": page.add_strikeout_annot,
                     "squiggly": page.add_squiggly_annot}[kind]
            a = adder(target)
        elif kind == "square" and rect:
            a = page.add_rect_annot(rect)
        elif kind == "circle" and rect:
            a = page.add_circle_annot(rect)
        elif kind == "line":
            pts = _floats(el.get("start")) + _floats(el.get("end"))
            if len(pts) != 4:
                return False
            a = page.add_line_annot(
                _from_pdf_point(page, fitz.Point(pts[0], pts[1])),
                _from_pdf_point(page, fitz.Point(pts[2], pts[3])))
        elif kind == "ink":
            strokes = []
            for g in el.iter():
                if _local(g.tag) == "gesture" and g.text:
                    vals = _floats(g.text)
                    pts = [_from_pdf_point(page, fitz.Point(vals[i], vals[i + 1]))
                           for i in range(0, len(vals) - 1, 2)]
                    if len(pts) >= 2:
                        strokes.append([(p.x, p.y) for p in pts])
            if not strokes:
                return False
            a = page.add_ink_annot(strokes)
        elif kind == "text" and rect:
            a = page.add_text_annot(rect.tl, _contents(el),
                                    icon=el.get("name") or "Note")
        elif kind == "freetext" and rect:
            a = page.add_freetext_annot(rect, _contents(el), fontsize=11)
        else:
            return False
    except Exception:
        return False
    if a is None:
        return False

    color = _hex_color(el.get("color", ""))
    try:
        a.set_colors(stroke=color)
    except Exception:
        pass
    opacity = el.get("opacity")
    if opacity:
        try:
            a.set_opacity(max(0.05, min(float(opacity), 1.0)))
        except ValueError:
            pass
    a.set_info(title=el.get("title", ""), content=_contents(el))
    a.update()
    return True


def _contents(el: ET.Element) -> str:
    for child in el:
        if _local(child.tag) == "contents":
            return "".join(child.itertext())
    return ""
