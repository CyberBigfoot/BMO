"""Annotations placed on rotated pages must read upright, like the page.

CAD exports are often stored as rotated sheets. Text boxes, stamps, link
labels and measurement labels were created unrotated, so on a /Rotate page
they rendered sideways (and measurement labels could be clipped), and placed
images and signatures came out turned 90 degrees.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QApplication

from app.editor import annotation_tools as annot
from app.editor import text_editor
from app.state.document_state import DocumentState

ROTATIONS = [0, 90, 180, 270]
REFERENCE = "UPRIGHTREFERENCE"


def _rotated_doc(rotation):
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.set_rotation(rotation)
    page.insert_text(fitz.Point(40, 40) * page.derotation_matrix, REFERENCE,
                     fontsize=12, rotate=rotation)
    return doc


def _baked_lines(doc):
    """{line text: direction} once annotations are baked into the content."""
    baked = fitz.open(stream=doc.tobytes(), filetype="pdf")
    baked.bake()
    lines = {}
    for block in baked[0].get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"]).strip()
            lines[text] = (round(line["dir"][0], 1), round(line["dir"][1], 1))
    return lines


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_text_boxes_stamps_and_link_labels_read_upright(rotation):
    doc = _rotated_doc(rotation)
    page = doc[0]
    drag = fitz.Rect(80, 120, 320, 160) * page.derotation_matrix   # a displayed drag
    drag.normalize()
    annot.add_freetext(page, drag, "TEXTBOX", 12, QColor("black"))
    annot.add_stamp(page, fitz.Point(80, 220) * page.derotation_matrix, "APPROVED")
    annot.add_stamp(page, fitz.Point(80, 300) * page.derotation_matrix, "CHECKED")
    link_drag = fitz.Rect(80, 380, 320, 392) * page.derotation_matrix
    link_drag.normalize()
    annot.add_link(page, link_drag, uri="https://example.com")

    lines = _baked_lines(doc)
    upright = lines[REFERENCE]
    for text in ("TEXTBOX", "APPROVED", "CHECKED", "https://example.com"):
        assert lines.get(text) == upright, (text, lines)
    # Same displayed size as on an unrotated page (MuPDF fits the artwork).
    reference_doc = fitz.open()
    expected = annot.add_stamp(reference_doc.new_page(), fitz.Point(80, 220), "APPROVED").rect
    stamp = next(a for a in page.annots(types=(fitz.PDF_ANNOT_STAMP,)))
    shown = stamp.rect * page.rotation_matrix
    shown.normalize()
    assert shown.width == pytest.approx(expected.width, abs=0.5)
    assert shown.height == pytest.approx(expected.height, abs=0.5)


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_measurement_labels_are_upright_complete_and_on_the_page(qt_app, rotation):
    from app.viewer.pdf_canvas import PdfCanvas
    doc = _rotated_doc(rotation)
    state = DocumentState()
    state.load_bytes(doc.tobytes())
    canvas = PdfCanvas()
    canvas.set_document(state)
    try:
        page = state.doc[0]
        # A line near the displayed right edge, where clamping matters.
        a = fitz.Point(page.rect.width - 150, 300) * page.derotation_matrix
        b = fitz.Point(page.rect.width - 20, 300) * page.derotation_matrix
        canvas._commit_measure_line(0, a, b)
        box = fitz.Rect(100, 450, 300, 600) * page.derotation_matrix
        box.normalize()
        canvas._commit_measure_area(0, box)
        page = state.doc[0]          # annotations only weakly reference their page
        labels = list(page.annots(types=(fitz.PDF_ANNOT_FREE_TEXT,)))
        assert len(labels) == 2
        assert all(page.mediabox.contains(label.rect) for label in labels)
        lines = _baked_lines(state.doc)
        texts = [label.info["content"] for label in labels]
        for text in texts:
            assert lines.get(text) == lines[REFERENCE], (text, lines)
    finally:
        canvas.shutdown()
        canvas.close()
        state.close()


@pytest.mark.parametrize("rotation", ROTATIONS)
def test_inserted_images_are_upright(rotation, tmp_path):
    picture = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 20), False)
    picture.clear_with(200)
    image = tmp_path / "wide.png"
    picture.save(image)
    state = DocumentState()
    state.load_bytes(_rotated_doc(rotation).tobytes())
    page = state.doc[0]
    target = fitz.Rect(100, 100, 300, 200) * page.derotation_matrix
    target.normalize()
    text_editor.insert_image(state, 0, target, image)
    info = state.doc[0].get_image_info()[0]
    shown = fitz.Matrix(info["transform"]) * state.doc[0].rotation_matrix
    # No turn left in displayed space: a positive scale on each axis, no shear.
    assert shown.a > 0 and shown.d > 0
    assert abs(shown.b) < 1e-6 and abs(shown.c) < 1e-6
