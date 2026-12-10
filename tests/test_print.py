"""Print rendering: page ranges, centring, and the no-raise contract.

``_render`` runs as a Qt ``paintRequested`` slot, where PyQt turns an escaping
exception into a ``qFatal`` process abort — so these tests care as much about
what it *doesn't* do as about the output it produces.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from PyQt6.QtCore import QSizeF
from PyQt6.QtGui import QPageSize
from PyQt6.QtPrintSupport import QPrinter
from PyQt6.QtWidgets import QApplication

from app.ui.dialogs import print_dialog


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def no_watermark(monkeypatch):
    monkeypatch.setattr(print_dialog, "get_settings", lambda: {"watermark_on_print": ""})


def _printer(tmp_path, name="out.pdf"):
    printer = QPrinter(QPrinter.PrinterMode.HighResolution)
    printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
    printer.setOutputFileName(str(tmp_path / name))
    return printer


def _render(printer, state, options=print_dialog.PrintOptions()):
    errors: list[str] = []
    print_dialog._render(printer, state, errors, options)
    return errors


def test_render_produces_every_page(qapp, no_watermark, make_state, tmp_path):
    """Regression: _render referenced QPrinter, which was only imported inside
    print_document() — every print aborted the process with a NameError."""
    state = make_state(("one", "two", "three"))
    printer = _printer(tmp_path)
    printer.setFromTo(1, state.page_count)

    assert _render(printer, state) == []

    out = fitz.open(tmp_path / "out.pdf")
    assert out.page_count == 3
    out.close()


def test_render_honours_page_range(qapp, no_watermark, make_state, tmp_path):
    state = make_state(("one", "two", "three"))
    printer = _printer(tmp_path)
    printer.setFromTo(2, 3)

    assert _render(printer, state) == []

    out = fitz.open(tmp_path / "out.pdf")
    assert out.page_count == 2
    out.close()


def test_render_treats_zero_range_as_all_pages(qapp, no_watermark, make_state, tmp_path):
    state = make_state(("one", "two", "three"))
    printer = _printer(tmp_path)
    printer.setFromTo(0, 0)  # what Qt reports for "print all"

    assert _render(printer, state) == []

    out = fitz.open(tmp_path / "out.pdf")
    assert out.page_count == 3
    out.close()


def test_render_clamps_range_to_document(qapp, no_watermark, make_state, tmp_path):
    state = make_state(("one", "two"))
    printer = _printer(tmp_path)
    printer.setFromTo(1, 99)

    assert _render(printer, state) == []

    out = fitz.open(tmp_path / "out.pdf")
    assert out.page_count == 2
    out.close()


def test_page_is_centred_on_the_sheet(qapp, no_watermark, make_state, tmp_path):
    """The painter origin is already the margin corner; adding pageRect().x()
    on top of it shifted every page down and to the right."""
    state = make_state(("only page",))
    page = state.doc[0]
    page.draw_rect(page.rect + (5, 5, -5, -5), color=(1, 0, 0))
    printer = _printer(tmp_path)
    printer.setFromTo(1, 1)

    assert _render(printer, state) == []

    out = fitz.open(tmp_path / "out.pdf")
    page = out[0]
    assert not page.get_images(), "the PDF text and frame should remain vector paths"
    box = next(d["rect"] for d in page.get_drawings() if d["color"] == (1, 0, 0))
    left, right = box.x0, page.rect.width - box.x1
    top, bottom = box.y0, page.rect.height - box.y1
    out.close()

    assert left == pytest.approx(right, abs=1.0)
    assert top == pytest.approx(bottom, abs=1.0)


def _sheet(tmp_path, width, height):
    printer = _printer(tmp_path)
    printer.setPageSize(QPageSize(QSizeF(width, height), QPageSize.Unit.Point))
    printer.setFullPage(True)
    printer.setResolution(288)
    return printer


@pytest.mark.parametrize(("sizing", "percent", "length"), [
    ("actual", 100, 72), ("custom", 50, 36), ("custom", 125, 90),
])
def test_vector_ruler_has_requested_physical_length(qapp, no_watermark, make_state, tmp_path,
                                                    sizing, percent, length):
    state = make_state(("scale drawing",))
    state.doc[0].draw_line((250, 350), (322, 350), color=(1, 0, 0))
    options = print_dialog.PrintOptions(sizing, percent, auto_rotate=False)
    assert _render(_sheet(tmp_path, 420, 500), state, options) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        page = output[0]
        assert not page.get_images()
        line = next(d["rect"] for d in page.get_drawings() if d["color"] == (1, 0, 0))
        assert line.width == pytest.approx(length, abs=.25)


def test_auto_rotate_and_poster_across_sheets(qapp, no_watermark, make_state, tmp_path):
    state = make_state(("landscape",))
    state.new_blank(width=400, height=200)
    page = state.doc[0]
    page.draw_line((10, 100), (390, 100), color=(1, 0, 0))
    printer = _sheet(tmp_path, 200, 400)
    assert _render(printer, state, print_dialog.PrintOptions("actual")) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        line = next(d["rect"] for d in output[0].get_drawings() if d["color"] == (1, 0, 0))
        assert line.height == pytest.approx(380, abs=.25)
    options = print_dialog.PrintOptions("poster", auto_rotate=False)
    assert _render(printer, state, options) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        assert len(output) == 2
        for index, page in enumerate(output):
            pix = page.get_pixmap()
            assert min(pix.pixel(100, 100)[1:]) < 180
            assert pix.pixel(2 if index == 0 else 198, 100) == (255, 255, 255)


def test_complex_page_is_clipped_and_raster_tiles_are_bounded(qapp, no_watermark, make_state,
                                                              tmp_path, monkeypatch):
    monkeypatch.setattr(print_dialog, "TILE_PIXELS", 256)
    state = make_state(("complex",))
    page = state.doc[0]
    page.set_cropbox(fitz.Rect(0, 0, 200, 200))
    stream = state.doc.get_new_xref()
    state.doc.update_object(stream, "<<>>")
    state.doc.update_stream(stream, b"q 60 652 80 80 re W n 1 0 0 rg 0 0 612 792 re f Q")
    page.set_contents(stream)
    assert print_dialog._vector_page(page) is None
    assert _render(_sheet(tmp_path, 200, 200), state) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        images = output[0].get_images()
        assert len(images) > 1
        assert all(max(image[2:4]) <= 257 for image in images)
        pix = output[0].get_pixmap()
        assert pix.pixel(100, 100) == (255, 0, 0)
        assert pix.pixel(30, 30) == (255, 255, 255)


@pytest.mark.parametrize(("mode", "body", "markup"), [
    ("markups", True, True), ("document", True, False), ("fields", False, False),
])
def test_content_modes_keep_fields_and_leave_original_untouched(qapp, no_watermark, make_state,
                                                                tmp_path, mode, body, markup):
    state = make_state(("form",))
    page = state.doc[0]
    page.draw_rect(fitz.Rect(50, 140, 100, 190), fill=(1, 0, 0))
    annotation = page.add_rect_annot(fitz.Rect(150, 140, 200, 190))
    annotation.set_colors(fill=(0, 1, 0))
    annotation.update()
    field = fitz.Widget()
    field.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    field.field_name = "Name"
    field.field_value = "ABC"
    field.rect = fitz.Rect(250, 140, 350, 190)
    field.fill_color = (0, 0, 1)
    page.add_widget(field)
    printer = _sheet(tmp_path, 612, 792)
    assert _render(printer, state, print_dialog.PrintOptions("actual", content=mode)) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        pix = output[0].get_pixmap()
        assert (pix.pixel(80, 165) == (255, 0, 0)) == body
        assert (pix.pixel(180, 165) == (0, 255, 0)) == markup
        assert pix.pixel(345, 146) == (0, 0, 255)
    assert list(page.annots()) and next(page.widgets()).field_value == "ABC"


def test_render_reports_failures_instead_of_raising(qapp, no_watermark, tmp_path):
    """Anything escaping this function aborts the process under PyQt."""
    class Broken:
        is_open = True
        display_name = "broken.pdf"
        page_count = 2

        @property
        def doc(self):
            raise RuntimeError("page tree is corrupt")

    printer = _printer(tmp_path, "broken.pdf")
    printer.setFromTo(1, 2)

    errors = _render(printer, Broken())

    assert errors and "page tree is corrupt" in errors[0]


def test_low_quality_print_permission_keeps_drawing_raster(qapp, no_watermark, make_state, tmp_path):
    state = make_state(("restricted",))
    state.owner_access = False
    state.permissions = fitz.PDF_PERM_PRINT
    assert _render(_sheet(tmp_path, 612, 792), state) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        images = output[0].get_image_info()
        assert images
        for image in images:
            width = fitz.Rect(image["bbox"]).width
            assert image["width"] / width * 72 <= 151


def test_print_dialog_controls_build_the_options(qapp, make_state, monkeypatch):
    monkeypatch.setattr(print_dialog, "get_settings",
                        lambda: {"watermark_on_print": "", "print_last": {}})
    state = make_state(("one", "two", "three", "four", "five"))
    dialog = print_dialog.PrintDialog(None, state, selected_pages=[1, 3])
    try:
        # The selected thumbnails are offered, and chosen, first.
        assert dialog.pages_selected is not None and dialog.options().pages == (1, 3)
        dialog.pages_range.setChecked(True)
        dialog.range_edit.setText("2-4")
        dialog.subset.setCurrentIndex(dialog.subset.findData("even"))
        dialog.reverse.setChecked(True)
        dialog.size_buttons["custom"].setChecked(True)
        dialog.custom_scale.setValue(50)
        dialog.orientation.setCurrentIndex(dialog.orientation.findData("portrait"))
        dialog.content.setCurrentIndex(dialog.content.findData("fields"))
        options = dialog.options()
        assert (options.sizing, options.percent, options.auto_rotate, options.content) == \
            ("custom", 50, False, "fields")
        assert options.pages == (1, 2, 3) and options.subset == "even" and options.reverse
        pages, sheets = dialog.sheet_plan(options)
        assert pages == [3, 1] and len(sheets) == 2     # pages 4 and 2, back to front

        dialog._mode_changed("multiple")
        dialog.per_sheet.setCurrentIndex(dialog.per_sheet.findText("4"))
        assert dialog.options().mode == "multiple" and dialog.options().per_sheet == (2, 2)
        dialog.per_sheet.setCurrentIndex(dialog.per_sheet.findText("Custom"))
        dialog.cols.setValue(3)
        dialog.rows.setValue(1)
        assert dialog.options().per_sheet == (3, 1)

        dialog.range_edit.setText("9")
        dialog._update_preview()
        assert not dialog.print_button.isEnabled() and dialog.range_error.text()
    finally:
        dialog.deleteLater()


def test_booklet_turns_on_two_sided_short_edge_when_the_printer_can(qapp, make_state, monkeypatch):
    monkeypatch.setattr(print_dialog, "get_settings",
                        lambda: {"watermark_on_print": "", "print_last": {}})
    dialog = print_dialog.PrintDialog(None, make_state(("a", "b", "c", "d")))
    try:
        dialog._mode_changed("booklet")
        if dialog.duplex.isEnabled():
            assert dialog.duplex.isChecked() and dialog.duplex_edge.currentData() == "short"
        else:
            assert not dialog.duplex.isChecked()
        assert dialog.options().mode == "booklet"
        assert len(dialog.sheet_plan()[1]) == 2          # 4 pages: front and back of one sheet
    finally:
        dialog.deleteLater()


def _colored_page_state(make_state, count):
    state = make_state(tuple(f"page {n}" for n in range(1, count + 1)))
    colors = [(1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0)]
    for index in range(count):
        page = state.doc[index]
        page.draw_rect(page.rect + (40, 40, -40, -40), fill=colors[index % 4], color=None)
    return state


def test_four_pages_on_one_sheet_in_reading_order(qapp, no_watermark, make_state, tmp_path):
    state = _colored_page_state(make_state, 4)
    options = print_dialog.PrintOptions(mode="multiple", per_sheet=(2, 2), pages=(0, 1, 2, 3))
    assert _render(_sheet(tmp_path, 612, 792), state, options) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        assert output.page_count == 1
        pix = output[0].get_pixmap()
        quarter = lambda x, y: pix.pixel(int(pix.width * x), int(pix.height * y))
        assert quarter(.25, .25) == (255, 0, 0)          # 1 top left
        assert quarter(.75, .25) == (0, 255, 0)          # 2 top right
        assert quarter(.25, .75) == (0, 0, 255)          # 3 bottom left
        assert quarter(.75, .75) == (255, 255, 0)        # 4 bottom right


def test_booklet_and_odd_pages_choose_the_right_sheets(qapp, no_watermark, make_state, tmp_path):
    state = _colored_page_state(make_state, 4)
    booklet = print_dialog.PrintOptions(mode="booklet", pages=(0, 1, 2, 3))
    assert _render(_sheet(tmp_path, 612, 792), state, booklet) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        assert output.page_count == 2                    # front and back
    fronts = print_dialog.PrintOptions(mode="booklet", pages=(0, 1, 2, 3), booklet_subset="front")
    assert _render(_sheet(tmp_path, 612, 792), state, fronts) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        assert output.page_count == 1
    odd = print_dialog.PrintOptions(pages=(0, 1, 2, 3), subset="odd", reverse=True)
    assert _render(_sheet(tmp_path, 612, 792), state, odd) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        assert output.page_count == 2
        first = output[0].get_pixmap().pixel(306, 396)
        assert first == (0, 0, 255)                      # page 3 first, then page 1


def test_grayscale_and_save_ink(qapp, no_watermark, make_state, tmp_path):
    state = _colored_page_state(make_state, 1)
    gray = print_dialog.PrintOptions(grayscale=True, pages=(0,))
    assert _render(_sheet(tmp_path, 612, 792), state, gray) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        red, green, blue = output[0].get_pixmap().pixel(306, 396)
        assert red == green == blue                      # no color left
    light = print_dialog.PrintOptions("actual", pages=(0,), save_ink=True)
    assert _render(_sheet(tmp_path, 612, 792), state, light) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        red, green, blue = output[0].get_pixmap().pixel(306, 396)
        assert red > 250 and 60 < green < 140            # red, but lighter


def test_document_and_stamps_drops_other_markups(qapp, no_watermark, make_state, tmp_path):
    state = make_state(("stamped",))
    page = state.doc[0]
    stamp = page.add_stamp_annot(fitz.Rect(50, 140, 250, 200), stamp=0)
    stamp.update()
    box = page.add_rect_annot(fitz.Rect(300, 140, 350, 190))
    box.set_colors(fill=(0, 1, 0))
    box.update()
    options = print_dialog.PrintOptions("actual", content="stamps", pages=(0,))
    assert _render(_sheet(tmp_path, 612, 792), state, options) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        pix = output[0].get_pixmap()
        assert pix.pixel(325, 165) != (0, 255, 0)        # the green box is left out
        assert any(pix.pixel(x, 170) != (255, 255, 255) for x in range(60, 240, 4))
    assert len(list(page.annots())) == 2                 # the open PDF keeps both


def test_page_info_and_poster_marks_print(qapp, no_watermark, make_state, tmp_path):
    def inked(pix, x0, y0, x1, y1):
        return any(pix.pixel(x, y) != (255, 255, 255)
                   for x in range(x0, x1, 2) for y in range(y0, y1, 2))

    state = make_state(("info",))
    plain = print_dialog.PrintOptions(pages=(0,))
    assert _render(_sheet(tmp_path, 612, 792), state, plain) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        assert not inked(output[0].get_pixmap(), 200, 780, 412, 792)
    options = print_dialog.PrintOptions(pages=(0,), page_info=True)
    assert _render(_sheet(tmp_path, 612, 792), state, options) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        # The page shrinks to leave a band for the file name, page and date.
        assert inked(output[0].get_pixmap(), 200, 780, 412, 792)
    poster = print_dialog.PrintOptions(mode="poster", percent=200, pages=(0,), labels=True,
                                       cut_marks=True, overlap=36)
    assert _render(_sheet(tmp_path, 612, 792), state, poster) == []
    with fitz.open(tmp_path / "out.pdf") as output:
        assert output.page_count >= 4
        pix = output[0].get_pixmap()
        assert inked(pix, 18, 2, 300, 16)                # the label
        assert inked(pix, 0, 17, 16, 19)                 # a cut mark beside the corner


def test_watermark_render_path_is_exercised(qapp, make_state, tmp_path, monkeypatch):
    monkeypatch.setattr(print_dialog, "get_settings",
                        lambda: {"watermark_on_print": "CONFIDENTIAL"})
    state = make_state(("one",))
    printer = _printer(tmp_path, "wm.pdf")
    printer.setFromTo(1, 1)

    assert _render(printer, state) == []
    assert (tmp_path / "wm.pdf").exists()
