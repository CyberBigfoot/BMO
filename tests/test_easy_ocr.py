"""Recognizing a scan and editing its words, from noticing it to the saved page."""
import io
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import time

import fitz
import numpy as np
import pytest
from PIL import Image, ImageFilter
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from app.editor import scan_text, scans
from app.editor.content_editor import replace_text, text_blocks
from app.tools.ocr import ocr_to_bytes, scanned_pages
from app.ui.dialogs.ocr_dialog import OcrDialog, parse_pages
from app.viewer.pdf_canvas import Tool
from test_inline_text_editing import page_position
from test_window_layout_state import qt_app, window

LETTER = "Thank you for your order of 12 widgets. Payment is due within thirty days of receipt."


def scan_page(turn=0, shade=True):
    """A shaded, slightly blurred picture of a letter, as a scanner makes it."""
    with fitz.open() as drawing:
        page = drawing.new_page()
        page.insert_textbox((72, 72, 420, 160), LETTER, fontname="tiro", fontsize=13)
        page.insert_text((72, 300), "INVOICE 4471", fontname="hebo", fontsize=22)
        for x, text in ((72, "Widget"), (250, "Quantity"), (400, "Price")):
            page.insert_text((x, 380), text, fontsize=12)
        pix = page.get_pixmap(dpi=150)
    pixels = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width, 3).astype(float)
    if shade:
        pixels = pixels * .85 + 30 - np.linspace(0, 25, pix.width)[None, :, None]
    image = Image.fromarray(np.clip(pixels, 0, 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(.5))
    image = image.rotate(turn, expand=True)
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=85)
    doc = fitz.open()
    page = doc.new_page(width=image.width * 72 / 150, height=image.height * 72 / 150)
    page.insert_image(page.rect, stream=buffer.getvalue())
    return doc


@pytest.fixture(scope="module")
def recognized():
    with scan_page() as doc:
        data, count = ocr_to_bytes(doc, dpi=200)
    assert count == 1
    return data


@pytest.fixture
def scan_window(window, qt_app, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)

    def no_dialog(*args, **kwargs):
        pytest.fail("Recognizing text must not interrupt with a message box")
    for kind in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, kind, no_dialog)
    win, _ = window({"check_for_updates": False, "auto_save_interval": 0, "recovery_interval": 0})
    path = tmp_path / "Scanned letter.pdf"
    with scan_page() as doc:
        doc.save(path)
    assert win.open_path(str(path))
    qt_app.processEvents()
    yield win
    for i in range(win.tabs.count()):
        canvas = win.tabs.widget(i).canvas
        if canvas.inline_editor:
            canvas.inline_editor.cancel()


def finish_jobs(win):
    deadline = time.monotonic() + 60
    while win._jobs and time.monotonic() < deadline:
        QApplication.processEvents()
        time.sleep(.01)
    for _ in range(5):
        QApplication.processEvents()
    assert not win._jobs


# ------------------------------------------------------------- recognition
def test_headings_and_paragraphs_are_found(recognized):
    with fitz.open(stream=recognized, filetype="pdf") as doc:
        text = [b.text for b in text_blocks(doc[0])]
        assert LETTER in text, "wrapped lines become one paragraph"
        assert "INVOICE 4471" in text, "a heading on its own is not skipped"
        assert {"Widget", "Quantity", "Price"} <= set(text)
        assert all(b.invisible for b in text_blocks(doc[0]))
        assert not scanned_pages(doc)


@pytest.mark.parametrize("turn,rotation", [(90, 90), (180, 180), (270, 270), (0, 90), (90, 0)])
def test_scans_are_read_upright_whichever_way_they_are_stored(turn, rotation):
    with scan_page(turn, shade=False) as doc:
        doc[0].set_rotation(rotation)
        before = doc[0].get_pixmap().samples
        data, count = ocr_to_bytes(doc, dpi=150)
    with fitz.open(stream=data, filetype="pdf") as out:
        assert count == 1 and out[0].rotation == rotation
        assert "INVOICE" in out[0].get_text() and "Payment is due" in out[0].get_text().replace("\n", " ")
        assert out[0].get_pixmap().samples == before


def test_only_the_chosen_pages_are_read():
    with scan_page() as doc:
        with scan_page() as more:
            doc.insert_pdf(more)
        doc.new_page().insert_text((72, 72), "Typed page")
        assert scanned_pages(doc) == [0, 1]
        data, count = ocr_to_bytes(doc, dpi=150, pages=[1])
    with fitz.open(stream=data, filetype="pdf") as out:
        assert count == 1 and not out[0].get_text().strip() and "INVOICE" in out[1].get_text()


def test_scans_are_told_apart_from_illustrated_pages(recognized):
    with fitz.open(stream=recognized, filetype="pdf") as doc:
        assert not scans.is_scanned(doc[0]) and not scans.needs_recognition(doc[0])
    with scan_page() as doc:
        doc[0].insert_text((500, 20), "Page 1 of 9")
        assert scans.is_scanned(doc[0]), "a page number on a scan does not hide it"
        picture = doc.extract_image(doc[0].get_images()[0][0])["image"]
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_image(fitz.Rect(40, 40, 555, 400), stream=picture)
        page.insert_textbox((40, 420, 555, 800), "Caption and article text. " * 30)
        assert not scans.is_scanned(page), "no scan notice on an ordinary illustrated page"
        assert scans.needs_recognition(page) and scans.scanned_at(page, (300, 200))
        assert not scans.scanned_at(page, (100, 430))


def test_dialog_chooses_scanned_pages_and_explains_bad_ranges(qt_app, make_state):
    state = make_state()
    with scan_page() as doc:
        state.doc.insert_pdf(doc)
    state.mark_modified()
    dialog = OcrDialog(state=state)
    assert dialog.values() == {"language": "eng", "dpi": 300, "skip_text_pages": False, "pages": [3]}
    dialog.range_choice.setChecked(True)
    dialog.range.setText("2-9")
    dialog.run_button.click()
    assert not dialog.error.isHidden() and not dialog.result()
    dialog.range.setText("1, 3-4")
    assert dialog.values()["pages"] == [0, 2, 3]
    with pytest.raises(ValueError):
        parse_pages("4-2", 5)


# ------------------------------------------------------- editing the page
def test_editing_recognized_text_changes_what_is_printed(recognized):
    with fitz.open(stream=recognized, filetype="pdf") as doc:
        block = next(b for b in text_blocks(doc[0]) if b.text == "INVOICE 4471")
        assert scans.is_scan_text(doc[0], block)
        look = scan_text.appearance(doc[0], block)
        assert look.block.font == "Helvetica-Bold" and look.block.size == pytest.approx(22, abs=1)
        paragraph = next(b for b in text_blocks(doc[0]) if b.text == LETTER)
        letter = scan_text.appearance(doc[0], paragraph)
        assert letter.block.font == "Times-Roman" and letter.block.size == pytest.approx(13, abs=.5)
        clip = fitz.Rect(block.rect) + (-4, -4, 4, 4)
        elsewhere = fitz.Rect(60, 360, 500, 400)
        before, untouched = doc[0].get_pixmap(clip=clip).samples, doc[0].get_pixmap(clip=elsewhere).samples
    data = replace_text(recognized, 0, look.block, "RECEIPT 9902", grow=True, look=look)
    with fitz.open(stream=data, filetype="pdf") as out:
        assert "RECEIPT 9902" in out[0].get_text() and "4471" not in out[0].get_text()
        new = next(b for b in text_blocks(out[0]) if b.text == "RECEIPT 9902")
        assert not new.invisible
        assert new.rect[0] == pytest.approx(block.rect[0], abs=2)
        assert out[0].get_pixmap(clip=clip).samples != before
        assert out[0].get_pixmap(clip=elsewhere).samples == untouched
        # Deleting the words leaves paper, not a ghost of the old letters.
        blank = replace_text(data, 0, new, "", grow=True)
    with fitz.open(stream=blank, filetype="pdf") as out:
        pix = out[0].get_pixmap(clip=fitz.Rect(block.rect), colorspace=fitz.csGRAY)
        values = np.frombuffer(pix.samples, np.uint8)
        assert values.max() - values.min() < 30 and values.min() > 170


def test_searchable_text_can_be_corrected_without_touching_the_picture(recognized):
    with fitz.open(stream=recognized, filetype="pdf") as doc:
        block = next(b for b in text_blocks(doc[0]) if b.text == "INVOICE 4471")
        before = doc[0].get_pixmap().samples
    with fitz.open(stream=replace_text(recognized, 0, block, "INVOICE 4477", grow=True), filetype="pdf") as out:
        assert "INVOICE 4477" in out[0].get_text()
        assert out[0].get_pixmap().samples == before


# ----------------------------------------------------------- in the window
def test_clicking_a_scan_with_edit_text_reads_it_and_starts_editing(scan_window):
    win = scan_window
    canvas, state = win.current_canvas(), win.current_state()
    assert win.current_tab().notice.isVisible()
    assert "scan" in win.current_tab().notice.label.text()
    win.set_tool(Tool.EDIT_TEXT)
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=page_position(canvas, (150, 295)))
    button, = canvas._click_hint.buttons()
    assert button.text() == "Make text editable"
    QTest.mouseClick(button, Qt.MouseButton.LeftButton)
    finish_jobs(win)
    session = canvas.inline_editor
    assert session is not None and session.text() == "INVOICE 4471", "editing continues where the click was"
    assert not win.current_tab().notice.isVisible()
    before = state.doc[0].get_pixmap(clip=fitz.Rect(60, 280, 260, 305)).samples
    session.editor.selectAll()
    QTest.keyClicks(canvas.viewport(), "INVOICE 5000")
    assert session.finish()
    assert "INVOICE 5000" in state.doc[0].get_text()
    assert state.doc[0].get_pixmap(clip=fitz.Rect(60, 280, 260, 305)).samples != before
    # One undo for the wording, one for the recognition.
    assert state.undo() and "4471" in state.doc[0].get_text()
    assert state.undo() and not state.doc[0].get_text().strip()


def test_notice_recognizes_everything_and_offers_the_next_step(scan_window):
    win = scan_window
    notice = win.current_tab().notice
    recognize = notice.buttons()[0]
    assert recognize.text() == "Recognize text"
    QTest.mouseClick(recognize, Qt.MouseButton.LeftButton)
    finish_jobs(win)
    assert "INVOICE" in win.current_state().doc[0].get_text()
    assert notice.isVisible() and "1 page" in notice.label.text()
    assert [b.text() for b in notice.buttons()] == ["Edit text", "Undo"]
    QTest.mouseClick(notice.buttons()[0], Qt.MouseButton.LeftButton)
    assert win.current_canvas().tool == Tool.EDIT_TEXT and not notice.isVisible()


def test_dismissed_notice_stays_away(scan_window):
    win = scan_window
    notice = win.current_tab().notice
    notice.close_button.click()
    win._on_page_changed(0)
    win.current_state().mark_modified()
    assert not notice.isVisible()


def test_panel_can_switch_between_the_page_and_its_searchable_text(scan_window, recognized):
    win = scan_window
    state = win.current_state()
    state.begin_edit()
    state.swap_doc_bytes(recognized)
    state.mark_modified()
    assert not win.current_tab().notice.isVisible()
    win.set_tool(Tool.EDIT_TEXT)
    before = state.doc[0].get_pixmap().samples
    win.editing.edit_at(0, fitz.Point(150, 295), "text")
    session = win.current_canvas().inline_editor
    assert session.look is not None and not session.panel.searchable.isHidden()
    session.panel.searchable.click()
    assert session.look is None and not session.panel.bold.isEnabled()
    session.editor.selectAll()
    session.editor.insertPlainText("INVOICE 4477")
    assert session.finish()
    assert "INVOICE 4477" in state.doc[0].get_text()
    assert state.doc[0].get_pixmap().samples == before


def test_correct_ocr_text_command_starts_in_searchable_mode(scan_window, recognized):
    win = scan_window
    state = win.current_state()
    state.begin_edit()
    state.swap_doc_bytes(recognized)
    state.mark_modified()
    win.ocr.correct_searchable_text()
    win.editing.edit_at(0, fitz.Point(150, 295), "text")
    assert win.current_canvas().inline_editor.searchable_only
    win.current_canvas().inline_editor.cancel()
    win.set_tool(Tool.EDIT_TEXT)
    win.editing.edit_at(0, fitz.Point(150, 295), "text")
    assert not win.current_canvas().inline_editor.searchable_only


def test_nothing_found_and_failures_are_explained_in_place(scan_window):
    from app.state.document_job import JobResult
    win = scan_window
    state, notice = win.current_state(), win.current_tab().notice
    win.ocr._done(state, state.revision, JobResult(payload=(b"x", 0)), [0], None)
    assert notice.isVisible() and "No new text" in notice.label.text()
    win.ocr._done(state, state.revision, JobResult(ok=False, message="Language missing"), [0], None)
    assert "Language missing" in notice.label.text()
    assert [b.text() for b in notice.buttons()] == ["Try again", "Options…"]
    win.ocr._done(state, state.revision - 1, JobResult(payload=(state.snapshot(), 1)), [0], None)
    assert "changed" in notice.label.text() and not state.can_undo
