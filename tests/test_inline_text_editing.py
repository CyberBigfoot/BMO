"""On-page editing: mouse selection, persistence, focus and invalid drafts."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from pathlib import Path
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QFontDatabase, QTextCursor
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox

from app.viewer.pdf_canvas import Tool
from test_window_layout_state import qt_app, window


@pytest.fixture
def editor_window(window, make_pdf, qt_app, monkeypatch):
    if not getattr(qt_app, "_inline_fonts_registered", False):
        for name in ("segoeui.ttf", "arial.ttf", "arialbd.ttf", "times.ttf", "cour.ttf"):
            QFontDatabase.addApplicationFont(str(Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts" / name))
        qt_app._inline_fonts_registered = True
    monkeypatch.setattr(QMessageBox, "question", lambda *a, **k: QMessageBox.StandardButton.Discard)
    def no_dialog(*a, **k):
        pytest.fail("Editing text must not open a dialog")
    monkeypatch.setattr(QMessageBox, "warning", no_dialog)
    from app.ui.dialogs.content_edit_dialog import ContentEditDialog
    monkeypatch.setattr(ContentEditDialog, "exec", no_dialog)
    win, _ = window({"check_for_updates": False, "auto_save_interval": 0})
    win.open_path(str(make_pdf(texts=("Alpha bravo charlie", "Second page text"))))
    win.set_tool(Tool.EDIT_TEXT)
    qt_app.processEvents()
    yield win
    canvas = win.current_canvas()
    if canvas and canvas.inline_editor:
        canvas.inline_editor.cancel()


def page_position(canvas, point, page=0):
    slot = canvas._slots[page]
    point = fitz.Point(point) * canvas.state.doc[page].rotation_matrix
    return canvas.mapFromScene(QPointF(slot.rect.x()+point.x*canvas.zoom,
                                      slot.rect.y()+point.y*canvas.zoom))


def activate(win):
    canvas = win.current_canvas()
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=page_position(canvas, (80, 96)))
    QApplication.processEvents()
    session = canvas.inline_editor
    assert session is not None
    return session


def test_click_places_caret_typing_is_live_and_one_undo(editor_window, qt_app):
    win = editor_window
    session = activate(win)
    canvas, state = win.current_canvas(), win.current_state()
    # A click must never select text that the next key would erase.
    assert not session.editor.textCursor().hasSelection()
    assert 0 < session.editor.textCursor().position() < len("Alpha bravo charlie")
    session.editor.selectAll()
    assert win.right_panel.isVisible()
    assert session.editor.graphicsProxyWidget() is session.proxy
    assert QApplication.activeModalWidget() is None
    # Exercise the actual graphics-view keyboard route, including V/Z tool keys.
    QTest.keyClicks(canvas.viewport(), "Vera")
    QTest.qWait(350)
    assert session.editor.toPlainText() == "Vera"
    assert "Vera" in state.doc[0].get_text()
    assert canvas.tool == Tool.EDIT_TEXT
    assert session.editor.hasFocus()
    QTest.keyClicks(canvas.viewport(), " Z")
    QTest.qWait(350)
    assert "Vera Z" in state.doc[0].get_text()
    assert len(state._undo) == 1
    assert session.finish()
    assert canvas.inline_editor is None
    assert state.undo()
    assert state.doc[0].get_text().strip() == "Alpha bravo charlie"
    assert state.redo()
    assert state.doc[0].get_text().strip() == "Vera Z"


def test_first_drag_selects_a_range_and_typing_preserves_surrounding_text(editor_window):
    win = editor_window
    canvas = win.current_canvas()
    start = page_position(canvas, (72, 96))
    end = page_position(canvas, (102, 96))
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas.viewport(), end)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    session = canvas.inline_editor
    selected = session.editor.textCursor().selectedText()
    assert selected and len(selected) < len(session.block.text)
    before = session.editor.toPlainText()
    cursor = session.editor.textCursor()
    low, high = cursor.selectionStart(), cursor.selectionEnd()
    QTest.keyClicks(canvas.viewport(), "A")
    assert session.editor.toPlainText() == before[:low] + "A" + before[high:]
    assert session.finish()
    assert "charlie" in win.current_state().doc[0].get_text()


def test_existing_editor_supports_manual_selection_and_local_undo(editor_window):
    session = activate(editor_window)
    cursor = session.editor.textCursor()
    cursor.setPosition(6)
    cursor.setPosition(11, QTextCursor.MoveMode.KeepAnchor)
    session.editor.setTextCursor(cursor)
    QTest.keyClicks(session.canvas.viewport(), "new")
    assert session.editor.toPlainText() == "Alpha new charlie"
    QTest.keyClick(session.canvas.viewport(), Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    assert session.editor.toPlainText() == "Alpha bravo charlie"
    assert session.canvas.tool == Tool.EDIT_TEXT


def test_mouse_drag_inside_active_editor_selects_only_chosen_text(editor_window):
    session = activate(editor_window)
    canvas = session.canvas
    def cursor_position(offset):
        cursor = session.editor.textCursor()
        cursor.setPosition(offset)
        local = session.editor.cursorRect(cursor).center()
        return canvas.mapFromScene(session.proxy.mapToScene(QPointF(local)))
    start, end = cursor_position(6), cursor_position(11)
    QTest.mousePress(canvas.viewport(), Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(canvas.viewport(), end)
    QTest.mouseRelease(canvas.viewport(), Qt.MouseButton.LeftButton, pos=end)
    assert session.editor.textCursor().selectedText() == "bravo"
    QTest.keyClicks(canvas.viewport(), "new")
    assert session.editor.toPlainText() == "Alpha new charlie"
    assert session.finish()


def test_tab_switch_and_autosave_keep_latest_typing(editor_window, make_pdf, qt_app):
    win = editor_window
    session = activate(win)
    original_tab = win.current_tab()
    session.editor.selectAll()
    session.editor.insertPlainText("Saved live")
    win._auto_save()
    assert not session.closed
    with fitz.open(original_tab.state.path) as doc:
        assert doc[0].get_text().strip() == "Saved live"
    session.editor.selectAll()
    session.editor.insertPlainText("New draft")
    assert session.flush()
    session.cancel()
    assert original_tab.state.doc[0].get_text().strip() == "Saved live"
    assert not original_tab.state.is_modified
    session = activate(win)
    session.editor.selectAll()
    session.editor.insertPlainText("Next tab")
    win.open_path(str(make_pdf(name="another.pdf")))
    assert original_tab.canvas.inline_editor is None
    assert original_tab.state.doc[0].get_text().strip() == "Next tab"
    win.tabs.setCurrentWidget(original_tab)
    win.set_tool(Tool.EDIT_TEXT)
    session = activate(win)
    # Text BMO can't lay out is the only reason an edit can't be left.
    session.editor.insertPlainText("שלום")
    win.tabs.setCurrentIndex(1)
    qt_app.processEvents()
    assert win.current_tab() is original_tab
    assert win.right_panel.isVisible()
    assert original_tab.canvas.tool == Tool.EDIT_TEXT
    assert original_tab.canvas.inline_editor is session


def test_line_fits_without_rounding_wrap_and_invalid_geometry_survives_zoom(editor_window):
    win = editor_window
    state = win.current_state()
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 100), "Review the proposed layout, scope and next steps.", fontsize=13)
        state.load_bytes(doc.tobytes())
    session = activate(win)
    assert len(session.plan.layout.lines) == 1
    session.panel.geometry_inputs[2].setValue(20000)
    win.current_canvas().set_zoom(2)
    assert session.proxy.sceneBoundingRect().width() < 1000
    assert "outside the page" in session.panel.status.text()
    # The refused value is put back, so the next change starts from the truth.
    assert session.panel.geometry_inputs[2].value() < 600


def test_sidebar_changes_survive_zoom_and_save_flushes_pending_typing(editor_window):
    win = editor_window
    session = activate(win)
    session.panel.geometry_inputs[2].setValue(250)
    session.panel.geometry_inputs[3].setValue(60)
    session.panel.size.setFocus()
    session.panel.font.setCurrentIndex(2)
    session.panel.size.setValue(14)
    assert session.panel.size.hasFocus()
    cursor = session.editor.textCursor()
    cursor.select(QTextCursor.SelectionType.Document)
    session.editor.setTextCursor(cursor)
    session.editor.insertPlainText("Fine tuned")
    win.current_canvas().set_zoom(1.5)
    assert session.proxy.scene() is win.current_canvas().scene()
    assert session.editor.toPlainText() == "Fine tuned"
    assert win.save()
    assert win.current_canvas().inline_editor is None
    with fitz.open(win.current_state().path) as doc:
        span = doc[0].get_text("dict")["blocks"][0]["lines"][0]["spans"][0]
        assert span["text"] == "Fine tuned"
        assert span["font"] == "Times-Roman"
        assert span["size"] == pytest.approx(14)


def test_long_text_wraps_and_grows_instead_of_being_refused(editor_window):
    win = editor_window
    session = activate(win)
    height = session.rect.height
    session.editor.selectAll()
    session.editor.insertPlainText("Plenty of text " * 50)
    assert len(session.plan.layout.lines) > 5 and session.rect.height > 4 * height
    assert session.flush() and not session.panel.status.text()
    page = win.current_state().doc[0]
    assert page.get_text().split().count("Plenty") == 50
    assert all(page.rect.contains(fitz.Rect(w[:4])) for w in page.get_text("words"))
    assert session.finish()


def test_unsupported_script_keeps_draft_and_blocks_save_without_dialog(editor_window):
    win = editor_window
    session = activate(win)
    original = win.current_state().snapshot()
    session.editor.insertPlainText("שלום")
    assert not session.flush()
    assert "right-to-left" in session.panel.status.text()
    assert win.current_state().snapshot() == original
    assert not win.save()
    win.set_tool(Tool.HAND)
    assert win.current_canvas().tool == Tool.EDIT_TEXT
    assert win.current_canvas().inline_editor is session
    session.cancel()
    assert win.current_state().snapshot() == original


def test_escape_restores_live_changes_and_external_change_invalidates_session(editor_window):
    win = editor_window
    session = activate(win)
    session.editor.selectAll()
    session.editor.insertPlainText("Revised")
    assert session.flush()
    QTest.keyClick(session.canvas.viewport(), Qt.Key.Key_Escape)
    assert win.current_canvas().inline_editor is None
    assert win.current_state().doc[0].get_text().strip() == "Alpha bravo charlie"
    assert not win.current_state().is_modified
    session = activate(win)
    session.editor.insertPlainText("Pending")
    win.current_state().mark_modified()
    assert win.current_canvas().inline_editor is None
    assert session.closed
    assert win.current_state().doc[0].get_text().strip() == "Alpha bravo charlie"


@pytest.mark.parametrize("page_rotation,text_rotation", [(90, 0), (0, 90), (270, 180)])
def test_rotated_text_overlay_tracks_page(editor_window, page_rotation, text_rotation):
    win = editor_window
    state = win.current_state()
    with fitz.open() as doc:
        page = doc.new_page(width=500, height=500)
        page.insert_text((200, 250), "Rotate me", fontsize=12, rotate=text_rotation)
        page.set_rotation(page_rotation)
        state.load_bytes(doc.tobytes())
    from app.editor.content_editor import text_blocks
    block = text_blocks(state.doc[0])[0]
    point = fitz.Rect(block.rect).tl + (fitz.Rect(block.rect).br-fitz.Rect(block.rect).tl)*.5
    win.editing.edit_at(0, point, "text")
    session = win.current_canvas().inline_editor
    assert session is not None
    expected = fitz.Rect(session.rect) * state.doc[0].rotation_matrix
    actual = session.proxy.sceneBoundingRect()
    slot = session.canvas._slots[0]
    assert actual.x() == pytest.approx(slot.rect.x()+expected.x0*session.canvas.zoom, abs=1)
    assert actual.y() == pytest.approx(slot.rect.y()+expected.y0*session.canvas.zoom, abs=1)
    session.editor.selectAll()
    session.editor.insertPlainText("Turn")
    assert session.finish()
    assert "Turn" in state.doc[0].get_text()
