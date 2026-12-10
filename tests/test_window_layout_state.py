"""Restoring the window layout must never make panels unreachable.

An earlier build saved the splitter sizes on close without checking whether the
panels were on screen. Closing from the Home workspace (where both are hidden)
persisted ``0`` for each, and because QSplitter collapses children by default
the sidebar and the tool-options panel came back with no width at all — taking
the annotation colour/width controls and the thumbnails with them.
"""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from PyQt6.QtWidgets import QApplication

from app.viewer.pdf_canvas import Tool


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def window(qt_app, tmp_path, monkeypatch):
    """A MainWindow rooted at a throwaway %AppData%."""
    def _build(stored_settings: dict | None = None):
        appdata = tmp_path / "appdata"
        (appdata / "BMO").mkdir(parents=True, exist_ok=True)
        if stored_settings is not None:
            (appdata / "BMO" / "settings.json").write_text(
                json.dumps(stored_settings), encoding="utf-8")
        monkeypatch.setenv("APPDATA", str(appdata))

        import app.state.settings as settings_mod
        settings_mod._INSTANCE = None      # re-read the file we just wrote

        from app.main_window import MainWindow
        win = MainWindow()
        win.resize(1280, 820)
        win.show()
        return win, appdata

    built: list = []

    def _make(stored_settings=None):
        win, appdata = _build(stored_settings)
        built.append(win)
        return win, appdata

    yield _make

    # These tests build several MainWindows in one process, which the real app
    # never does. Tear each one down completely — close() stops the per-canvas
    # render threads and removes the application-wide event filter, and the
    # event pump lets Qt finish deleting before the next test starts.
    for win in built:
        win.close()
        win.deleteLater()
    qt_app.processEvents()


def _open_doc(win, tmp_path, pages=3):
    doc = fitz.open()
    for n in range(pages):
        doc.new_page().insert_text((72, 100), f"page {n}", fontsize=12)
    target = tmp_path / "doc.pdf"
    doc.save(str(target))
    doc.close()
    win.open_path(str(target))
    return target


def test_panels_survive_a_poisoned_settings_file(window, tmp_path, qt_app):
    """Zero widths written by the buggy build must be repaired, not obeyed."""
    win, _ = window({"sidebar_width": 0, "right_panel_width": 0})
    _open_doc(win, tmp_path)
    win.set_tool(Tool.HIGHLIGHT)
    qt_app.processEvents()

    assert win.right_panel.isVisible()
    assert win.right_panel.width() > 0, "tool options collapsed to nothing"
    assert win.sidebar.isVisible()
    assert win.sidebar.width() > 0, "sidebar collapsed to nothing"


def test_splitter_children_cannot_collapse(window):
    win, _ = window()
    assert win.splitter.childrenCollapsible() is False


def test_closing_from_home_does_not_persist_zero_widths(window, tmp_path):
    """Both panels are hidden on the Home screen — don't record that as a size."""
    win, appdata = window({"sidebar_width": 260, "right_panel_width": 240})
    win._save_window_state()

    saved = json.loads((appdata / "BMO" / "settings.json").read_text(encoding="utf-8"))
    assert saved["sidebar_width"] >= 180
    assert saved["right_panel_width"] >= 220


def test_undersized_stored_geometry_is_rejected(window):
    """A tiny restored window squeezes the ribbon and elides the page control."""
    win, _ = window()
    win.resize(300, 200)
    win._save_window_state()
    win._restore_window_state()

    assert win.width() >= 900
    assert win.height() >= 600


def test_page_count_is_visible_with_a_document_open(window, tmp_path, qt_app):
    win, _ = window({"sidebar_width": 0, "right_panel_width": 0})
    _open_doc(win, tmp_path, pages=3)
    qt_app.processEvents()

    assert win.page_input.maximum() == 3
    assert "3" in win.page_input.text(), win.page_input.text()


def test_annotation_colour_controls_are_present(window, tmp_path, qt_app):
    from PyQt6.QtWidgets import QPushButton

    win, _ = window({"sidebar_width": 0, "right_panel_width": 0})
    _open_doc(win, tmp_path)
    for tool in (Tool.HIGHLIGHT, Tool.UNDERLINE, Tool.STRIKE, Tool.PEN, Tool.STAMP):
        win.set_tool(tool)
        qt_app.processEvents()
        assert win.right_panel.isVisible(), f"{tool}: options panel hidden"
        assert win.right_panel.findChildren(QPushButton), f"{tool}: no colour controls"
