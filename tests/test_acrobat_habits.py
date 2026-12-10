"""Priority 1 fixes from the November 30, 2026 UX audit (BMO_UX_AUDIT_2026-11-30.md).

Someone who uses Acrobat or Foxit every day expects to click a form field and
type, to find Sign without scrolling the ribbon, to delete a selected comment
with the Delete key, that "Home" and "Bookmarks" mean what they mean there.
"""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QInputDialog, QPushButton, QToolButton

from app.editor import annotation_tools as annot
from app.editor import form_automation as engine
from app.viewer import field_fill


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


def _pump(app, n=20):
    for _ in range(n):
        app.processEvents()


def _form_pdf(path):
    """A one-page form: two text fields, a check box, a list and a radio group."""
    doc = fitz.open()
    page = doc.new_page()

    def add(kind, name, rect, **values):
        widget = fitz.Widget()
        widget.field_type, widget.field_name, widget.rect = kind, name, fitz.Rect(rect)
        for key, value in values.items():
            setattr(widget, key, value)
        page.add_widget(widget)
    add(fitz.PDF_WIDGET_TYPE_TEXT, "Name", (72, 72, 320, 94), field_value="")
    add(fitz.PDF_WIDGET_TYPE_TEXT, "City", (72, 110, 320, 132), field_value="")
    add(fitz.PDF_WIDGET_TYPE_CHECKBOX, "Agree", (72, 150, 88, 166), field_value=False)
    add(fitz.PDF_WIDGET_TYPE_COMBOBOX, "Color", (72, 190, 220, 212),
        choice_values=["Red", "Green", "Blue"], field_value="Red")
    data = engine.add_radio_group(doc.tobytes(), 0, "Size", ["Small", "Large"], (72, 240, 200, 280))
    path.write_bytes(data)
    return path


def _values(state):
    return engine.values(state.doc)


def _click(canvas, scene_point):
    QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=canvas.mapFromScene(scene_point))


def _field_center(canvas, name):
    for widget in canvas.state.doc[0].widgets():
        if widget.field_name == name:
            return canvas.pdf_rect_to_scene(0, widget.rect).center()
    raise AssertionError(name)


# --------------------------------------------------------------------------- #
#  4 and 5: names Acrobat and Foxit users know
# --------------------------------------------------------------------------- #
def test_file_tab_and_pdf_bookmarks_use_familiar_names(window):
    tabs = [b.text().replace("&&", "&") for b in window.ribbon.findChildren(QToolButton, "RibbonTab")]
    assert tabs[0] == "File" and "Home" not in tabs
    assert window.ribbon_tabs["Home"] == window.ribbon_tabs["File"]   # scripts keep working
    assert window.title_bar.home_button.text() == "Home"              # the start screen

    from app.ui.sidebar import PANEL_NAMES
    assert PANEL_NAMES[1] == "Bookmarks" and PANEL_NAMES[3] == "Page marks"
    tips = [b.toolTip() for b in window.navigation_rail.buttons]
    assert tips[1] == "Bookmarks — saved in the PDF"
    assert "this computer only" in tips[3]
    outline_buttons = [b.text().strip() for b in window.sidebar.outline.findChildren(QPushButton)]
    assert "Add bookmark" in outline_buttons
    marks_buttons = [b.text().strip() for b in window.sidebar.bookmarks.findChildren(QPushButton)]
    assert "Mark this page" in marks_buttons


# --------------------------------------------------------------------------- #
#  2: the ribbon fits the window
# --------------------------------------------------------------------------- #
def test_signatures_come_right_after_fill(window):
    page = window.ribbon_stack.widget(window.ribbon_tabs["Forms & Sign"][0])
    assert [g.title for g in page.groups] == ["Fill", "Signatures", "Form values", "Build form"]


@pytest.mark.parametrize("width", [1920, 1440, 1100, 900])
def test_ribbon_folds_groups_instead_of_scrolling(window, qt_app, make_pdf, width):
    window.open_path(str(make_pdf()))   # the ribbon shows once a document is open
    window.resize(width, 820)
    _pump(qt_app, 40)
    for name in ("File", "Edit PDF", "Comment", "Pages", "Convert", "Forms & Sign",
                 "Protect", "Check", "View"):
        window.select_ribbon_tab(name)
        _pump(qt_app, 20)
        page = window.ribbon_stack.currentWidget()
        assert page.horizontalScrollBar().maximum() == 0, (width, name)
        for group in page.groups:
            if group.is_collapsed():
                # A folded group is one dropdown holding every one of its commands.
                assert group.collapsed_button.isVisible()
                group.collapsed_menu.aboutToShow.emit()
                listed = set(group.collapsed_menu.actions())
                for button in group.buttons:
                    if button.defaultAction():
                        assert button.defaultAction() in listed
                    if button.menu():
                        assert button.menu().menuAction() in listed


def test_ribbon_folds_from_the_right_and_keeps_the_first_group(window, qt_app):
    page = window.ribbon_stack.widget(window.ribbon_tabs["Comment"][0])
    widths = {(i, m): g.width_for(m) for i, g in enumerate(page.groups) for m in (0, 1, 2)}
    full = page.required_width([0] * len(page.groups), widths)
    page.fit(full)
    assert not any(g.is_collapsed() for g in page.groups)
    page.fit(full - 1)
    assert [g.is_collapsed() for g in page.groups] == [False] * (len(page.groups) - 1) + [True]
    page.fit(1)
    assert all(g.mode() == g.FOLDED_ICON for g in page.groups)
    page.fit(full)


def test_folded_group_shows_the_active_tool(window, qt_app, make_pdf):
    from app.viewer.pdf_canvas import Tool
    window.open_path(str(make_pdf()))
    page = window.ribbon_stack.widget(window.ribbon_tabs["Comment"][0])
    draw = next(g for g in page.groups if g.title == "Draw")
    draw.set_collapsed(True)
    window.set_tool(Tool.PEN)
    assert draw.collapsed_button.property("active") is True
    window.set_tool(Tool.SELECT)
    assert draw.collapsed_button.property("active") is False


# --------------------------------------------------------------------------- #
#  3: Delete, Reply, note and status on comments
# --------------------------------------------------------------------------- #
def _note(state, point=(100, 100), text="Check this"):
    from PyQt6.QtGui import QColor
    state.begin_edit()
    annot.add_note(state.doc[0], fitz.Point(*point), text, QColor("#F2D544"))
    state.mark_modified()


def test_delete_key_removes_the_selected_comment(window, qt_app, make_pdf):
    from app.editor.object_editor import object_at
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    _note(state)
    _pump(qt_app)
    assert len(list(state.doc[0].annots())) == 1
    canvas.select_object(object_at(state.doc[0], fitz.Point(105, 105)))
    assert canvas.selected_object["kind"] == "annotation"
    QTest.keyClick(canvas.viewport(), Qt.Key.Key_Delete)
    assert list(state.doc[0].annots()) == []
    assert canvas.selected_object is None
    assert state.undo() and len(list(state.doc[0].annots())) == 1


def test_delete_key_removes_a_selected_link(window, qt_app, make_pdf):
    from app.editor.object_editor import object_at
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    state.begin_edit()
    state.doc[0].insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(72, 300, 200, 320),
                              "uri": "https://example.com"})
    state.mark_modified()
    _pump(qt_app)
    canvas.select_object(object_at(state.doc[0], fitz.Point(100, 310), include_links=True))
    QTest.keyClick(canvas.viewport(), Qt.Key.Key_Delete)
    assert state.doc[0].get_links() == []


def test_comment_menu_actions(window, qt_app, make_pdf, monkeypatch):
    window.open_path(str(make_pdf()))
    state = window.current_state()
    _note(state)
    page = state.doc[0]
    xref = next(page.annots()).xref

    monkeypatch.setattr(QInputDialog, "getMultiLineText",
                        staticmethod(lambda *a, **k: ("Agreed", True)))
    window.comments.run("reply", 0, xref)
    entries = annot.list_annotations(state.doc)
    parent = next(e for e in entries if e["xref"] == xref)
    reply = next(e for e in entries if e["reply_to"])
    assert reply["reply_to"] == parent["annotation_id"] and reply["content"] == "Agreed"

    window.comments.run("status:Resolved", 0, xref)
    item = window.sidebar.annotations.model.item_by_id(parent["annotation_id"])
    assert item.status == "Resolved"

    window.comments.run("delete", 0, xref)
    assert list(state.doc[0].annots()) == []   # the reply went with it
    assert state.undo() and len(annot.list_annotations(state.doc)) == 2


def test_highlight_note_can_be_edited(window, qt_app, make_pdf, monkeypatch):
    window.open_path(str(make_pdf()))
    state = window.current_state()
    state.begin_edit()
    highlight = state.doc[0].add_highlight_annot(fitz.Rect(72, 90, 200, 104))
    xref = highlight.xref
    state.mark_modified()
    monkeypatch.setattr(QInputDialog, "getMultiLineText",
                        staticmethod(lambda *a, **k: ("Wrong figure", True)))
    window.comments.run("note", 0, xref)
    page = state.doc[0]
    assert page.load_annot(xref).info["content"] == "Wrong figure"


def test_comments_panel_deletes_selected_rows_in_one_undo(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    state = window.current_state()
    _note(state, (100, 100), "one")
    _note(state, (100, 300), "two")
    _pump(qt_app)
    panel = window.sidebar.annotations
    panel.table.selectAll()
    assert len(panel.selected_ids()) == 2
    panel._delete_selected()
    assert list(state.doc[0].annots()) == []
    assert state.undo() and len(list(state.doc[0].annots())) == 2


def test_hidden_replies_are_not_clicked_instead_of_their_comment(make_state):
    from PyQt6.QtGui import QColor
    state = make_state()
    page = state.doc[0]
    note = annot.add_note(page, fitz.Point(100, 100), "parent", QColor("#F2D544"))
    annot.add_reply(page, note, "reply")
    hit = annot.annot_at(page, fitz.Point(102, 102))
    assert hit is not None and hit.info["content"] == "parent"


# --------------------------------------------------------------------------- #
#  1: fill form fields on the page
# --------------------------------------------------------------------------- #
def test_write_value_fills_every_kind_of_field(tmp_path):
    from app.state.document_state import DocumentState
    state = DocumentState()
    state.open_path(_form_pdf(tmp_path / "form.pdf"))
    try:
        stops = field_fill.fill_order(state)
        names = [field_fill.load_field(state, p, x)[1].field_name for p, x in stops]
        assert names == ["Name", "City", "Agree", "Color", "Size"]   # one stop per radio group

        by_name = {field_fill.load_field(state, p, x)[1].field_name: (p, x) for p, x in stops}
        assert field_fill.write_value(state, *by_name["Name"], "Ada Lovelace")
        assert field_fill.write_value(state, *by_name["Agree"], True)
        assert field_fill.write_value(state, *by_name["Color"], "Blue")
        values = _values(state)
        assert values["Name"] == "Ada Lovelace" and values["Color"] == "Blue"
        assert values["Agree"] not in ("Off", False, "")
        assert not field_fill.write_value(state, *by_name["Name"], "Ada Lovelace")  # unchanged

        # A radio click chooses that option, through the same path as Fill form.
        large = next(w for w in state.doc[0].widgets()
                     if w.field_name == "Size" and "Large" in engine.radio_options(w))
        assert field_fill.toggle_field(state, 0, large.xref)
        assert _values(state)["Size"] == "Large"
        assert state.undo() and _values(state)["Size"] == "Off"
    finally:
        state.close()


def test_field_rules_still_apply_on_the_page(tmp_path):
    from app.state.document_state import DocumentState
    state = DocumentState()
    state.open_path(_form_pdf(tmp_path / "form.pdf"))
    try:
        state.load_bytes(engine.save_rules(state.snapshot(), {"City": {"kind": "number"}}))
        page_index, xref = next((p, x) for p, x in field_fill.fill_order(state)
                                if field_fill.load_field(state, p, x)[1].field_name == "City")
        with pytest.raises(ValueError, match="number"):
            field_fill.write_value(state, page_index, xref, "Paris")
        assert field_fill.write_value(state, page_index, xref, "75")
        assert _values(state)["City"] == "75"
    finally:
        state.close()


def test_click_a_field_type_and_tab_to_the_next(window, qt_app, tmp_path):
    window.open_path(str(_form_pdf(tmp_path / "form.pdf")))
    _pump(qt_app, 40)
    state, canvas = window.current_state(), window.current_canvas()

    _click(canvas, _field_center(canvas, "Name"))
    session = canvas.field_editor
    assert session is not None and session.name == "Name"
    QTest.keyClicks(session.control, "Grace Hopper")
    QTest.keyClick(session.control, Qt.Key.Key_Tab)
    assert _values(state)["Name"] == "Grace Hopper"
    assert canvas.field_editor is not None and canvas.field_editor.name == "City"

    QTest.keyClicks(canvas.field_editor.control, "Arlington")
    QTest.keyClick(canvas.field_editor.control, Qt.Key.Key_Escape)   # Esc restores
    assert canvas.field_editor is None and _values(state)["City"] == ""

    _click(canvas, _field_center(canvas, "Agree"))                   # a click ticks it
    assert _values(state)["Agree"] not in ("Off", False, "")
    _click(canvas, _field_center(canvas, "Agree"))
    assert _values(state)["Agree"] in ("Off", False, "")

    assert state.undo() and state.undo() and state.undo()
    assert _values(state)["Name"] == ""


def test_shift_tab_goes_back_and_wraps(window, qt_app, tmp_path):
    window.open_path(str(_form_pdf(tmp_path / "form.pdf")))
    _pump(qt_app, 40)
    canvas = window.current_canvas()
    _click(canvas, _field_center(canvas, "Name"))
    QTest.keyClick(canvas.field_editor.control, Qt.Key.Key_Backtab)
    assert canvas.field_editor.name == "Size"           # wraps to the last stop
    QTest.keyClick(canvas.field_editor.control, Qt.Key.Key_Space)
    assert _values(window.current_state())["Size"] == "Small"
    canvas.field_editor.cancel()


def test_save_includes_the_field_being_typed(window, qt_app, tmp_path):
    path = _form_pdf(tmp_path / "form.pdf")
    window.open_path(str(path))
    _pump(qt_app, 40)
    canvas = window.current_canvas()
    _click(canvas, _field_center(canvas, "City"))
    QTest.keyClicks(canvas.field_editor.control, "Dayton")
    assert window.save()
    with fitz.open(str(path)) as saved:
        assert engine.values(saved)["City"] == "Dayton"


def test_read_only_and_locked_forms_are_not_opened(window, qt_app, tmp_path):
    path = _form_pdf(tmp_path / "form.pdf")
    with fitz.open(str(path)) as doc:
        for widget in doc[0].widgets():
            if widget.field_name == "Name":
                widget.field_flags |= 1
                widget.update()
        data = doc.tobytes()
    path.write_bytes(data)
    window.open_path(str(path))
    _pump(qt_app, 40)
    canvas = window.current_canvas()
    _click(canvas, _field_center(canvas, "Name"))
    assert canvas.field_editor is None
    assert "Name" not in [field_fill.load_field(canvas.state, p, x)[1].field_name
                          for p, x in field_fill.fill_order(canvas.state)]
