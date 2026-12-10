"""Editing text should do what a person expects, on any kind of PDF."""
import io
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path

import fitz
import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from app.editor import fonts
from app.editor.content_editor import replace_text, text_at, text_blocks
from app.editor.paragraph_editor import ParagraphEditor
from app.viewer.pdf_canvas import Tool
from test_inline_text_editing import activate, editor_window, page_position
from test_window_layout_state import qt_app, window

PARAGRAPH = ("This is a wrapped paragraph that runs over several lines so that we can see what happens "
             "to all of the other lines when somebody inserts a few words into the middle of it.")
WINDOWS_FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"


def edited(data, block, text, page=0, **options):
    return fitz.open(stream=replace_text(data, page, block, text, grow=True, **options), filetype="pdf")


def block_with(page, text):
    return next(b for b in text_blocks(page) if text in b.text)


# ------------------------------------------------------------- paragraphs
def test_wrapped_lines_are_one_flowing_paragraph():
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_textbox((72, 72, 320, 300), PARAGRAPH, fontsize=12)
        block, = text_blocks(page)
        assert block.text == PARAGRAPH and block.soft_wrapped and len(block.lines) > 2
        with edited(doc.tobytes(), block, PARAGRAPH.replace("several lines", "quite a few more lines")) as out:
            again, = text_blocks(out[0])
            assert again.text == PARAGRAPH.replace("several lines", "quite a few more lines")
            assert again.rect[2] <= 325     # reflowed inside the same width


def test_address_lines_and_table_cells_stay_separate():
    with fitz.open() as doc:
        page = doc.new_page()
        for i, line in enumerate(("Acme Corporation", "12 Main Street", "Springfield")):
            page.insert_text((72, 80 + 15 * i), line, fontsize=12)
        for x, text in ((72, "Widget"), (250, "12"), (400, "1,250")):
            page.insert_text((x, 300), text, fontsize=12)
        assert block_with(page, "Acme").text == "Acme Corporation\n12 Main Street\nSpringfield"
        cell = block_with(page, "Widget")
        assert cell.text == "Widget"
        with edited(doc.tobytes(), cell, "Large widget") as out:
            words = {w[4]: w for w in out[0].get_text("words")}
            assert words["12"][0] == pytest.approx(250, abs=1) and words["1,250"][0] == pytest.approx(400, abs=1)
            assert words["Large"][3] == pytest.approx(words["12"][3], abs=1)


def test_centered_heading_and_right_aligned_numbers_keep_their_alignment():
    with fitz.open() as doc:
        page = doc.new_page(width=600)
        page.insert_textbox((50, 60, 550, 100), "Annual report", fontsize=20, align=1)
        page.insert_text((50, 140), "Body text that begins at the left margin of the page.")
        for y, number in ((300, "5"), (320, "1,250"), (340, "87")):
            page.insert_text((500 - fitz.get_text_length(number), y), number)
        data = doc.tobytes()
        with edited(data, block_with(page, "Annual"), "Annual report and accounts") as out:
            x0, _, x1, _ = block_with(out[0], "Annual").rect
            assert (x0 + x1) / 2 == pytest.approx(300, abs=1.5)
        with edited(data, text_at(page, (495, 296)), "12,345") as out:
            assert block_with(out[0], "12,345").rect[2] == pytest.approx(500, abs=1)


def test_letter_spaced_titles_stay_spaced():
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 100), "TITLE", fontsize=20)
        xref = page.get_contents()[0]
        doc.update_stream(xref, doc.xref_stream(xref).replace(b"BT", b"BT 2.5 Tc"))
        page = doc.reload_page(page)
        width = page.search_for("TITLE")[0].width
        with edited(doc.tobytes(), text_blocks(page)[0], "TITLES") as out:
            assert text_blocks(out[0])[0].text == "TITLES"
            assert out[0].search_for("TITLE")[0].width == pytest.approx(width, abs=1.5)


def test_bullets_and_numbers_stay_where_they_are():
    with fitz.open() as doc:
        page = doc.new_page()
        for y, marker in ((100, "1."), (140, "\u2022")):
            page.insert_text((60, y), marker, fontsize=11)
            page.insert_text((80, y), "A point that continues onto", fontsize=11)
            page.insert_text((80, y + 14), "another line below it.", fontsize=11)
        text = [b.text for b in text_blocks(page)]
        assert text.count("A point that continues onto another line below it.") == 2
        block = text_at(page, (120, 96))
        with edited(doc.tobytes(), block, "A short point.") as out:
            assert out[0].search_for("1.")[0].x0 == pytest.approx(60, abs=1)
            assert out[0].search_for("A short")[0].x0 == pytest.approx(80, abs=1)


def test_unchanged_lines_keep_their_breaks_and_positions():
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_textbox((72, 72, 320, 300), PARAGRAPH, fontsize=12, align=3)
        block, = text_blocks(page)
        assert block.align == "justify"
        before = [w[:5] for w in page.get_text("words")]
        first = len(block.lines[0][1].split())
        with edited(doc.tobytes(), block, PARAGRAPH.replace("middle of it", "middle of all this")) as out:
            after = [w[:5] for w in out[0].get_text("words")]
        for old, new in zip(before[:2 * first], after):
            assert new[4] == old[4] and new[:4] == pytest.approx(old[:4], abs=.6)


# ------------------------------------------------------------------ typing
def test_adding_a_word_to_one_line_just_makes_it_longer():
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 100), "Invoice", fontsize=14)
        with edited(doc.tobytes(), text_blocks(page)[0], "Invoice for services") as out:
            block, = text_blocks(out[0])
            assert len(block.lines) == 1 and block.text == "Invoice for services"


def test_curly_quotes_and_dashes_survive():
    text = "It\u2019s \u201cquoted\u201d \u2014 caf\u00e9 \u20ac5 \u2026"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 100), "Plain text", fontsize=12, fontname="tiro")
        with edited(doc.tobytes(), text_blocks(page)[0], text) as out:
            assert out[0].get_text().strip() == text


def test_letters_missing_from_an_embedded_subset_are_still_typed():
    source = WINDOWS_FONTS / "arial.ttf"
    if not source.exists():
        pytest.skip("Windows reference fonts unavailable")
    from fontTools import subset
    options = subset.Options()
    options.retain_gids = True
    options.name_IDs = ["*"]
    font = subset.load_font(str(source), options)
    subsetter = subset.Subsetter(options)
    subsetter.populate(text="Helo wrd")
    subsetter.subset(font)
    buffer = io.BytesIO()
    subset.save_font(font, buffer, options)
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_font(fontname="Sub", fontbuffer=buffer.getvalue())
        page.insert_text((72, 100), "Hello world", fontname="Sub", fontsize=12)
        with edited(doc.tobytes(), text_blocks(page)[0], "Hello big zany world") as out:
            assert out[0].get_text().strip() == "Hello big zany world"
            assert all("Arial" in s["font"] for b in out[0].get_text("dict")["blocks"]
                       for line in b["lines"] for s in line["spans"])
            # The fallback is trimmed, so one letter does not embed a whole font.
            assert len(out.tobytes(garbage=4, deflate=True)) < 120_000
            # The result can be edited again.
            with edited(out.tobytes(), text_blocks(out[0])[0], "Hello quick zany world") as twice:
                assert twice[0].get_text().strip() == "Hello quick zany world"


def test_hyperlinks_comments_and_fields_survive_an_edit():
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 100), "Visit our website today", fontsize=12)
        page.insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(100, 88, 180, 104), "uri": "https://example.com"})
        page.add_highlight_annot(fitz.Rect(72, 88, 120, 104))
        page = doc.reload_page(page)
        with edited(doc.tobytes(), text_blocks(page)[0], "Visit our new website today") as out:
            assert [l["uri"] for l in out[0].get_links()] == ["https://example.com"]
            assert [a.type[1] for a in out[0].annots()] == ["Highlight"]
            assert "new website" in out[0].get_text()


def test_tagged_text_is_edited_and_stays_in_its_element():
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 100), "First tagged line", fontsize=12)
        page.insert_text((72, 200), "Second tagged line", fontsize=12)
        streams = page.get_contents()
        for mark, xref in enumerate(streams):
            doc.update_stream(xref, b"/P <</MCID %d /ActualText (stale %d)>> BDC\n" % (mark, mark)
                              + doc.xref_stream(xref) + b"\nEMC")
        root, parents, first, second = (doc.get_new_xref() for _ in range(4))
        doc.update_object(first, f"<</Type/StructElem/S/P/P {root} 0 R/Pg {page.xref} 0 R/K 0/ActualText(stale)>>")
        doc.update_object(second, f"<</Type/StructElem/S/P/P {root} 0 R/Pg {page.xref} 0 R/K [1]>>")
        doc.update_object(parents, f"<</Nums[0 [{first} 0 R {second} 0 R]]>>")
        holder = doc.get_new_xref()
        doc.update_object(holder, f"[{first} 0 R {second} 0 R]")
        doc.update_object(parents, f"<</Nums[0 {holder} 0 R]>>")
        doc.update_object(root, f"<</Type/StructTreeRoot/K[{first} 0 R {second} 0 R]/ParentTree {parents} 0 R>>")
        doc.xref_set_key(doc.pdf_catalog(), "StructTreeRoot", f"{root} 0 R")
        doc.xref_set_key(page.xref, "StructParents", "0")
        data = doc.tobytes()
    with fitz.open(stream=data, filetype="pdf") as doc:
        # ActualText replaces the words in ordinary extraction, not for editing.
        block = block_with(doc[0], "First tagged line")
        with edited(data, block, "Reworded tagged line") as out:
            assert "Reworded tagged line" in out[0].get_text()
            assert "stale 0" not in out[0].get_text()
            root = int(out.xref_get_key(out.pdf_catalog(), "StructTreeRoot")[1].split()[0])
            kids = out.xref_get_key(root, "K")[1]
            element = int(kids.strip("[]").split()[0])
            assert out.xref_get_key(element, "K")[1].replace(" ", "") == "[02]"
            assert out.xref_get_key(element, "ActualText")[0] == "null"
            assert b"/MCID 2" in out[0].read_contents()


def test_text_grows_upward_at_the_foot_of_a_page_and_shrinks_only_if_asked():
    with fitz.open() as doc:
        page = doc.new_page(width=400, height=300)
        page.insert_text((40, 290), "Footer", fontsize=10)
        page.insert_text((40, 60), "Heading", fontsize=14)
        page.insert_text((40, 84), "Text directly below the heading", fontsize=14)
        data = doc.tobytes()
        with edited(data, block_with(page, "Footer"), "Footer " * 40) as out:
            assert out[0].get_text().split().count("Footer") == 40
            assert all(out[0].rect.contains(fitz.Rect(w[:4])) for w in out[0].get_text("words"))
        editor = ParagraphEditor(page, block_with(page, "Heading"))
        plan = editor.plan("Heading that is much too long to stay on one line of this page")
        assert plan.covers and plan.scale == 1
        assert editor.plan("Heading that is much too long to stay on one line of this page", fit=True).scale < 1


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_edits_stay_put_on_rotated_and_cropped_pages(rotation):
    with fitz.open() as doc:
        page = doc.new_page(width=500, height=600)
        page.insert_text((120, 200), "Original words", fontsize=14)
        page.set_cropbox(fitz.Rect(40, 60, 480, 560))
        page.set_rotation(rotation)
        block, = text_blocks(page)
        with edited(doc.tobytes(), block, "Original words here") as out:
            assert out[0].rotation == rotation
            again, = text_blocks(out[0])
            assert again.text == "Original words here"
            assert again.rect[:2] == pytest.approx(block.rect[:2], abs=1)


def test_font_names_resolve_to_the_right_kind_of_font():
    assert fonts.split_name("TimesNewRomanPS-BoldItalicMT") == ("timesnewroman", True, True)
    assert fonts.split_name("ABCDEF+Calibri") == ("calibri", False, False)
    assert fonts.split_name("ArialMT") == ("arial", False, False)
    assert fonts.generic_family("HelveticaNeueLTStd-Roman", 4) == "helv"   # flagged serif, but is not
    assert fonts.generic_family("Garamond-Light") == "tiro"
    assert fonts.generic_family("Consolas") == "cour"


# ------------------------------------------------------------ on the page
def test_hover_outlines_and_word_and_paragraph_clicks(editor_window, qt_app):
    win = editor_window
    canvas = win.current_canvas()
    assert canvas._outline_items[0], "editable text is outlined as soon as the tool is chosen"
    where = page_position(canvas, (80, 96))
    canvas.hover_edit_text(canvas.mapToScene(where))
    assert canvas._hover_item is not None
    QTest.mouseDClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=where)
    session = canvas.inline_editor
    assert session.editor.textCursor().selectedText() == "Alpha"
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=where)
    assert session.editor.textCursor().selectedText() == "Alpha bravo charlie"
    QTest.keyClicks(canvas.viewport(), "x")
    assert session.text() == "x"


def test_typing_inserts_where_clicked_and_undo_button_steps_back(editor_window):
    win = editor_window
    session = activate(win)
    canvas = win.current_canvas()
    cursor = session.editor.textCursor()
    cursor.setPosition(5)
    session.editor.setTextCursor(cursor)
    QTest.keyClicks(canvas.viewport(), "Q")
    assert session.text() == "AlphaQ bravo charlie"
    win.undo()
    assert session.text() == "Alpha bravo charlie" and not session.closed
    win.redo()
    assert session.text() == "AlphaQ bravo charlie"
    assert session.finish()
    assert "AlphaQ bravo charlie" in win.current_state().doc[0].get_text()


def test_home_end_and_arrows_follow_the_lines_on_the_page(editor_window):
    win = editor_window
    state = win.current_state()
    with fitz.open() as doc:
        doc.new_page().insert_textbox((72, 72, 320, 300), PARAGRAPH, fontsize=12)
        state.load_bytes(doc.tobytes())
    win.editing.edit_at(0, fitz.Point(100, 84), "text")
    session = win.current_canvas().inline_editor
    cursor = session.editor.textCursor()
    cursor.setPosition(4)
    session.editor.setTextCursor(cursor)
    line = session.plan.layout.lines[1]
    QTest.keyClick(session.editor, Qt.Key.Key_Down)
    assert line.start <= session.editor.textCursor().position() < line.stop
    QTest.keyClick(session.editor, Qt.Key.Key_Home)
    assert session.editor.textCursor().position() == line.start
    QTest.keyClick(session.editor, Qt.Key.Key_End)
    assert session.editor.textCursor().position() == line.stop - 1
    QTest.keyClick(session.editor, Qt.Key.Key_Up, Qt.KeyboardModifier.ShiftModifier)
    assert session.editor.textCursor().hasSelection()


def test_bold_color_and_size_apply_to_the_selected_word_only(editor_window):
    win = editor_window
    session = activate(win)
    cursor = session.editor.textCursor()
    cursor.setPosition(6)
    cursor.setPosition(11, cursor.MoveMode.KeepAnchor)
    session.editor.setTextCursor(cursor)
    session.panel.bold.click()
    session.apply_format(color=0xCC0000)
    assert session.panel.bold.isChecked()
    assert session.finish()
    spans = [s for b in win.current_state().doc[0].get_text("dict")["blocks"] for line in b["lines"] for s in line["spans"]]
    styles = {s["text"].strip(): (s["font"], s["color"]) for s in spans}
    assert styles["bravo"] == ("Helvetica-Bold", 0xCC0000)
    assert styles["Alpha"] == ("Helvetica", 0) and styles["charlie"] == ("Helvetica", 0)


def test_bold_original_can_be_made_plain(editor_window):
    win = editor_window
    with fitz.open() as doc:
        doc.new_page().insert_text((72, 100), "Bold heading", fontsize=14, fontname="hebo")
        win.current_state().load_bytes(doc.tobytes())
    session = activate(win)
    assert session.panel.bold.isChecked()
    session.toggle("bold")
    assert session.finish()
    span = win.current_state().doc[0].get_text("dict")["blocks"][0]["lines"][0]["spans"][0]
    assert "Bold" not in span["font"] and span["text"] == "Bold heading"


def test_dragging_the_frame_moves_and_narrows_the_text(editor_window, qt_app):
    win = editor_window
    session = activate(win)
    canvas, zoom = win.current_canvas(), win.current_canvas().zoom
    before = session.rect
    grip = session.proxy.mapToScene(QPointF(session.rect.width / 2, -4 / zoom))
    assert session.handle_at(grip) == "move"
    start = canvas.mapFromScene(grip)
    end = canvas.mapFromScene(grip + QPointF(40 * zoom, 60 * zoom))
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas.viewport(), end)
    session.drag_to(canvas.mapToScene(end))
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert session.rect.x0 == pytest.approx(before.x0 + 40, abs=1.5)
    assert session.rect.y0 == pytest.approx(before.y0 + 60, abs=1.5)
    edge = session.proxy.mapToScene(QPointF(session.rect.width + 4 / zoom, session.rect.height / 2))
    assert session.handle_at(edge) == "right"
    session.begin_drag("right", edge)
    session.drag_to(edge - QPointF(60 * zoom, 0))
    session.end_drag()
    assert len(session.plan.layout.lines) > 1
    assert session.finish()
    block, = text_blocks(win.current_state().doc[0])
    assert block.rect[0] == pytest.approx(before.x0 + 40, abs=1.5) and len(block.lines) > 1


def test_shrink_to_fit_is_offered_when_text_runs_into_other_text(editor_window):
    win = editor_window
    with fitz.open() as doc:
        page = doc.new_page(width=400, height=300)
        page.insert_text((40, 60), "Heading", fontsize=14)
        page.insert_text((40, 84), "Text directly below the heading", fontsize=14)
        win.current_state().load_bytes(doc.tobytes())
    win.editing.edit_at(0, fitz.Point(50, 56), "text")
    session = win.current_canvas().inline_editor
    session.editor.selectAll()
    session.editor.insertPlainText("Heading that is much too long to stay on one line here")
    assert session.plan.covers and not session.panel.shrink.isHidden()
    session.panel.shrink.click()
    assert not session.plan.covers and session.panel.shrink.isHidden()
    assert session.finish()


def test_clicking_empty_space_offers_to_add_text(editor_window):
    win = editor_window
    canvas = win.current_canvas()
    asked = []
    # Edit text adds real page text here, as Acrobat's Edit PDF ▸ Add Text does.
    win.on_add_text_requested = lambda page, rect: asked.append((page, fitz.Rect(rect)))
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=page_position(canvas, (200, 300)))
    button, = canvas._click_hint.buttons()
    assert canvas._click_hint.isVisible() and button.text() == "Add text here"
    button.click()
    assert asked and asked[0][0] == 0 and asked[0][1].x0 == pytest.approx(200, abs=1)
    assert not canvas._click_hint.isVisible()


def test_added_text_boxes_open_from_the_edit_text_tool(editor_window):
    win = editor_window
    state, opened = win.current_state(), []
    annot = state.doc[0].add_freetext_annot(fitz.Rect(200, 300, 360, 340), "A text box")
    xref = annot.xref
    state.mark_modified()
    win.on_textbox_edit_requested = lambda page, number: opened.append((page, number))
    win.editing.edit_at(0, fitz.Point(250, 320), "text")
    assert opened == [(0, xref)]


def test_emoji_and_accents_keep_caret_positions_right(editor_window):
    session = activate(editor_window)
    session.editor.selectAll()
    session.editor.insertPlainText("caf\u00e9 \U0001F600 ok")
    if not session.plan.layout.lines:
        pytest.skip("No installed font has this emoji")
    assert session.to_index(session.length()) == len("caf\u00e9 \U0001F600 ok")
    assert session.editor.textCursor().position() == session.length()
    session.cancel()
