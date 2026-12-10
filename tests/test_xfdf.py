"""XFDF export/import round-trip for the supported annotation types."""
from __future__ import annotations

import fitz
from PyQt6.QtGui import QColor

from app.editor import annotation_tools as annot
from app.tools import xfdf


def _decorate(state):
    """Put one of each supported annotation on the first page."""
    page = state.doc[0]
    state.begin_edit()
    hl = page.add_highlight_annot(page.search_for("Alpha"))
    hl.set_info(title="Reviewer", content="important")
    hl.update()
    annot.add_note(page, fitz.Point(200, 200), "sticky text", QColor("#F2D544"))
    annot.add_rect_tool(page, "rect", fitz.Rect(50, 300, 150, 360),
                        QColor("#E05A5A"), 2.0, 1.0)
    annot.add_line(page, fitz.Point(60, 400), fitz.Point(160, 430), False,
                   QColor("#3D7BD9"), 2.0, 1.0)
    annot.add_ink(page, [[fitz.Point(70, 500), fitz.Point(90, 510),
                          fitz.Point(120, 505)]], QColor("#78C99A"), 2.0, 1.0)
    annot.add_freetext(page, fitz.Rect(60, 560, 260, 600), "typed comment",
                       12, QColor("#1A1F2E"))
    state.mark_modified()


def test_export_contains_annotations(make_state):
    state = make_state()
    _decorate(state)
    xml = xfdf.export_xfdf(state.doc, "doc.pdf")
    for tag in ("highlight", "text", "square", "line", "ink", "freetext"):
        assert f"<{tag} " in xml or f"<{tag}>" in xml.replace("ns0:", "")
    assert "important" in xml
    assert 'page="0"' in xml


def test_round_trip(make_state, tmp_path):
    src = make_state(name="src.pdf")
    _decorate(src)
    xfdf_path = tmp_path / "comments.xfdf"
    xfdf.save_xfdf(src.doc, xfdf_path, "src.pdf")
    types_before = sorted(a["type"] for a in annot.list_annotations(src.doc))

    dst = make_state(name="dst.pdf")
    assert not list(dst.doc[0].annots())
    imported = xfdf.import_xfdf(dst, xfdf_path)
    assert imported == 6
    types_after = sorted(a["type"] for a in annot.list_annotations(dst.doc))
    assert types_after == types_before
    assert dst.is_modified

    # Contents and author survive.
    dst_page = dst.doc[0]
    infos = [a.info for a in dst_page.annots()]
    assert any(i.get("content") == "important" for i in infos)
    assert any(i.get("title") == "Reviewer" for i in infos)


def test_round_trip_geometry(make_state, tmp_path):
    """The highlight must land back on the same words."""
    src = make_state(name="src.pdf")
    page = src.doc[0]
    src.begin_edit()
    page.add_highlight_annot(page.search_for("bravo"))
    src.mark_modified()
    path = tmp_path / "c.xfdf"
    xfdf.save_xfdf(src.doc, path)

    dst = make_state(name="dst.pdf")
    xfdf.import_xfdf(dst, path)
    dst_page = dst.doc[0]      # keep alive: annots weakly reference their page
    target = dst_page.search_for("bravo")[0]
    imported = next(dst_page.annots()).rect
    assert imported.intersects(target)
    assert abs(imported.y0 - target.y0) < 5


def test_import_empty_file(make_state, tmp_path):
    state = make_state()
    empty = tmp_path / "empty.xfdf"
    empty.write_text('<?xml version="1.0"?>'
                     '<xfdf xmlns="http://ns.adobe.com/xfdf/"><annots/></xfdf>',
                     encoding="utf-8")
    assert xfdf.import_xfdf(state, empty) == 0


def test_summary_markdown(make_state):
    state = make_state()
    _decorate(state)
    report = annot.summary_markdown(state.doc, "doc.pdf")
    assert report.startswith("# Comment summary — doc.pdf")
    assert "## Page 1" in report
    assert "> important" in report
    assert "Highlight" in report and "Note" in report
