"""Behavior behind the approved document-library and compact-editor designs."""
import fitz
import pytest
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox, QToolButton
from test_window_layout_state import qt_app, window, _open_doc
from test_home_workspace import _RecentStore


def test_home_search_filter_sort_and_merge(qt_app):
    from app.ui.home_workspace import HomeWorkspace
    home = HomeWorkspace(recent_files=_RecentStore([
        {"path":"C:/docs/Zeta.pdf", "pinned":True, "ts":1},
        {"path":"C:/docs/Alpha.pdf", "pinned":False, "ts":2},
        {"path":"C:/docs/Beta.pdf", "pinned":False, "ts":3},
    ]))
    merged = []
    home.merge_requested.connect(lambda: merged.append(True))
    home.merge_button.click()
    assert merged == [True]
    home.search.setText("beta")
    assert [r.path for r in home._rows] == ["C:/docs/Beta.pdf"]
    home.set_filter("Pinned")
    assert home._rows == []
    home.search.clear()
    assert [r.path for r in home._rows] == ["C:/docs/Zeta.pdf"]
    home.set_filter("Home")
    home.set_sort(True)
    assert [r.path for r in home._rows] == ["C:/docs/Zeta.pdf", "C:/docs/Alpha.pdf", "C:/docs/Beta.pdf"]
    home.close()


def test_home_help_opens_menu_and_runs_selected_command(window, qt_app, monkeypatch):
    win, _ = window({"check_for_updates": False})
    button = win.home.help_button
    menu = button.menu()
    assert button.isVisible() and menu is win.help_button.menu()
    commands = {action.text(): action for action in menu.actions() if action.isEnabled()}
    checks = []
    dialogs = []
    monkeypatch.setattr(win, "_start_update_check", lambda *, silent: checks.append(silent))
    monkeypatch.setattr(QMessageBox, "information", lambda _, title, *args: dialogs.append(title))

    def select_command(label):
        action = commands[label]
        QTimer.singleShot(0, lambda: QTest.mouseClick(
            menu, Qt.MouseButton.LeftButton, pos=menu.actionGeometry(action).center()))
        QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        qt_app.processEvents()

    select_command("Check for updates…")
    assert checks == [False] and dialogs == []
    select_command("Keyboard shortcuts")
    assert dialogs == ["Keyboard Shortcuts"]


def test_title_tabs_home_return_and_close(window, tmp_path, qt_app):
    win, _ = window({"check_for_updates":False})
    first = _open_doc(win, tmp_path, pages=3)
    first_tab = win.current_tab()
    other = tmp_path/"other.pdf"
    doc = fitz.open(); doc.new_page(); doc.save(other); doc.close()
    win.open_path(other)
    assert win.title_bar.document_tabs.count() == 2
    win.title_bar._activate(0)
    assert win.current_tab() is first_tab
    win.go_to_page(2)
    win.select_ribbon_tab("Edit PDF")
    win._show_home_workspace()
    assert win.ribbon.isHidden() and win.status.isHidden()
    assert not win._quick_actions["Save"].isEnabled()
    win.title_bar._activate(0)
    assert win.workspace_stack.currentWidget() is win.document_workspace
    assert win.page_input.maximum() == 3 and win.page_input.value() == 3
    assert win.ribbon_stack.currentIndex() == win.ribbon_tabs["Edit PDF"][0]
    win.title_bar.document_tabs.moveTab(0, 1)
    assert win.tabs.widget(1) is first_tab
    from PyQt6.QtWidgets import QTabBar
    win.title_bar.document_tabs.tabButton(0, QTabBar.ButtonPosition.RightSide).click()
    assert win.title_bar.document_tabs.count() == 1
    assert "doc.pdf" in win.title_bar.document_tabs.tabText(0)
    win._close_tab_index(0)
    assert win.workspace_stack.currentWidget() is win.home


def test_reading_modes_restore_only_the_new_chrome(window, tmp_path, qt_app):
    win, _ = window({"check_for_updates":False})
    _open_doc(win, tmp_path)
    for toggle in (win.toggle_focus_reading, win.toggle_presentation):
        toggle()
        qt_app.processEvents()
        assert win.navigation_rail.isHidden()
        assert win.title_bar.isHidden()
        toggle()
        qt_app.processEvents()
        assert not win.navigation_rail.isHidden()
        assert not win.title_bar.isHidden()
        assert win.tabs.tabBar().isHidden()


def test_image_inspector_actions_can_be_undone(window, tmp_path, qt_app):
    from app.editor.object_editor import object_at
    doc = fitz.open()
    page = doc.new_page()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0,0,40,20), False)
    pix.clear_with(120)
    page.insert_image((100,150,220,210), stream=pix.tobytes("png"))
    path = tmp_path/"image.pdf"
    doc.save(path)
    doc.close()
    win, _ = window({"check_for_updates":False})
    win.open_path(path)
    state, canvas = win.current_state(), win.current_canvas()
    original = state.doc[0].get_pixmap().samples
    try:
        for action in ("right", "delete"):
            canvas.selected_object = object_at(state.doc[0], (160,180))
            canvas._object_revision = state.revision
            canvas.image_quick_action(action)
            assert state.is_modified
            assert state.doc[0].get_pixmap().samples != original
            assert state.undo()
            assert state.doc[0].get_pixmap().samples == original
    finally:
        state.mark_saved()


def test_image_quick_actions_preserve_shared_placements():
    from app.editor.object_editor import object_at, image_quick_action
    doc = fitz.open()
    page = doc.new_page()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0,0,40,20), False)
    pix.clear_with(120)
    xref = page.insert_image((100,150,220,210), stream=pix.tobytes("png"))
    page.insert_image((300,150,420,210), xref=xref)
    source = doc.tobytes()
    obj = object_at(page, (160,180))
    rotated = image_quick_action(source, obj, "right")
    with fitz.open(stream=rotated, filetype="pdf") as result:
        images = result[0].get_image_info(hashes=True)
        assert len(images) == 2
        assert images[0]["bbox"] == pytest.approx((130,120,190,240))
        assert images[1]["bbox"] == pytest.approx((300,150,420,210))
        assert images[0]["digest"] == images[1]["digest"]
        selected = object_at(result[0], (160,180))
        back = image_quick_action(rotated, selected, "left")
    with fitz.open(stream=back, filetype="pdf") as result:
        assert result[0].get_image_info()[0]["bbox"] == pytest.approx((100,150,220,210))
    deleted = image_quick_action(source, obj, "delete")
    with fitz.open(stream=deleted, filetype="pdf") as result:
        assert len(result[0].get_image_info()) == 1
        assert result[0].get_image_info()[0]["bbox"] == pytest.approx((300,150,420,210))
    doc.close()


def test_theme_builder_does_not_mutate_palettes():
    from app.ui.theme import DARK, LIGHT, build_stylesheet
    original_dark, original_light = dict(DARK), dict(LIGHT)
    for mode in ("light", "dark"):
        for scale in (100,125,200):
            sheet = build_stylesheet(mode,scale)
            assert "ui-check.svg" in sheet
    assert original_dark == DARK and original_light == LIGHT


def test_recent_preview_worker_is_read_only_and_skips_encrypted(tmp_path):
    from app.ui.home_previews import render_previews
    files = []
    for encrypted in (False, True):
        file = tmp_path/("locked.pdf" if encrypted else "ordinary.pdf")
        doc = fitz.open(); doc.new_page()
        if encrypted:
            doc.save(file, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", user_pw="secret")
        else:
            doc.save(file)
        doc.close(); files.append(file)
    before = [f.read_bytes() for f in files]
    result = render_previews([str(f) for f in files])(None, lambda *_: False, lambda: False)
    assert list(result) == [str(files[0])]
    assert result[str(files[0])].startswith(b"\x89PNG")
    assert [f.read_bytes() for f in files] == before
