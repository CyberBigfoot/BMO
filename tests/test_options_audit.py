"""Regression checks for the settings, page tools, and cross-tab UI audit."""
from xml.etree import ElementTree

import fitz
import pytest
from PyQt6.QtCore import QCoreApplication, QEvent, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QFileDialog, QInputDialog, QMessageBox

from app.editor import form_handler
from app.tools import bates, header_footer, page_manager, watermark
from app.ui.command_palette import collect_actions
from app.ui.dialogs.settings_dialog import SettingsDialog
from app.viewer.pdf_canvas import PdfCanvas
from test_window_layout_state import qt_app, window


def test_page_tools_validate_ranges_before_asking_for_output(window, make_pdf, monkeypatch):
    win, _ = window()
    win.open_path(make_pdf())
    warnings = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _, title, msg: warnings.append(msg))
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: pytest.fail("Unexpected Save As"))
    for invalid in ("", "1,,3", "2-a", "3-1", "0", "1-999999999", "1 2"):
        monkeypatch.setattr(QInputDialog, "getText", lambda *a, **k: (invalid, True))
        win.extract_pages()
    assert len(warnings) == 7
    assert win._parse_range("3, 1 - 2, 1", 3) == [2, 0, 1, 0]
    with pytest.raises(ValueError):
        page_manager.split_at(win.current_state(), 0)


def test_single_page_navigation_and_two_page_fit(qt_app, make_state):
    state = make_state()
    canvas = PdfCanvas()
    canvas.resize(840, 640)
    canvas.show()
    try:
        canvas.set_document(state)
        canvas.set_view_mode("single")
        canvas.set_zoom_mode("fit_page")
        assert set(canvas._slots) == {0}
        QTest.keyClick(canvas, Qt.Key.Key_Right)
        assert set(canvas._slots) == {1}
        state.set_current_page(2)
        assert set(canvas._slots) == {2}
        canvas.set_view_mode("continuous")
        assert set(canvas._slots) == {0, 1, 2} and canvas.current_page == 2
        canvas.go_to_page(0)
        canvas.set_view_mode("two_page")
        assert canvas._slots[0].rect.united(canvas._slots[1].rect).width() <= canvas.viewport().width()
        canvas.go_to_page(1)
        assert canvas.current_page == 1
    finally:
        canvas.shutdown()


def test_rotated_search_highlights_match_the_page(qt_app, make_state):
    state = make_state()
    page = state.doc[0]
    page.set_rotation(90)
    hit = page.search_for("Alpha")[0]
    canvas = PdfCanvas()
    try:
        canvas.set_document(state)
        canvas.set_search_hits([(0, hit)], 0)
        slot = canvas._slots[0]
        actual = slot.overlays[0].rect()
        expected = hit * page.rotation_matrix
        assert actual.x() == pytest.approx(slot.rect.left() + expected.x0 * canvas.zoom)
        assert actual.y() == pytest.approx(slot.rect.top() + expected.y0 * canvas.zoom)
        assert actual.width() == pytest.approx(expected.width * canvas.zoom)
    finally:
        canvas.shutdown()


def test_reading_mode_and_navigation_follow_the_active_tab(window, make_pdf):
    win, _ = window()
    assert all(not action.isEnabled() for action in (*win._view_actions.values(), *win._reading_actions.values()))
    assert all(action.menu() is None for _, _, action in collect_actions(win))
    win.open_path(make_pdf())
    first = win.current_canvas()
    win._reading_actions["sepia"].trigger()
    win.open_path(make_pdf(("Only page",), name="other.pdf"))
    assert win._reading_actions["normal"].isChecked()
    zoom = win.zoom_input.currentText()
    first.go_to_page(2)
    first.set_zoom(2)
    assert win.page_input.value() == 1 and win.current_state().current_page == 0
    assert win.zoom_input.currentText() == zoom
    win.tabs.setCurrentIndex(0)
    assert win._reading_actions["sepia"].isChecked()
    assert win.page_input.value() == 3


def test_recent_limit_and_compact_density_apply_immediately(window, make_pdf, qt_app, monkeypatch):
    from app.state import recent_files
    monkeypatch.setattr(recent_files, "_INSTANCE", None)
    monkeypatch.setattr("app.utils.shell_merge.sync_registration", lambda flag: None)
    win, _ = window({"ribbon_density": "comfortable", "recent_files_count": 10})
    win.open_path(make_pdf())
    for i in range(7):
        recent_files.get_recent_files().add(f"recent-{i}.pdf")
    qt_app.processEvents()
    comfortable = win.ribbon_stack.height()
    def edit(dialog):
        dialog.density.setCurrentIndex(dialog.density.findData("compact"))
        dialog.recent.setCurrentIndex(dialog.recent.findData(5))
        return 1
    monkeypatch.setattr(SettingsDialog, "exec", edit)
    win.show_settings()
    QCoreApplication.sendEvent(win.ribbon_stack.parentWidget(), QEvent(QEvent.Type.StyleChange))
    qt_app.processEvents()
    assert win.ribbon_stack.height() < comfortable
    assert len([act for act in win.recent_menu.actions() if act.toolTip().endswith(".pdf")]) == 5


def test_secondary_view_autosave_preserves_original_and_forks(window, make_pdf, tmp_path, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Discard)
    win, _ = window()
    original = make_pdf()
    original_bytes = original.read_bytes()
    win.open_path(original)
    win.open_second_view()
    second = win.current_tab()
    assert second.secondary_view
    page_manager.rotate(second.state, [0], 90)
    win._auto_save()
    assert original.read_bytes() == original_bytes and second.state.is_modified
    separate = tmp_path / "fork.pdf"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(separate), ""))
    assert win.save_as() and not second.secondary_view
    page_manager.rotate(second.state, [0], 90)
    win._auto_save()
    with fitz.open(separate) as fork:
        assert fork[0].rotation == 180
    assert original.read_bytes() == original_bytes


def test_autosave_keeps_external_changes_and_local_edits(window, make_pdf, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Discard)
    win, _ = window()
    path = make_pdf()
    win.open_path(path)
    tab = win.current_tab()
    page_manager.rotate(tab.state, [0], 90)
    replacement = make_pdf(("Externally edited",), name="external.pdf").read_bytes()
    path.write_bytes(replacement)
    win._auto_save()
    assert path.read_bytes() == replacement and tab.state.is_modified
    assert tab.state.doc[0].rotation == 90
    assert "Save As" in win.status.currentMessage()


def test_more_tools_reuses_live_flyout_menus(window, make_pdf, monkeypatch):
    from PyQt6.QtWidgets import QToolButton
    win, _ = window()
    win.open_path(make_pdf())
    buttons = win.findChildren(QToolButton)
    overflow = next(b.menu() for b in buttons if b.accessibleName() == "More tools in this tab")
    open_menu = next(b.menu() for b in buttons if b.accessibleName() == "Open" and b.menu())
    for _ in range(2):
        overflow.aboutToShow.emit()
        section = next(a.menu() for a in overflow.actions() if a.text() == "Open & create")
        assert any(a.menu() is open_menu for a in section.actions())
    speech = next((b for b in buttons if b.accessibleName() == "Read aloud"), None)
    if speech is not None:
        win.select_ribbon_tab("View")
        overflow.aboutToShow.emit()
        section = next(a.menu() for a in overflow.actions() if a.text() == "Reading")
        assert speech.defaultAction() in section.actions()
        assert speech.menu() in [a.menu() for a in section.actions()]
        monkeypatch.setattr(win.read_aloud, "voices", lambda: ["Test voice"])
        speech.menu().aboutToShow.emit()
        assert [a.text() for a in speech.menu().actions()] == ["Speed", "Voice"]


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_stamps_follow_displayed_sheet(make_state, tmp_path, rotation):
    state = make_state(("Original",))
    page = state.doc[0]
    page.set_cropbox(fitz.Rect(20, 35, 440, 700))
    page.set_rotation(rotation)
    bates.add_bates(state, prefix="BMO-")
    header_footer.add_header_footer(state, {"header_left": "Header", "footer_right": "Footer"})
    watermark.add_text_watermark(state, "Corner", rotation=0, position="corner", fontsize=12)
    for term in ("BMO-000001", "Footer", "Corner", "Header"):
        box = page.search_for(term)[0] * page.rotation_matrix
        assert page.rect.contains(box)
        if term == "Header":
            assert box.x0 == pytest.approx(36) and box.y0 == pytest.approx(26, abs=2)
        else:
            assert box.x0 > page.rect.width / 2 and box.y0 > page.rect.height / 2
    image = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 20), False)
    image.clear_with(80)
    path = tmp_path / "logo.png"
    image.save(path)
    watermark.add_image_watermark(state, path, position="tile", scale=0.2)
    boxes = [fitz.Rect(item["bbox"]) * page.rotation_matrix for item in page.get_image_info()]
    assert len(boxes) > 1 and all(page.rect.contains(box) for box in boxes)
    assert all(box.width / box.height == pytest.approx(2) for box in boxes)
    assert state.undo() and not state.doc[0].get_image_info()


def test_form_exports_encode_field_names_and_values(make_state, tmp_path):
    state = make_state()
    field = fitz.Widget()
    field.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    field.field_name = 'Client "A" (path) & id'
    field.field_value = 'Zürich 日本 (1) \\ref'
    field.rect = fitz.Rect(30, 40, 330, 60)
    state.doc[0].add_widget(field)
    xml = ElementTree.parse(form_handler.export_xml(state.doc, tmp_path / "out.xml")).find("field")
    assert (xml.get("name"), xml.text) == (field.field_name, field.field_value)
    fdf = form_handler.export_fdf(state.doc, tmp_path / "out.fdf")
    with fitz.open(stream=fdf.read_bytes(), filetype="pdf") as parsed:
        root = fitz.mupdf.pdf_document_from_fz_document(parsed.this).pdf_trailer()
        entry = root.pdf_dict_getp("Root/FDF/Fields").pdf_array_get(0)
        assert entry.pdf_dict_gets("T").pdf_to_text_string() == field.field_name
        assert entry.pdf_dict_gets("V").pdf_to_text_string() == field.field_value
    for path in (tmp_path / "out.xml", fdf):
        form_handler.import_data(state, {field.field_name: "Changed"})
        assert form_handler.import_file(state, path) == 1
        assert form_handler.export_data(state.doc)[field.field_name] == field.field_value


def test_settings_recover_invalid_values_and_show_custom_intervals(tmp_path, monkeypatch, qt_app):
    from app.state import settings
    target = tmp_path / "settings.json"
    monkeypatch.setattr(settings, "settings_file", lambda: target)
    target.write_text('{"ui_scale":null,"recovery_interval":7,"auto_lock_timeout":999999999,'
                      '"auto_save_interval":"5","default_zoom":125,"last_session":[null,"file.pdf"]}')
    prefs = settings.Settings()
    monkeypatch.setattr(settings, "_INSTANCE", prefs)
    dialog = SettingsDialog()
    assert dialog.ui_scale.currentData() == 100 and dialog.autolock.currentData() == 0
    assert dialog.recovery.currentText() == "7 min" and dialog.autosave.currentData() == 5
    assert dialog.zoom.currentText() == "125%" and prefs.get("last_session") == ["file.pdf"]
    target.write_bytes(b"\xff")
    assert settings.Settings().get("default_zoom") == settings.DEFAULTS["default_zoom"]


def test_idle_lock_covers_background_documents_and_preserves_declined_close(window, make_pdf, monkeypatch):
    from app.ui.dialogs.password_dialog import PasswordDialog
    win, _ = window()
    win.open_path(make_pdf(name="protected.pdf"))
    protected = win.current_tab()
    protected.state.password = "local-test"
    page_manager.rotate(protected.state, [0], 90)
    win.open_path(make_pdf(name="other.pdf"))
    replies = iter(["wrong", None, "local-test"])
    prompts = []
    def unlock(name, retry, parent):
        assert not win.centralWidget().isVisible()
        prompts.append((name, retry))
        return next(replies)
    monkeypatch.setattr(PasswordDialog, "get_password", unlock)
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Cancel)
    try:
        win._auto_lock()
        assert prompts == [("protected.pdf", False), ("protected.pdf", True), ("protected.pdf", False)]
        assert protected.state.is_open and protected.state.is_modified and win.centralWidget().isVisible()
    finally:
        protected.state.mark_saved()


def test_clipboard_off_cancels_previous_copy_timer(qt_app, monkeypatch):
    from app.utils import clipboard
    config = {"secure_clipboard": 30}
    monkeypatch.setattr(clipboard, "get_settings", lambda: config)
    clipboard.copy_text("sample")
    armed = clipboard._clear_timer
    assert armed.isActive()
    config["secure_clipboard"] = 0
    clipboard.copy_text("sample")
    assert not armed.isActive() and qt_app.clipboard().text() == "sample"


def test_saved_styles_apply_across_tools_and_to_new_annotations(window, make_pdf, qt_app, monkeypatch):
    from app.state import tool_presets
    from app.viewer.pdf_canvas import Tool
    monkeypatch.setattr(QMessageBox, "question", lambda *a: QMessageBox.StandardButton.Discard)
    win, _ = window()
    win.open_path(make_pdf())
    style = {"color": "#445566", "width": 3.5, "opacity": 0.4}
    for tool in (Tool.PEN, Tool.NOTE, Tool.STAMP, Tool.TEXTBOX):
        tool_presets.save_preset("Test style", tool, style)
        win.set_tool(tool)
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        win.right_panel.preset_combo.setCurrentIndex(1)
        assert win.current_canvas().annot_opacity == pytest.approx(0.4)
        assert win.right_panel.width() > 0
    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *a: ("Note", True))
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a: ("DRAFT", True))
    win.on_note_requested(0, fitz.Point(40, 40))
    win.on_stamp_requested(0, fitz.Point(60, 90))
    win.on_textbox_requested(0, fitz.Rect(50, 200, 220, 260))   # typed in place
    session = win.current_canvas().field_editor
    session.control.setPlainText("Box")
    assert session.finish()
    page = win.current_state().doc[0]
    assert [a.opacity for a in page.annots()] == pytest.approx([0.4, 0.4, 0.4])
    win.current_state().mark_saved()
