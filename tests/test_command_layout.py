"""The ribbon's task-based layout: every command has one findable home.

These guard the November 2026 reorganization. Commands were regrouped and
some renamed to plainer words, so the tests check what a person relies on:
each command still exists, says where it lives and what it does, and can be
found in Find a tool (Ctrl+K) under its earlier name.
"""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtGui import QAction
from PyQt6.QtWidgets import QApplication, QGroupBox, QToolButton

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
    win.resize(1280, 820)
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


#: Earlier label -> current label. Every one must still be a live command.
RENAMED = {
    "Strike": "Strikethrough", "Note": "Sticky note", "Pen": "Draw",
    "Review list": "Comment list", "Flatten annotations": "Flatten comments",
    "Export annotations (XFDF)…": "Export comments (XFDF)…",
    "Import annotations (XFDF)…": "Import comments (XFDF)…",
    "Insert image": "Add image", "Merge": "Insert pages from PDF…",
    "Reverse": "Reverse order", "Scan one page": "Scan to PDF…",
    "Reset values": "Reset form", "Import": "Import data", "Fields": "Field list",
    "Encrypt": "Add password", "Remove password protection": "Remove password",
    "Go to": "Go to page",
    # Acrobat's names, November 30, 2026.
    "Merge files into PDF…": "Combine files…", "Delete page": "Delete pages…",
}

#: Every command the ribbon offered before the reorganization, by current name.
EXPECTED = {
    "Save", "Print", "Undo", "Redo", "Find", "Go to page", "Select", "Hand",
    "Open…", "Search my PDF folders", "Open PDF from URL…", "New blank PDF",
    "Create PDF from images…", "Create PDF from Office…", "Scan to PDF…",
    "Combine files…", "Build a Packet", "Save as", "Properties", "Attachments",
    "Copy text", "Copy area", "Settings",
    "Edit text", "Edit image", "Add text box", "Add image", "Add link",
    "Highlight", "Underline", "Strikethrough", "Sticky note", "Stamp", "Draw",
    "Rectangle", "Ellipse", "Line", "Arrow", "Distance", "Area", "Comment list",
    "Import comments (XFDF)…", "Export comments (XFDF)…", "Comment summary…",
    "Eraser", "Flatten comments",
    "Insert pages from PDF…", "Split", "Extract", "90° clockwise",
    "90° counter-clockwise", "180°", "Reverse order", "Delete pages…", "Crop", "Booklet",
    "Header & footer", "Bates numbering", "Watermark",
    "Recognize text (OCR)", "Clean scans", "Correct OCR text", "Export to Word",
    "Export tables", "Images…", "Embedded images…", "Text…", "Markdown…",
    "Create image PDF/A-2b copy…", "Reduce file size", "Batch processing",
    "Fill form", "Fill from my profile", "Type on form", "Import data", "JSON…", "XML…",
    "FDF…", "Reset form", "Flatten form fields", "Detect fields", "Text field",
    "Checkbox", "Radio group", "Dropdown", "Signature field", "Field list",
    "Field rules", "Tab order", "Place signature", "Sign with certificate",
    "Validate signatures",
    "Mark redactions", "Search & redact", "Find sensitive", "Apply redactions",
    "Check before sharing", "Sanitize document", "Add password", "Remove password",
    "Unlock restrictions…", "Record document hash", "Verify document hash", "Audit log",
    "Compare documents", "Shared review", "Preflight checks", "Tags & reading order",
    "Validate standards",
    "Zoom out", "Zoom in", "Zoom area", "Fit page", "Fit width", "Single", "Continuous",
    "Two-page", "Normal", "Night", "Sepia", "High contrast", "Read aloud", "Focus",
    "Present", "Second view",
    "Welcome tour", "Keyboard shortcuts", "Check for updates…",
    "Set as default PDF reader…", "Support diagnostics…", "Privacy policy", "About BMO",
}

#: Reachable before only by right-click, a keyboard key or Settings.
NEWLY_ON_RIBBON = {"Insert blank page", "Full screen", "Sidebar", "Compact ribbon"}


def test_no_command_was_removed_and_each_has_a_home(window):
    commands = _commands(window)
    assert not EXPECTED - set(commands), sorted(EXPECTED - set(commands))
    assert NEWLY_ON_RIBBON <= set(commands)
    assert set(RENAMED.values()) <= set(commands)
    for label, action in commands.items():
        assert action.property("command_path"), f"{label} has no location"
        description = action.property("description")
        assert description and description != label, f"{label} has no hover help"


def test_ribbon_shows_each_command_under_one_name(window):
    # A command may sit in two tabs only as the same action (Add text box is
    # also a text comment), never under a second label.
    labels_by_action = {}
    for button in window.ribbon.findChildren(QToolButton, "RibbonBtn"):
        action = button.defaultAction()
        if action is not None and not button.isHidden():
            labels_by_action.setdefault(id(action), set()).add(action.property("command_label"))
    assert all(len(labels) == 1 for labels in labels_by_action.values())
    visible = [b.accessibleName() for b in window.ribbon.findChildren(QToolButton, "RibbonBtn")
               if b.defaultAction() is not None]
    assert visible.count("Comment list") == 1
    for persistent in ("Save", "Undo", "Redo", "Print", "Find"):
        assert persistent not in visible  # one title-bar control each


@pytest.mark.parametrize("query, expected", [
    ("Encrypt", "Add password"), ("flatten annotations", "Flatten comments"),
    ("Review list", "Comment list"), ("Scan one page", "Scan to PDF"),
    ("page numbers", "Header & footer"), ("merge", "Insert pages from PDF"),
    ("Merge files into PDF", "Combine files"), ("Delete page", "Delete pages"),
])
def test_find_a_tool_still_finds_earlier_names(window, query, expected):
    from app.ui.command_palette import CommandPalette
    palette = CommandPalette(window)
    try:
        palette._refilter(query)
        top = [palette.list.item(i).text().split("\n")[0].split("    ")[0].strip()
               for i in range(min(3, palette.list.count()))]
        assert any(label.startswith(expected) for label in top), (query, top)
    finally:
        palette.close()


def test_find_a_tool_lists_only_commands(window):
    from app.ui.command_palette import collect_actions
    labels = {label for label, _shortcut, _action in collect_actions(window)}
    assert not {"(none)", "Name", "Last opened"} & labels
    assert {"Light theme", "Export comment list as Markdown"} <= labels


def test_new_ribbon_entries_work(window, make_pdf):
    from app.state.settings import get_settings
    assert window.open_path(make_pdf())
    state = window.current_state()
    commands = _commands(window)
    pages = state.page_count
    commands["Insert blank page"].trigger()
    assert state.page_count == pages + 1 and not state.doc[1].get_text().strip()
    assert state.undo() and state.page_count == pages

    density = get_settings().get("ribbon_density", "comfortable")
    commands["Compact ribbon"].trigger()
    assert get_settings().get("ribbon_density") != density
    assert commands["Compact ribbon"].isChecked() == (get_settings().get("ribbon_density") == "compact")
    commands["Compact ribbon"].trigger()
    assert get_settings().get("ribbon_density") == density

    assert commands["Full screen"].shortcut().toString() == "F11"
    assert commands["Sidebar"].shortcut().toString() == "F4"
    shown = window.sidebar.isVisible()
    commands["Sidebar"].trigger()
    assert window.sidebar.isVisible() != shown
    state.mark_saved()


def test_start_screen_reaches_every_way_to_create_a_pdf(window, monkeypatch):
    calls = []
    monkeypatch.setattr(window, "import_docx", lambda: calls.append("office"))
    monkeypatch.setattr(window.scans, "capture", lambda: calls.append("scan"))
    # Signals bound at construction keep the original slots; rebind for the test.
    window.home.office_pdf_requested.disconnect()
    window.home.scan_requested.disconnect()
    window.home.office_pdf_requested.connect(window.import_docx)
    window.home.scan_requested.connect(window.scans.capture)
    window.home.office_pdf_button.click()
    window.home.scan_button.click()
    assert calls == ["office", "scan"]
    names = [b.text() for b in window.home.action_buttons]
    assert names == ["Open PDF", "Search my PDF folders", "New PDF", "Combine files",
                     "Images to PDF", "Office to PDF", "Scan to PDF", "Build a Packet"]


def test_settings_are_grouped_and_explained(qt_app, tmp_path, monkeypatch):
    from app.state import settings
    monkeypatch.setattr(settings, "settings_file", lambda: tmp_path / "settings.json")
    monkeypatch.setattr(settings, "_INSTANCE", settings.Settings())
    from app.ui.dialogs.settings_dialog import SettingsDialog
    dialog = SettingsDialog()
    try:
        titles = [box.title() for box in dialog.findChildren(QGroupBox)]
        assert titles == ["Appearance", "Opening documents", "Saving and recovery",
                          "Privacy and security", "This computer"]
        controls = [dialog.theme, dialog.ui_scale, dialog.density, dialog.startup,
                    dialog.zoom, dialog.view, dialog.recent, dialog.autosave,
                    dialog.recovery, dialog.autolock, dialog.clipboard, dialog.print_wm,
                    dialog.language, dialog.updates, dialog.merge_menu]
        assert len(controls) == 15
        for control in controls:
            assert control.toolTip(), control
            assert isinstance(control.parent(), QGroupBox)
    finally:
        dialog.deleteLater()
