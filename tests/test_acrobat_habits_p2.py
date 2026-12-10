"""Priority 2 fixes from the November 30, 2026 UX audit (BMO_UX_AUDIT_2026-11-30.md).

Keys, names and tools that work the way Acrobat users expect: Acrobat's
shortcuts, Rotate view, continuous scrolling, typing text boxes in place, real
page text from Edit PDF, a Check tab, Combine files, Delete pages with a range,
Replace pages, Organize pages, and one icon per command.
"""
from __future__ import annotations

import collections
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QAction
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QGraphicsView, QInputDialog

from app.viewer.pdf_canvas import Tool

THREE_PAGES = ("First page text", "Second page text", "Third page text")


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qt_app, tmp_path, monkeypatch):
    appdata = tmp_path / "appdata"
    (appdata / "BMO").mkdir(parents=True)
    (appdata / "BMO" / "settings.json").write_text(
        json.dumps({"check_for_updates": False}), encoding="utf-8")
    monkeypatch.setenv("APPDATA", str(appdata))
    import app.state.settings as settings_mod
    monkeypatch.setattr(settings_mod, "_INSTANCE", None)
    from app.main_window import MainWindow
    win = MainWindow()
    win.resize(1280, 860)
    win.show()
    yield win
    for i in range(win.tabs.count()):
        win.tabs.widget(i).state.mark_saved()
    win.close()
    win.deleteLater()
    qt_app.processEvents()


def _commands(win):
    return {a.property("command_label"): a for a in win.findChildren(QAction)
            if a.property("command_label")}


def _keys(action):
    return [s.toString() for s in action.shortcuts()]


def _pump(app, n=20):
    for _ in range(n):
        app.processEvents()


# --------------------------------------------------------------------------- #
#  6: Acrobat's keys
# --------------------------------------------------------------------------- #
def test_shortcuts_match_acrobat(window):
    commands = _commands(window)
    assert _keys(commands["Fit page"]) == ["Ctrl+0"]
    assert _keys(commands["Actual size"]) == ["Ctrl+1"]
    assert _keys(commands["Fit width"]) == ["Ctrl+2"]
    assert _keys(commands["Properties"]) == ["Ctrl+D"]
    assert "Ctrl+Shift+N" in _keys(commands["Go to page"])
    assert _keys(commands["Delete pages…"]) == ["Ctrl+Shift+D"]
    assert _keys(commands["Insert pages from PDF…"]) == ["Ctrl+Shift+I"]
    assert _keys(commands["Crop"]) == ["Ctrl+Shift+T"]
    assert "Ctrl+L" in _keys(commands["Present"])
    assert _keys(commands["Focus"]) == ["Ctrl+H"]
    tools = {Tool.SELECT: "V", Tool.HAND: "H", Tool.ZOOM: "Z", Tool.NOTE: "S",
             Tool.HIGHLIGHT: "U", Tool.PEN: "D", Tool.STAMP: "K", Tool.TEXTBOX: "X"}
    for tool, key in tools.items():
        assert _keys(window._tool_actions[tool])[0] == key, tool
    assert "(H)" in window._tool_actions[Tool.HAND].toolTip()
    # Every key is bound once.
    seen = collections.Counter(k for a in window.findChildren(QAction) for k in _keys(a))
    assert not [k for k, n in seen.items() if n > 1]


def test_single_letter_tool_keys_can_be_turned_off(window):
    from app.ui import ribbon
    ribbon.apply_tool_keys(window, False)
    assert all(not window._tool_actions[t].shortcuts() for t, _ in ribbon.TOOL_KEYS)
    ribbon.apply_tool_keys(window, True)
    assert _keys(window._tool_actions[Tool.HAND]) == ["H"]
    from app.ui.dialogs.settings_dialog import SettingsDialog
    dialog = SettingsDialog()
    try:
        assert dialog.tool_keys.isChecked() and dialog.tool_keys.toolTip()
    finally:
        dialog.deleteLater()


def test_actual_size_and_hold_space_to_pan(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    canvas = window.current_canvas()
    _commands(window)["Actual size"].trigger()
    assert canvas.zoom == pytest.approx(1.0) and canvas.zoom_mode == "custom"
    window.set_tool(Tool.HIGHLIGHT)
    QTest.keyPress(canvas.viewport(), Qt.Key.Key_Space)
    assert canvas.dragMode() == QGraphicsView.DragMode.ScrollHandDrag
    QTest.keyRelease(canvas.viewport(), Qt.Key.Key_Space)
    assert canvas.dragMode() == QGraphicsView.DragMode.NoDrag and canvas.tool == Tool.HIGHLIGHT


# --------------------------------------------------------------------------- #
#  7 and 8: Rotate view; continuous scrolling by default
# --------------------------------------------------------------------------- #
def test_rotate_view_turns_the_display_only(window, qt_app, make_pdf):
    window.open_path(str(make_pdf(THREE_PAGES)))
    state, canvas = window.current_state(), window.current_canvas()
    canvas.set_view_mode("continuous")
    width, height = state.doc[0].rect.width, state.doc[0].rect.height
    _commands(window)["Rotate view clockwise"].trigger()
    assert canvas.view_rotation == 90
    to_screen = canvas.transform()
    shown = [to_screen.mapRect(canvas._slots[i].rect) for i in range(3)]
    # Sideways on screen, still one below another.
    assert shown[0].width() == pytest.approx(height * canvas.zoom, rel=1e-3)
    assert shown[0].height() == pytest.approx(width * canvas.zoom, rel=1e-3)
    assert shown[0].top() < shown[1].top() < shown[2].top()
    # Clicking still maps to the right place on the page.
    centre = canvas._slots[1].rect.center()
    point = canvas._to_pdf(1, centre)
    assert point.x == pytest.approx(width / 2, abs=1) and point.y == pytest.approx(height / 2, abs=1)
    canvas.go_to_page(2)
    assert canvas.current_page == 2
    assert state.doc[0].rotation == 0 and not state.is_modified
    _commands(window)["Rotate view counter-clockwise"].trigger()
    assert canvas.view_rotation == 0 and canvas.transform().isIdentity()


def test_new_documents_scroll_continuously():
    from app.state.settings import DEFAULTS
    assert DEFAULTS["default_view_mode"] == "continuous"


# --------------------------------------------------------------------------- #
#  9: text boxes typed in place; real page text from Edit PDF
# --------------------------------------------------------------------------- #
def _free_texts(state):
    page = state.doc[0]
    return [a.info["content"] for a in page.annots(types=(fitz.PDF_ANNOT_FREE_TEXT,))]


def test_text_box_is_typed_on_the_page(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    window.set_tool(Tool.TEXTBOX)
    window.on_textbox_requested(0, fitz.Rect(72, 300, 300, 330))
    session = canvas.field_editor
    assert session is not None and session.kind == "comment"
    assert window.right_panel.isVisible()
    QTest.keyClicks(session.control, "Approved with changes")
    session.apply_style(fontsize=18.0)
    assert session.finish()
    assert _free_texts(state) == ["Approved with changes"]

    # Double-click an existing box: retype it in place, keeping one box.
    xref = next(state.doc[0].annots(types=(fitz.PDF_ANNOT_FREE_TEXT,))).xref
    window.on_textbox_edit_requested(0, xref)
    editing = canvas.field_editor
    assert editing.control.toPlainText() == "Approved with changes"
    assert editing.style["fontsize"] == pytest.approx(18)
    editing.control.setPlainText("Approved")
    assert editing.finish()
    assert _free_texts(state) == ["Approved"]
    assert state.undo() and _free_texts(state) == ["Approved with changes"]


def test_a_click_opens_a_box_and_an_empty_box_is_dropped(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    window.set_tool(Tool.TEXTBOX)
    slot = canvas._slots[0].rect
    point = slot.topLeft() + (slot.bottomRight() - slot.topLeft()) * .4
    canvas._commit_rect(0, QRectF(point, point))           # a click, not a drag
    session = canvas.field_editor
    assert session is not None and session.box.width() > 100
    revision = state.revision
    assert session.finish()                                 # nothing typed
    assert state.revision == revision and _free_texts(state) == []


def test_typing_does_not_switch_tools(window, qt_app, make_pdf):
    from app.viewer.field_fill import _owns_shortcut
    from PyQt6.QtGui import QKeyEvent
    from PyQt6.QtCore import QEvent
    for key, text in ((Qt.Key.Key_H, "h"), (Qt.Key.Key_S, "s"), (Qt.Key.Key_Space, " ")):
        event = QKeyEvent(QEvent.Type.ShortcutOverride, key, Qt.KeyboardModifier.NoModifier, text)
        assert _owns_shortcut(event)


def test_edit_pdf_add_text_writes_real_page_text(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    window.set_tool(Tool.ADD_TEXT)
    assert canvas.tool == Tool.ADD_TEXT
    window.on_add_text_requested(0, fitz.Rect(72, 400, 160, 412))   # a narrow, short box
    session = canvas.field_editor
    assert session.kind == "page"
    session.control.setPlainText("Signed copy received on November 30 with thanks")
    assert session.finish()
    page = state.doc[0]
    added = [b for b in page.get_text("blocks") if "Signed" in b[4]]
    assert " ".join(added[0][4].split()) == "Signed copy received on November 30 with thanks"
    assert added[0][3] > 412                                  # the box grew to fit the text
    assert list(page.annots()) == []                         # not a comment
    assert state.undo() and "Signed copy" not in state.doc[0].get_text()


def test_type_on_form_shows_as_active_with_the_text_box_tool(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    commands = _commands(window)
    window.set_tool(Tool.TEXTBOX)
    assert commands["Type on form"].isChecked()
    window.set_tool(Tool.SELECT)
    assert not commands["Type on form"].isChecked()
    commands["Type on form"].trigger()
    assert window.current_canvas().tool == Tool.TEXTBOX and commands["Type on form"].isChecked()


# --------------------------------------------------------------------------- #
#  10 and 11: the Check tab; Combine files
# --------------------------------------------------------------------------- #
def test_check_tab_and_shared_review_with_comments(window):
    commands = _commands(window)
    assert commands["Shared review"].property("command_path") == "Comment > Manage comments"
    for label in ("Compare documents", "Preflight checks", "Tags & reading order",
                  "Validate standards"):
        assert commands[label].property("command_path").startswith("Check > "), label
    assert window.ribbon_tabs["Review"] == window.ribbon_tabs["Check"]


def test_combine_files_and_create_pdf_on_convert(window):
    commands = _commands(window)
    assert "Merge files into PDF" in commands["Combine files…"].property("keywords")
    convert = window.ribbon_stack.widget(window.ribbon_tabs["Convert"][0])
    create = next(g for g in convert.groups if g.title == "Create")
    assert create.buttons[0].menu() is window.create_pdf_menu
    assert commands["Combine files…"] in window.create_pdf_menu.actions()


# --------------------------------------------------------------------------- #
#  12 and 13: Delete pages, Replace pages, Organize pages
# --------------------------------------------------------------------------- #
def test_delete_pages_asks_which_pages(window, qt_app, make_pdf, monkeypatch):
    window.open_path(str(make_pdf(("one", "two", "three", "four"))))
    state = window.current_state()
    window.sidebar.thumbnails.select_pages([1, 2])
    asked = []

    def answer(parent, title, label, text=""):
        asked.append(text)
        return "2-3", True
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(answer))
    _commands(window)["Delete pages…"].trigger()
    assert asked == ["2-3"]                                  # the selection, shown first
    assert [state.doc[i].get_text().strip() for i in range(state.page_count)] == ["one", "four"]
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: ("", False)))
    _commands(window)["Delete pages…"].trigger()             # cancel deletes nothing
    assert state.page_count == 2


def test_replace_pages_keeps_positions(make_state, tmp_path):
    from app.tools import page_manager as pm
    state = make_state(("one", "two", "three", "four"))
    source = fitz.open()
    for text in ("new A", "new B", "new C"):
        source.new_page().insert_text((72, 100), text)
    assert pm.replace_pages(state, [1, 3], source, 1) == 2
    texts = [state.doc[i].get_text().strip() for i in range(4)]
    assert texts == ["one", "new B", "three", "new C"]
    with pytest.raises(ValueError):
        pm.replace_pages(state, [0, 1, 2], source, 1)       # not enough source pages
    assert state.undo() and state.doc[1].get_text().strip() == "two"
    assert pm.format_page_range([0, 1, 2, 4, 6, 7]) == "1-3, 5, 7-8"


def test_replace_pages_dialog_validates(qt_app):
    from app.ui.dialogs.replace_pages_dialog import ReplacePagesDialog
    dialog = ReplacePagesDialog(5, 2, [1, 2], "other.pdf")
    try:
        assert dialog.targets.text() == "2-3"
        assert dialog.values() == ([1, 2], 0)
        dialog.start.setValue(2)
        with pytest.raises(ValueError):
            dialog.values()                                  # only one page left in other.pdf
        dialog.targets.setText("9")
        with pytest.raises(ValueError):
            dialog.values()
    finally:
        dialog.deleteLater()


def test_organize_pages_grid(window, qt_app, make_pdf):
    from app.ui.dialogs.organize_pages_dialog import OrganizePagesDialog
    window.open_path(str(make_pdf(("one", "two", "three"))))
    state = window.current_state()
    dialog = OrganizePagesDialog(window, state)
    try:
        assert dialog.pages.count() == 3 and dialog.pages.thumb_width > 132
        assert not dialog.buttons["delete"].isEnabled()
        dialog.pages.select_pages([0, 2])
        dialog.run("rotate_cw")
        assert [state.doc[i].rotation for i in range(3)] == [90, 0, 90]
        assert dialog.selection() == [0, 2]                  # rotate again without reselecting
        dialog.run("delete")
        assert state.page_count == 1 and state.doc[0].get_text().strip() == "two"
        dialog._undo()
        assert state.page_count == 3
    finally:
        dialog.close()
        dialog.deleteLater()


def test_everyday_groups_fold_last(window):
    def last_expanded(tab):
        page = window.ribbon_stack.widget(window.ribbon_tabs[tab][0])
        widths = {(i, m): g.width_for(m) for i, g in enumerate(page.groups) for m in (0, 1, 2)}
        folded_all = page.required_width([2] * len(page.groups), widths)
        # Just room for one expanded group (the others icon-only): the one
        # people need most.
        best = max(range(len(page.groups)), key=lambda i: (page.groups[i].keep, -i))
        page.fit(folded_all - widths[best, 2] + widths[best, 0])
        expanded = [g.title for g in page.groups if not g.is_collapsed()]
        page.fit(10_000)
        return expanded
    assert last_expanded("Pages") == ["Arrange"]          # Organize, Rotate, Delete pages
    assert last_expanded("Convert") == ["Export"]         # Export to Word
    assert last_expanded("View") == ["Page display"]      # including Rotate view
    assert last_expanded("Comment") == ["Mark up text"]   # default: the first group


# --------------------------------------------------------------------------- #
#  14 and 15: Integrity folded; one icon per command
# --------------------------------------------------------------------------- #
def test_integrity_tools_share_one_dropdown(window):
    commands = _commands(window)
    for label in ("Record document hash", "Verify document hash", "Audit log"):
        assert commands[label].property("command_path") == \
            "Protect > Integrity > Hash & audit log", label


def test_icons_are_not_reused_across_unrelated_commands(window):
    uses = collections.defaultdict(set)
    for action in window.findChildren(QAction):
        label, icon = action.property("command_label"), action.property("icon_name")
        if label and icon and action.property("command_path") != "Help":
            uses[icon].add(label)
    # These six icons used to stand for six or more different commands each.
    for icon in ("shield", "text", "outline", "image", "lock", "convert"):
        assert len(uses.get(icon, ())) <= 2, (icon, sorted(uses[icon]))
    # Otherwise an icon is shared only by close variants (JSON/XML/FDF export).
    assert max(len(v) for v in uses.values()) <= 3, {k: v for k, v in uses.items() if len(v) > 3}
