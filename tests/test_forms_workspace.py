"""Focused coverage for the reusable, host-owned Forms workspace."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from PyQt6.QtWidgets import QApplication

from app.ui.forms_workspace import FormsWorkspace, inspect_form_fields


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


def _add_widget(state, page: int, name: str, value, *, required: bool = False,
                label: str = "") -> None:
    widget = fitz.Widget()
    widget.field_name = name
    widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    widget.field_value = value
    widget.field_label = label or None
    widget.field_flags = fitz.PDF_FIELD_IS_REQUIRED if required else 0
    widget.rect = fitz.Rect(72, 100 + page * 40, 260, 124 + page * 40)
    state.doc[page].add_widget(widget)


def test_inspect_form_fields_exposes_required_hints_and_properties(make_state):
    state = make_state(("First", "Second"))
    _add_widget(state, 0, "Applicant", "Ada", required=True, label="Applicant name")
    _add_widget(state, 1, "Department", "Finance")

    fields = inspect_form_fields(state)

    assert [(field.page, field.field_type, field.name, field.value, field.required)
            for field in fields] == [
        (0, "Text", "Applicant", "Ada", True),
        (1, "Text", "Department", "Finance", False),
    ]
    assert fields[0].required_hint == "Required"
    assert fields[0].properties() == {
        "Name": "Applicant",
        "Type": "Text",
        "Page": "1",
        "Value": "Ada",
        "Required": "Required",
        "Read-only": "No",
        "Label": "Applicant name",
        "Options": "—",
        "Bounds": "72.0, 100.0 — 188.0 × 24.0 pt",
    }
    state.close()
    assert inspect_form_fields(state) == []


def test_forms_workspace_emits_navigation_and_edit_intents(qt_app, make_state):
    state = make_state(("First", "Second"))
    _add_widget(state, 0, "First", "Ada")
    _add_widget(state, 1, "Second", "BMO", required=True)
    workspace = FormsWorkspace(state)

    selected = []
    navigations = []
    alignments = []
    duplicates = []
    templates = []
    selections = []
    workspace.selection_changed.connect(selections.append)
    workspace.field_selected.connect(selected.append)
    workspace.navigate_requested.connect(lambda page, rect: navigations.append((page, rect)))
    workspace.alignment_requested.connect(
        lambda operation, fields: alignments.append((operation, fields)))
    workspace.duplicate_requested.connect(duplicates.append)
    workspace.template_requested.connect(templates.append)

    first, second = workspace.field_records()
    assert workspace.select_field(first.field_id)
    assert selections[-1] == [first]
    assert selected[-1] == first
    assert workspace.properties_panel.properties()["Name"] == "First"
    assert workspace.activate_current()
    assert navigations[-1] == (0, first.rect)

    assert workspace.select_fields([first.field_id, second.field_id])
    assert selections[-1] == [first, second]
    assert workspace.request_alignment("left")
    assert alignments[-1] == ("left", [first, second])
    assert workspace.request_duplicate()
    assert duplicates[-1] == [first, second]
    workspace.request_template()
    assert templates[-1] == [first, second]


def test_forms_workspace_refreshes_attached_document_and_filters(qt_app, make_state):
    state = make_state()
    workspace = FormsWorkspace(state)
    assert workspace.model.rowCount() == 0
    assert not workspace.request_duplicate()
    assert not workspace.request_alignment("center")

    _add_widget(state, 0, "Invoice Number", "INV-42", required=True)
    state.mark_modified()
    qt_app.processEvents()
    assert workspace.model.rowCount() == 1

    workspace.search.setText("required")
    assert workspace.proxy.rowCount() == 1
    workspace.search.setText("does-not-exist")
    assert workspace.proxy.rowCount() == 0
    assert workspace.select_field(workspace.field_records()[0].field_id) is False
