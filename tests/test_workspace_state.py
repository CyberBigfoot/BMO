"""Local persistence and optional-content controls introduced by the UX pass."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication

from app.state import tool_presets
from app.state.document_state import DocumentState
from app.ui.sidebar import LayersPanel
from app.utils import sidecar


def test_review_metadata_stays_in_the_local_sidecar(tmp_path):
    pdf = tmp_path / "review.pdf"
    pdf.write_bytes(b"%PDF-placeholder")
    metadata = {"42": {"status": "Resolved", "subject": "Legal"}}

    sidecar.set_review_metadata(pdf, metadata)

    assert sidecar.get_review_metadata(pdf) == metadata
    assert sidecar.load_sidecar(pdf)["review_metadata"] == metadata


class _Settings:
    def __init__(self):
        self.data = {}

    def get(self, key, default=None):
        return self.data.get(key, default)

    def set(self, key, value):
        self.data[key] = value


def test_tool_presets_are_personal_and_tool_scoped(monkeypatch):
    settings = _Settings()
    monkeypatch.setattr(tool_presets, "get_settings", lambda: settings)

    tool_presets.set_default("highlight", {"color": "#F2D544", "width": 2, "opacity": 0.7})
    tool_presets.save_preset("Yellow review", "highlight",
                             {"color": "#F2D544", "width": 2, "opacity": 0.7})

    assert tool_presets.default_for("highlight")["opacity"] == 0.7
    assert [preset["name"] for preset in tool_presets.list_presets("highlight")] == ["Yellow review"]
    assert tool_presets.list_presets("pen") == []


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


def test_layers_panel_toggles_a_document_layer(qt_app):
    source = fitz.open()
    source.new_page()
    source.add_ocg("Engineering notes")
    state = DocumentState()
    state.load_bytes(source.tobytes())
    source.close()
    state.mark_saved()

    panel = LayersPanel()
    panel.set_document(state)
    assert panel.list.count() == 1

    panel.list.item(0).setCheckState(Qt.CheckState.Unchecked)
    qt_app.processEvents()

    assert state.is_modified
    assert state.doc.layer_ui_configs()[0]["on"] == 0
    state.close()
