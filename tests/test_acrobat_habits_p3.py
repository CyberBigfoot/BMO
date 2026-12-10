"""Priority 3 fixes from the November 30, 2026 UX audit (BMO_UX_AUDIT_2026-11-30.md).

Polish an Acrobat or Foxit user notices: ribbon group names, a clearer status
bar, Layers only for PDFs with layers, a real stamp palette (standard, dynamic,
Sign here and picture stamps), the comment types Acrobat and Foxit offer, a
readable saved-styles box, and Add initials beside Place signature.
"""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QAction
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QFileDialog, QInputDialog, QToolButton

from app.editor import annotation_tools as annot
from app.viewer.pdf_canvas import Tool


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


def _pump(app, n=20):
    for _ in range(n):
        app.processEvents()


def _scene_point(canvas, page, point):
    """Scene position of an unrotated page point."""
    return canvas.pdf_rect_to_scene(page, fitz.Rect(point, point)).center()


def _word_rect(state, text, page=0):
    return next(fitz.Rect(w[:4]) for w in state.doc[page].get_text("words") if w[4] == text)


_HELD_PAGES = []


def _page(state, number=0):
    """The page, kept alive: PyMuPDF annotations need their page object."""
    page = state.doc[number]
    _HELD_PAGES.append(page)
    del _HELD_PAGES[:-8]
    return page


def _kinds(state, number=0):
    page = state.doc[number]
    return [annot.annotation_kind(state.doc, a) for a in page.annots()]


# --------------------------------------------------------------------------- #
#  16: group names under the ribbon buttons
# --------------------------------------------------------------------------- #
def test_group_names_show_in_comfortable_density_only(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    window.select_ribbon_tab("Comment")
    _pump(qt_app)
    page = window.ribbon_stack.currentWidget()
    page.fit(10_000)                         # room for every group
    expanded = [g for g in page.groups if not g.is_collapsed()]
    assert expanded and all(g.caption.isVisible() for g in expanded)
    assert {g.caption.text() for g in expanded} <= {g.title for g in page.groups}
    # A caption never makes its group wider than its buttons.
    for group in expanded:
        margins = group.layout().contentsMargins()
        assert group.width_for(group.EXPANDED) == group.row.sizeHint().width() + margins.left() + margins.right()
    comfortable = window.ribbon_stack.height()

    window.toggle_ribbon_density()          # compact
    _pump(qt_app)
    assert not any(g.caption.isVisible() for g in page.groups)
    assert window.ribbon_stack.height() < comfortable
    window.toggle_ribbon_density()
    _pump(qt_app)
    assert all(g.caption.isVisible() for g in page.groups)
    page.fit(10_000)
    assert all(g.caption.text() for g in page.groups)


def test_a_folded_group_keeps_its_name_on_the_dropdown_not_twice(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    window.select_ribbon_tab("Comment")
    _pump(qt_app)
    page = window.ribbon_stack.currentWidget()
    group = page.groups[-1]
    group.set_mode(group.FOLDED)
    assert group.collapsed_button.isVisible() and group.caption.text() == ""
    group.set_mode(group.EXPANDED)
    assert group.caption.text() and group.caption.toolTip() == group.title


# --------------------------------------------------------------------------- #
#  17: status bar
# --------------------------------------------------------------------------- #
def test_status_bar_names_signatures_and_toggles_the_fit(window, qt_app, make_pdf, monkeypatch):
    window.open_path(str(make_pdf()))
    canvas = window.current_canvas()
    shown = window.status.health.text().replace("&&", "&")
    assert shown in ("Signatures & security", "Security")
    assert "_" not in window.status.health.text().replace("&&", "")   # no stray mnemonic
    assert window.status.health.accessibleName() == "Signatures and security"

    window.toggle_fit()                      # fit width (default) -> fit page
    assert canvas.zoom_mode == "fit_page" and window.status.fit.text() == "Fit width"
    window.status.fit.click()                # the status bar button
    assert canvas.zoom_mode == "fit_width" and window.status.fit.text() == "Fit page"
    canvas.set_zoom(1.0)
    assert window.status.fit.text() == "Fit page"

    titles = []
    monkeypatch.setattr(QDialog, "exec", lambda self: titles.append(self.windowTitle()) or 0)
    window.health.show()
    assert titles == ["Signatures & security"]


# --------------------------------------------------------------------------- #
#  18: Layers only for PDFs with layers
# --------------------------------------------------------------------------- #
def test_layers_rail_button_is_dimmed_without_layers(window, qt_app, make_pdf, tmp_path):
    from app.ui.navigation_rail import NavigationRail
    rail = window.findChild(NavigationRail)
    assert not rail.layers_button.isEnabled()            # no document
    layered = tmp_path / "layered.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        ocg = doc.add_ocg("Notes", on=True)
        page.insert_text((72, 72), "On a layer", oc=ocg)
        doc.save(layered)
    window.open_path(str(layered))
    _pump(qt_app)
    assert rail.layers_button.isEnabled() and rail.layers_button.toolTip() == "Layers"
    rail.layers_button.click()
    assert window.sidebar.tabs.currentWidget() is window.sidebar.layers

    window.open_path(str(make_pdf()))                       # a PDF without layers
    _pump(qt_app)
    assert not rail.layers_button.isEnabled()
    assert "no layers" in rail.layers_button.toolTip()
    assert window.sidebar.tabs.currentWidget() is not window.sidebar.layers


# --------------------------------------------------------------------------- #
#  19: stamps
# --------------------------------------------------------------------------- #
def _baked_text(state, page=0):
    data = state.doc.tobytes()
    with fitz.open(stream=data, filetype="pdf") as copy:
        copy.bake()
        return copy[page].get_text()


def test_every_kind_of_stamp_is_a_stamp_comment(window, qt_app, make_pdf, tmp_path):
    from app.editor import stamps
    window.open_path(str(make_pdf()))
    state = window.current_state()
    page = state.doc[0]
    seal = tmp_path / "Company seal.png"
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 60, 30), 0)
    pix.set_rect(pix.irect, (200, 20, 20))
    pix.save(seal)
    added = stamps.add_image(seal)
    assert added.parent == stamps.library_dir() and stamps.catalog("image")[0]["label"] == "Company seal"

    y = 120
    for kind in ("standard", "dynamic", "sign_here", "image"):
        for choice in stamps.catalog(kind)[:2]:
            stamps.place(page, fitz.Point(72, y), choice, name="Pat Example")
            y += 48
    placed = list(page.annots())
    assert len(placed) == 7 and all(a.type[0] == fitz.PDF_ANNOT_STAMP for a in placed)
    dynamic = [a.info["content"] for a in placed if "By Pat Example at" in a.info["content"]]
    assert len(dynamic) == 2
    text = _baked_text(state)
    for word in ("APPROVED", "NOT APPROVED", "REVIEWED", "SIGN HERE", "INITIAL HERE",
                 "By Pat Example"):
        assert word in text, word
    assert stamps.remove_image(added) and not stamps.catalog("image")
    assert not stamps.remove_image(seal)                      # never outside the library
    assert seal.exists()


def test_dynamic_stamps_keep_their_artwork_when_restyled_or_moved(make_state):
    from app.editor import stamps
    state = make_state()
    page = state.doc[0]
    stamp = stamps.place(page, fitz.Point(100, 300), {"kind": "dynamic", "label": "RECEIVED"},
                         name="Pat Example")
    stamp.set_opacity(0.5)
    stamp.update()
    assert "RECEIVED" in _baked_text(state) and "Pat Example" in _baked_text(state)


@pytest.mark.parametrize("rotation", (90, 180, 270))
def test_vector_and_picture_stamps_read_upright_on_rotated_pages(rotation, tmp_path):
    from app.editor import stamps
    doc = fitz.open()
    page = doc.new_page()
    page.set_rotation(rotation)
    stamps.place(page, fitz.Point(60, 80) * page.derotation_matrix,
                 {"kind": "sign_here", "label": "SIGN HERE"})
    doc.bake()
    lines = {}
    for block in doc[0].get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line["spans"]).strip()
            lines[text] = (round(line["dir"][0], 1), round(line["dir"][1], 1))
    reference = fitz.open()
    ref_page = reference.new_page()
    ref_page.set_rotation(rotation)
    ref_page.insert_text(fitz.Point(60, 300) * ref_page.derotation_matrix, "REF",
                         rotate=rotation)
    ref_dir = next(line["dir"] for block in ref_page.get_text("dict")["blocks"]
                   for line in block.get("lines", []))
    assert lines["SIGN HERE"] == (round(ref_dir[0], 1), round(ref_dir[1], 1))


def test_stamp_tool_places_the_picked_stamp_without_a_prompt(window, qt_app, make_pdf, monkeypatch):
    from app.editor import stamps
    window.open_path(str(make_pdf()))
    state = window.current_state()
    monkeypatch.setattr(QInputDialog, "getItem", lambda *a: pytest.fail("no stamp prompt"))
    window.set_tool(Tool.STAMP)
    _pump(qt_app)
    panel = window.right_panel
    assert panel.stamp_tiles and panel.stamp_tiles[0][0].isChecked()
    panel.stamp_category.setCurrentIndex(panel.stamp_category.findData("sign_here"))
    _pump(qt_app)
    assert stamps.current_choice() == {"kind": "sign_here", "label": "SIGN HERE"}
    tile, choice = panel.stamp_tiles[1]
    tile.click()
    assert stamps.current_choice() == choice and tile.isChecked()
    window.on_stamp_requested(0, fitz.Point(80, 400))
    stamp = next(_page(state).annots(types=(fitz.PDF_ANNOT_STAMP,)))
    assert stamp.info["content"] == choice["label"]

    panel.stamp_category.setCurrentIndex(panel.stamp_category.findData("image"))
    _pump(qt_app)
    assert not panel.stamp_tiles                             # empty library: a hint instead


# --------------------------------------------------------------------------- #
#  20: the comment types Acrobat and Foxit offer
# --------------------------------------------------------------------------- #
NEW_COMMENT_COMMANDS = {
    "Insert text": "Comment > Mark up text > More markup",
    "Replace text": "Comment > Mark up text > More markup",
    "Squiggly underline": "Comment > Mark up text > More markup",
    "Area highlight": "Comment > Mark up text > More markup",
    "Callout": "Comment > Draw > Shapes",
    "Attach file": "Comment > Add comments",
    "Cloud": "Comment > Draw > Shapes",
    "Polygon": "Comment > Draw > Shapes",
    "Polyline": "Comment > Draw > Shapes",
}


def test_new_comment_types_have_a_home_and_a_permission(window):
    from app.security import permissions
    commands = _commands(window)
    for label, path in NEW_COMMENT_COMMANDS.items():
        assert label in commands, label
        assert commands[label].property("command_path") == path, (label, commands[label].property("command_path"))
        assert permissions.COMMAND_PERMISSIONS[label] == permissions.ANNOTATE
        assert commands[label].property("canvas_tool")


def test_dragging_across_text_marks_the_words(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    window.set_tool(Tool.SQUIGGLY)
    alpha, bravo = _word_rect(state, "Alpha"), _word_rect(state, "bravo")
    start = _scene_point(canvas, 0, alpha.tl + (2, 4))
    end = _scene_point(canvas, 0, bravo.br - (2, 4))
    assert canvas._begin_markup_drag(0, start)
    canvas._extend_markup_drag(end)
    canvas._finish_markup_drag(end)
    squiggly = next(_page(state).annots(types=(fitz.PDF_ANNOT_SQUIGGLY,)))
    assert squiggly.rect.x0 <= alpha.x0 + 1 and squiggly.rect.x1 >= bravo.x1 - 1
    assert squiggly.rect.x1 < _word_rect(state, "charlie").x0
    # Starting beside the text drags a box instead.
    assert not canvas._begin_markup_drag(0, _scene_point(canvas, 0, fitz.Point(300, 400)))


def test_area_highlight_is_named_for_what_it_is(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    window.set_tool(Tool.AREA_HIGHLIGHT)
    rect = canvas.pdf_rect_to_scene(0, fitz.Rect(100, 300, 300, 420))
    canvas._commit_rect(0, rect)
    assert _kinds(state) == ["Area highlight"]
    entry = annot.list_annotations(state.doc)[0]
    assert entry["type"] == "Area highlight"


def test_replace_text_strikes_the_words_and_groups_a_caret(window, qt_app, make_pdf, monkeypatch):
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    asked = []
    monkeypatch.setattr(QInputDialog, "getMultiLineText",
                        lambda parent, title, label, text="": asked.append((label, text)) or ("delta", True))
    window.set_tool(Tool.REPLACE_TEXT)
    bravo = _word_rect(state, "bravo")
    point = _scene_point(canvas, 0, (bravo.tl + bravo.br) / 2)
    assert canvas._begin_markup_drag(0, point)
    canvas._finish_markup_drag(point)
    assert asked == [("Replace “bravo” with:", "bravo")]
    kinds = sorted(_kinds(state))
    assert kinds == ["Inserted text", "Replace text"]
    listed = annot.list_annotations(state.doc)
    assert [(e["type"], e["content"]) for e in listed] == [("Replace text", "delta")]
    # Deleting the comment removes its caret too; Undo brings both back.
    window.comments.delete(0, listed[0]["xref"])
    assert list(_page(state).annots()) == []
    assert state.undo() and len(list(_page(state).annots())) == 2


def test_insert_text_puts_a_caret_with_the_new_text(window, qt_app, make_pdf, monkeypatch):
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    monkeypatch.setattr(QInputDialog, "getMultiLineText", lambda *a: ("and delta", True))
    window.set_tool(Tool.INSERT_TEXT)
    canvas._handle_click_tool(0, _scene_point(canvas, 0, fitz.Point(160, 96)))
    caret = next(_page(state).annots(types=(fitz.PDF_ANNOT_CARET,)))
    assert caret.info["content"] == "and delta"
    assert annot.list_annotations(state.doc)[0]["type"] == "Inserted text"


def test_callout_is_typed_in_place_and_keeps_its_arrow(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    window.set_tool(Tool.CALLOUT)
    assert window.right_panel.isVisible()
    window.on_callout_requested(0, fitz.Point(100, 300), fitz.Point(260, 220))
    session = canvas.field_editor
    assert session is not None and session.callout == fitz.Point(100, 300)
    assert session._leader is not None
    QTest.keyClicks(session.control, "Check this figure")
    assert session.finish()
    callout = next(_page(state).annots(types=(fitz.PDF_ANNOT_FREE_TEXT,)))
    assert annot.annotation_kind(state.doc, callout) == "Callout"
    assert callout.rect.contains(fitz.Point(101, 299))       # the box spans the arrow

    window.on_textbox_edit_requested(0, callout.xref)        # retype it
    editing = canvas.field_editor
    assert editing.callout is not None and editing.control.toPlainText() == "Check this figure"
    box = editing._pdf_rect()
    assert box.x0 > 200 and box.height < 60                   # just the text box
    editing.control.setPlainText("Check this")
    assert editing.finish()
    again = next(_page(state).annots(types=(fitz.PDF_ANNOT_FREE_TEXT,)))
    assert annot.annotation_kind(state.doc, again) == "Callout"
    assert again.info["content"] == "Check this"


def _click(canvas, scene_point, double=False):
    pos = canvas.mapFromScene(scene_point)
    if double:
        QTest.mouseDClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    else:
        QTest.mouseClick(canvas.viewport(), Qt.MouseButton.LeftButton, pos=pos)


@pytest.mark.parametrize("tool,kind,annot_type", (
    (Tool.CLOUD, "Cloud", fitz.PDF_ANNOT_POLYGON),
    (Tool.POLYGON, "Polygon", fitz.PDF_ANNOT_POLYGON),
    (Tool.POLYLINE, "Polyline", fitz.PDF_ANNOT_POLY_LINE),
))
def test_click_corners_then_double_click(window, qt_app, make_pdf, tool, kind, annot_type):
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    window.set_tool(tool)
    corners = [fitz.Point(120, 300), fitz.Point(300, 300), fitz.Point(300, 420)]
    canvas.ensureVisible(canvas.pdf_rect_to_scene(0, fitz.Rect(100, 280, 320, 440)))
    _pump(qt_app)
    for corner in corners[:-1]:
        _click(canvas, _scene_point(canvas, 0, corner))
    assert len(canvas._poly_points) == 2 and canvas._temp_item is not None
    _click(canvas, _scene_point(canvas, 0, corners[-1]), double=True)
    _pump(qt_app)
    page = _page(state)
    shapes = list(page.annots())
    assert [a.type[0] for a in shapes] == [annot_type]
    assert _kinds(state) == [kind]
    vertices = shapes[0].vertices
    assert len(vertices) == 3
    assert abs(vertices[0][0] - 120) < 2 and abs(vertices[2][1] - 420) < 2


def test_polygon_keys_finish_take_back_and_cancel(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    window.set_tool(Tool.POLYGON)
    for x, y in ((120, 300), (300, 300), (300, 420), (200, 500)):
        canvas._add_poly_point(0, _scene_point(canvas, 0, fitz.Point(x, y)))
    QTest.keyClick(canvas, Qt.Key.Key_Backspace)
    assert len(canvas._poly_points) == 3
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    assert canvas._poly_points == [] and canvas.tool == Tool.POLYGON   # Esc dropped the shape only
    for x, y in ((120, 300), (300, 300), (300, 420)):
        canvas._add_poly_point(0, _scene_point(canvas, 0, fitz.Point(x, y)))
    QTest.keyClick(canvas, Qt.Key.Key_Return)
    assert _kinds(state) == ["Polygon"]
    # Two corners are not a polygon: nothing is added.
    canvas._add_poly_point(0, _scene_point(canvas, 0, fitz.Point(50, 50)))
    canvas._add_poly_point(0, _scene_point(canvas, 0, fitz.Point(90, 50)))
    assert not canvas.finish_poly() and _kinds(state) == ["Polygon"]


def test_attach_file_embeds_the_file_in_a_comment(window, qt_app, make_pdf, tmp_path, monkeypatch):
    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    source = tmp_path / "Invoice 42.txt"
    source.write_bytes(b"Total: 42.00")
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(source), ""))
    window.set_tool(Tool.ATTACH_FILE)
    canvas._handle_click_tool(0, _scene_point(canvas, 0, fitz.Point(500, 120)))
    paperclip = next(_page(state).annots(types=(fitz.PDF_ANNOT_FILE_ATTACHMENT,)))
    assert paperclip.get_file() == b"Total: 42.00"
    assert annot.list_annotations(state.doc)[0]["type"] == "Attachment"
    saved = tmp_path / "copy.txt"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a, **k: (str(saved), ""))
    window.comments.run("save_file", 0, paperclip.xref)
    assert saved.read_bytes() == b"Total: 42.00"


def test_everyday_comment_groups_stay_open_while_others_fold(window, qt_app, make_pdf):
    """The new comment types must not push Sticky note and Highlight into
    dropdowns: the less-used groups go icon-only first."""
    window.open_path(str(make_pdf()))
    window.select_ribbon_tab("Comment")
    _pump(qt_app)
    page = window.ribbon_stack.currentWidget()
    index = {g.title: i for i, g in enumerate(page.groups)}
    widths = {(i, m): g.width_for(m) for i, g in enumerate(page.groups) for m in (0, 1, 2)}
    everyday = (index["Mark up text"], index["Add comments"])
    modes = [0 if i in everyday else 2 for i in range(len(page.groups))]
    page.fit(page.required_width(modes, widths))
    assert [g.mode() for g in page.groups] == modes
    page.fit(page.required_width(modes, widths) - 1)          # a pixel less
    assert page.groups[index["Mark up text"]].mode() == 0
    assert page.groups[index["Add comments"]].is_collapsed()
    page.fit(10_000)
    # Forms & Sign: Fill and Signatures (with Add initials) are the everyday pair.
    forms = window.ribbon_stack.widget(window.ribbon_tabs["Forms & Sign"][0])
    keep = {g.title: g.keep for g in forms.groups}
    assert keep["Fill"] > keep["Signatures"] > keep["Form values"]


# --------------------------------------------------------------------------- #
#  21: panel copy
# --------------------------------------------------------------------------- #
def test_markup_hint_and_saved_styles_box_are_readable(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    window.set_tool(Tool.HIGHLIGHT)
    _pump(qt_app)
    panel = window.right_panel
    texts = [label.text() for label in panel.findChildren(type(panel._title)) if label.isVisible()]
    assert any("drag across text to highlight" in t for t in texts)
    assert not any("Drag on the page to draw" in t for t in texts)
    combo = panel.preset_combo
    needed = combo.fontMetrics().horizontalAdvance(combo.itemText(0))
    assert combo.width() >= needed + 20


# --------------------------------------------------------------------------- #
#  22: Add initials
# --------------------------------------------------------------------------- #
def test_add_initials_sits_beside_place_signature(window, qt_app, make_pdf, tmp_path, monkeypatch):
    from app import main_window as mw_module
    from app.state.settings import get_settings
    from app.security import permissions
    commands = _commands(window)
    assert commands["Add initials"].property("command_path") == "Forms & Sign > Signatures"
    assert permissions.COMMAND_PERMISSIONS["Add initials"] == permissions.COMMAND_PERMISSIONS["Place signature"]
    group = next(g for g in window.ribbon_stack.widget(window.ribbon_tabs["Forms & Sign"][0]).groups
                 if g.title == "Signatures")
    labels = [b.defaultAction().property("command_label") for b in group.buttons if b.defaultAction()]
    assert labels.index("Add initials") == labels.index("Place signature") + 1

    window.open_path(str(make_pdf()))
    state, canvas = window.current_state(), window.current_canvas()
    get_settings().set("stamp_name", "Pat Q. Example")
    picture = tmp_path / "initials.png"
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 20), 0)
    pix.set_rect(pix.irect, (20, 30, 90))
    pix.save(picture)
    opened = []

    class FakeDialog:
        def __init__(self, parent, default_name="", initials=False):
            opened.append((default_name, initials))
        def exec(self):
            return 1
        def signature_path(self):
            return str(picture)
        def is_temporary(self):
            return False

    monkeypatch.setattr(mw_module, "SignatureDialog", FakeDialog)
    window.add_initials()
    assert canvas.tool == Tool.SIGN and canvas.sign_kind == "initials"
    assert window.right_panel._title.text() == "Initials"
    point = _scene_point(canvas, 0, fitz.Point(400, 600))
    requested = []
    canvas.signature_area_requested.connect(lambda page, rect: requested.append(rect))
    canvas._commit_rect(0, QRectF(point, point))             # a click
    assert requested and requested[0].width == pytest.approx(70, abs=1)
    assert opened == [("PQE", True)]
    assert state.doc[0].get_images()
    window.sign_document()
    assert canvas.sign_kind == "signature"
