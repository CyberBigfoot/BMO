"""Regressions for the previously-audited bugs fixed in 1.1.0."""
from __future__ import annotations

import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QKeyEvent
from PyQt6.QtWidgets import QApplication

from app.state import settings as settings_mod
from app.state.settings import DEFAULTS, Settings
from app.viewer.pdf_canvas import PdfCanvas


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


# --------------------------------------------------------------- settings
def _settings_from(tmp_path, monkeypatch, stored: dict) -> Settings:
    target = tmp_path / "settings.json"
    target.write_text(json.dumps(stored), encoding="utf-8")
    monkeypatch.setattr(settings_mod, "settings_file", lambda: target)
    return Settings()


def test_stale_keys_are_dropped_on_load(tmp_path, monkeypatch):
    s = _settings_from(tmp_path, monkeypatch,
                       {"theme": "dark", "a_removed_feature_key": "junk"})

    assert s.get("theme") == "dark"
    assert "a_removed_feature_key" not in s.as_dict()


def test_user_authored_content_survives_the_filter(tmp_path, monkeypatch):
    """The tightened filter must not delete templates and presets.

    These three keys were written to settings.json without being declared in
    DEFAULTS; filtering on DEFAULTS alone would silently wipe them.
    """
    stored = {
        "form_templates": [{"name": "Invoice", "fields": []}],
        "tool_presets": [{"name": "Red pen", "tool": "pen"}],
        "tool_defaults": {"pen": {"width": 3}},
    }
    s = _settings_from(tmp_path, monkeypatch, stored)

    for key, value in stored.items():
        assert key in DEFAULTS, f"{key} must be declared or load() will drop it"
        assert s.get(key) == value


def test_every_persisted_key_is_declared():
    """Guard against reintroducing the data-loss bug with a new setting."""
    import re
    from pathlib import Path

    undeclared = set()
    for path in Path("app").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        for match in re.finditer(r'get_settings\(\)\.set\(\s*["\'](\w+)["\']', source):
            if match.group(1) not in DEFAULTS:
                undeclared.add(f"{match.group(1)} ({path})")
    assert not undeclared, f"settings written but not in DEFAULTS: {sorted(undeclared)}"


# ------------------------------------------------------------ arrow keys
def _press(widget, key):
    widget.keyPressEvent(QKeyEvent(QKeyEvent.Type.KeyPress, key,
                                   Qt.KeyboardModifier.NoModifier))


def test_arrow_keys_step_through_pages(qt_app, make_state):
    """The shortcuts dialog advertises these; nothing was bound before."""
    state = make_state(texts=("one", "two", "three"))
    canvas = PdfCanvas()
    canvas.set_document(state)
    canvas.resize(900, 700)
    try:
        canvas.go_to_page(0)
        assert canvas.current_page == 0

        _press(canvas, Qt.Key.Key_Right)
        assert canvas.current_page == 1
        _press(canvas, Qt.Key.Key_Right)
        assert canvas.current_page == 2

        # Must not run off the end of the document.
        _press(canvas, Qt.Key.Key_Right)
        assert canvas.current_page == 2

        _press(canvas, Qt.Key.Key_Left)
        assert canvas.current_page == 1
    finally:
        canvas.shutdown()
        canvas.deleteLater()


def test_arrow_keys_still_pan_when_zoomed_in(qt_app, make_state):
    """Page stepping must not steal the arrows from horizontal panning."""
    state = make_state(texts=("one", "two", "three"))
    canvas = PdfCanvas()
    canvas.set_document(state)
    canvas.resize(400, 500)
    try:
        canvas.set_zoom(4.0)           # now far wider than the viewport
        qt_app.processEvents()
        assert canvas.sceneRect().width() > canvas.viewport().width()

        canvas.go_to_page(1)
        _press(canvas, Qt.Key.Key_Right)
        assert canvas.current_page == 1, "should have panned, not changed page"
    finally:
        canvas.shutdown()
        canvas.deleteLater()


# ------------------------------------------------------- marquee zoom
def test_marquee_zoom_does_not_modify_the_document(qt_app, make_state):
    """Tool.ZOOM was in _RECT_TOOLS with no commit branch.

    Falling through to the generic annotation commit meant every marquee drag
    pushed a full undo snapshot and marked the document dirty, for a gesture
    that changes nothing but the view.
    """
    from PyQt6.QtCore import QRectF
    from app.viewer.pdf_canvas import Tool

    state = make_state()
    canvas = PdfCanvas()
    canvas.set_document(state)
    canvas.resize(900, 700)
    try:
        canvas.set_tool(Tool.ZOOM)
        before_zoom = canvas.zoom
        assert not state.is_modified and not state.can_undo

        slot = canvas._slots[0]
        region = QRectF(slot.rect.left() + 20, slot.rect.top() + 20, 120, 90)
        canvas._commit_rect(0, region)

        assert canvas.zoom > before_zoom, "the marquee should have zoomed in"
        assert not state.is_modified, "a view change must not dirty the document"
        assert not state.can_undo, "a view change must not push an undo snapshot"
    finally:
        canvas.shutdown()
        canvas.deleteLater()


# ------------------------------------------------------- signature temps
def test_typed_signature_temp_file_can_be_deleted():
    """mkstemp left the fd open, which locks the file on Windows."""
    from app.security import signatures

    path = signatures.render_typed_signature("Ada Lovelace")
    try:
        assert path.exists()
        path.unlink()          # raised PermissionError before the fix
        assert not path.exists()
    finally:
        path.unlink(missing_ok=True)
