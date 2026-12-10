"""DOCX export, measurement math, and the form field designer."""
from __future__ import annotations

import zipfile

import fitz
import pytest

from app.editor import form_designer, form_handler
from app.tools import convert as convert_tool
from app.tools import measure


# ----------------------------------------------------------------------- docx
@pytest.mark.skipif(not convert_tool.docx_available(),
                    reason="pdf2docx not installed")
def test_export_docx(make_state, tmp_path):
    state = make_state()
    target = tmp_path / "out.docx"
    convert_tool.export_docx(state, target)
    assert target.exists() and target.stat().st_size > 1000
    with zipfile.ZipFile(target) as zf:
        xml = zf.read("word/document.xml").decode("utf-8", errors="replace")
    assert "Alpha" in xml


# -------------------------------------------------------------------- measure
def test_distance_and_formatting():
    p0, p1 = fitz.Point(0, 0), fitz.Point(72, 0)
    assert measure.distance_pts(p0, p1) == pytest.approx(72.0)
    assert measure.format_distance(72.0) == "2.54 cm (1.00 in)"
    assert measure.format_distance(measure.distance_pts(
        fitz.Point(0, 0), fitz.Point(3, 4))) == "0.18 cm (0.07 in)"


def test_area_formatting():
    assert measure.format_area(72.0 * 72.0) == "6.45 cm² (1.00 in²)"
    assert measure.rect_area_pts(-10, 5) == 50
    assert measure.rect_perimeter_pts(10, 5) == 30


# --------------------------------------------------------------- form designer
def test_add_text_field(make_state):
    state = make_state()
    name = form_designer.add_field(state, 0, fitz.Rect(72, 200, 272, 224),
                                   "text", "Name")
    assert name == "Name"
    fields = form_handler.list_fields(state.doc)
    assert [f["name"] for f in fields] == ["Name"]
    assert fields[0]["type"] == "text"
    assert state.is_modified
    # Filling it works through the existing form handler.
    assert form_handler.set_field(state, 0, "Name", "BMO")
    assert form_handler.list_fields(state.doc)[0]["value"] == "BMO"


def test_field_names_deduplicated(make_state):
    state = make_state()
    form_designer.add_field(state, 0, fitz.Rect(72, 200, 272, 224), "text", "F")
    name2 = form_designer.add_field(state, 0, fitz.Rect(72, 240, 272, 264),
                                    "text", "F")
    assert name2 == "F_2"


def test_add_checkbox_and_dropdown(make_state):
    state = make_state()
    form_designer.add_field(state, 0, fitz.Rect(72, 200, 90, 218),
                            "checkbox", "Agree")
    form_designer.add_field(state, 0, fitz.Rect(72, 240, 220, 264),
                            "dropdown", "Color", options=["Red", "Blue"])
    kinds = {f["name"]: f["type"] for f in form_handler.list_fields(state.doc)}
    assert kinds == {"Agree": "checkbox", "Color": "combo"}


def test_dropdown_requires_options(make_state):
    state = make_state()
    with pytest.raises(ValueError):
        form_designer.add_field(state, 0, fitz.Rect(72, 240, 220, 264),
                                "dropdown", "Empty", options=[])


def test_delete_field_at(make_state):
    state = make_state()
    form_designer.add_field(state, 0, fitz.Rect(72, 200, 272, 224),
                            "text", "Kill")
    assert form_designer.delete_field_at(
        state, 0, fitz.Point(100, 210)) == "Kill"
    assert form_handler.list_fields(state.doc) == []
    assert form_designer.delete_field_at(state, 0, fitz.Point(400, 400)) is None


def test_tiny_rect_rejected(make_state):
    state = make_state()
    with pytest.raises(ValueError):
        form_designer.add_field(state, 0, fitz.Rect(10, 10, 12, 12),
                                "text", "X")
