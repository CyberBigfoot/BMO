"""December 1, 2026 audit: the app reads the way a person (and an Acrobat user) expects.

See BMO_UX_AUDIT_2026-12-01.md.
"""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication, QFileDialog, QInputDialog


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


def _pump(qt_app, n=5):
    for _ in range(n):
        qt_app.processEvents()


def test_an_icon_only_group_keeps_a_name_under_it(window, qt_app, make_pdf):
    window.open_path(str(make_pdf()))
    window.select_ribbon_tab("Comment")
    _pump(qt_app)
    page = window.ribbon_stack.currentWidget()
    manage = next(g for g in page.groups if g.title == "Manage comments")
    manage.set_mode(manage.FOLDED_ICON)
    assert manage.caption.isVisible() and manage.caption.text() == "Manage"
    assert manage.caption.toolTip() == "Manage comments"
    needed = manage.caption.fontMetrics().horizontalAdvance("Manage")
    assert manage.width_for(manage.FOLDED_ICON) >= needed
    manage.set_mode(manage.FOLDED)                    # the name is on the button
    assert manage.caption.text() == ""
    manage.set_mode(manage.EXPANDED)
    assert manage.caption.text() == "Manage comments"
    # Compact density hides captions, so an icon fold is just the icon again.
    window.toggle_ribbon_density()
    _pump(qt_app)
    manage.set_mode(manage.FOLDED_ICON)
    assert not manage.caption.isVisible()
    window.toggle_ribbon_density()


def test_export_images_offers_every_page_by_default(qt_app):
    from app.ui.dialogs.export_images_dialog import ExportImagesDialog
    # The sidebar always has the current page selected; that alone must not
    # shrink the export to one page.
    dialog = ExportImagesDialog(8, 2, [2])
    assert dialog.chosen is None and dialog.values() == ("png", 150, list(range(8)))
    dialog.this.setChecked(True)
    assert dialog.values()[2] == [2]
    several = ExportImagesDialog(8, 0, [1, 2, 5])
    assert several.values()[2] == [1, 2, 5]           # a real selection is the default
    several.format.setCurrentIndex(3)
    assert several.values()[0] == "svg" and not several.sharpness.isEnabled()
    for d in (dialog, several):
        d.deleteLater()


def test_watermark_dialog_speaks_plainly_and_returns_codes(qt_app):
    from app.ui.dialogs.watermark_dialog import WatermarkDialog
    dialog = WatermarkDialog()
    try:
        assert dialog.position.currentText() == "Middle of the page"
        dialog.position.setCurrentIndex(1)
        dialog.image_radio.setChecked(True)
        values = dialog.values()
        assert values["position"] == "tile" and values["scale"] == 0.5
        # Picture mode hides the font settings instead of greying them out.
        assert not dialog.form.isRowVisible(dialog.font) and dialog.form.isRowVisible(dialog.scale)
    finally:
        dialog.deleteLater()


def test_header_footer_buttons_insert_fill_ins(qt_app):
    from app.ui.dialogs.header_footer_dialog import HeaderFooterDialog
    dialog = HeaderFooterDialog()
    try:
        field = dialog.fields["header_right"]
        dialog.last_field = field
        dialog._insert("{date}")
        assert field.text() == "{date}"
        assert dialog.values()["segments"]["footer_center"] == "Page {page} of {total}"
    finally:
        dialog.deleteLater()


def test_split_here_splits_at_the_page_you_right_clicked(window, qt_app, make_pdf, tmp_path,
                                                         monkeypatch):
    window.open_path(str(make_pdf(("one", "two", "three", "four"))))
    asked = []

    def get_item(_parent, _title, _label, items, *rest):
        asked.extend(items)
        return items[0], True
    monkeypatch.setattr(QInputDialog, "getItem", get_item)
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(tmp_path))
    from PyQt6.QtWidgets import QMessageBox
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: None)
    window.on_thumb_context("split_here", [2])       # page 3; the current page is 1
    assert asked[0] == "Two files: pages 1–2 and pages 3–4"
    assert len(list(tmp_path.glob("*_part*.pdf"))) == 2


def test_insert_from_pdf_goes_after_the_chosen_page(window, qt_app, make_pdf, monkeypatch):
    window.open_path(str(make_pdf(("one", "two", "three"))))
    extra = make_pdf(("new",), name="extra.pdf")
    state = window.current_state()
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *a, **k: (str(extra), ""))
    monkeypatch.setattr(QInputDialog, "getItem", lambda _p, _t, _l, items, *r: (items[0], True))
    window.merge_pdf(page=1)                          # "After page 2" is offered first
    assert [state.doc[i].get_text().strip() for i in range(4)] == ["one", "two", "new", "three"]


@pytest.mark.parametrize(("error", "expected"), [
    (RuntimeError("code=2: cannot open document"), "damaged"),
    (PermissionError(13, "Permission denied"), "isn't allowed"),
    (OSError(28, "No space left on device"), "disk is full"),
    (FileNotFoundError(2, "No such file or directory"), "can't be found"),
    ("HTTPSConnectionPool(host='x'): Max retries exceeded", "couldn't reach"),
    (KeyError("page"), "Something unexpected"),
    (MemoryError(), "enough free memory"),
])
def test_library_errors_become_plain_reasons(error, expected, tmp_path, monkeypatch):
    from app.utils import plain_errors
    monkeypatch.setattr("app.utils.paths.logs_dir", lambda: tmp_path)
    reason, detail = plain_errors.explain(error)
    assert expected in reason and detail
    for library_text in ("code=", "Errno", "KeyError", "ConnectionPool", "'page'"):
        assert library_text not in reason


def test_bmo_sentences_pass_through_and_details_are_logged(tmp_path, monkeypatch):
    from app.ui import messages
    monkeypatch.setattr("app.utils.paths.logs_dir", lambda: tmp_path)
    own = ValueError("A document must keep at least one page.")
    assert messages.explain(own) == ("A document must keep at least one page.", "")
    assert messages.explain("Total: a value is required.")[1] == ""
    text = messages.compose("Save", "Couldn't save the document.", OSError(28, "No space left"))
    assert text.startswith("Couldn't save the document.\n\nThe disk is full")
    assert "Errno" not in text
    assert "No space left" in (tmp_path / "errors.log").read_text(encoding="utf-8")
    # A plain first part is kept when the rest is library text.
    assert messages.explain("BMO couldn't read this picture: cannot identify image file")[0] \
        .startswith("BMO couldn't read this picture.")


def test_report_shows_only_the_plain_text(qt_app, tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QMessageBox
    from app.ui import messages
    monkeypatch.setattr("app.utils.paths.logs_dir", lambda: tmp_path)
    shown = []
    monkeypatch.setattr(QMessageBox, "critical", lambda _p, title, text: shown.append((title, text)))
    messages.report(None, "Open PDF", "Couldn't open the document.",
                    RuntimeError("code=7: no objects found"), "critical")
    assert shown == [("Open PDF", "Couldn't open the document.\n\n"
                                  "The file is damaged, or it isn't the kind of file its name says.")]


def test_find_a_tool_has_a_close_button(window, qt_app):
    from app.ui.command_palette import CommandPalette
    palette = CommandPalette(window)
    palette.show()
    _pump(qt_app)
    try:
        assert palette.windowTitle() == "Find a tool"
        assert palette.close_button.isVisible() and "Esc" in palette.close_button.toolTip()
        assert "Esc to close" in palette.hint.text()
        palette.close_button.click()
        _pump(qt_app)
        assert not palette.isVisible() and palette.result() == 0
    finally:
        palette.deleteLater()


def test_delete_is_disabled_for_every_page(window, qt_app, make_pdf):
    from app.ui.dialogs.organize_pages_dialog import OrganizePagesDialog
    window.open_path(str(make_pdf(("one", "two"))))
    dialog = OrganizePagesDialog(window, window.current_state())
    try:
        dialog.pages.select_pages([0, 1])
        dialog._update_buttons()
        assert not dialog.buttons["delete"].isEnabled()   # a PDF keeps one page
        assert "2 pages selected" in dialog.selected_label.text()
        dialog.pages.select_pages([1])
        dialog._update_buttons()
        assert dialog.buttons["delete"].isEnabled()
    finally:
        dialog.close()
        dialog.deleteLater()
