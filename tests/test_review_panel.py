"""Local review-list model, filtering, and host signals."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtWidgets import QApplication

from app.ui.review_panel import ReviewPanel


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


def test_review_panel_uses_host_metadata_and_emits_local_events(qt_app):
    panel = ReviewPanel()
    events = []
    panel.status_changed.connect(lambda annotation_id, status: events.append((annotation_id, status)))
    panel.navigate_requested.connect(lambda page, rect: events.append((page, rect)))
    panel.set_annotations(
        [
            {"page": 5, "type": "Note", "author": "Ada", "content": "Late", "xref": 101,
             "rect": "first"},
            {"page": 1, "type": "Highlight", "author": "Ben", "content": "Early", "xref": 102,
             "rect": "second"},
        ],
        {"101": {"status": "in progress", "subject": "Legal"}},
    )

    assert panel.model.item_by_id("101").status == "In Progress"
    assert panel.model.item_by_id("101").subject == "Legal"

    panel.search.setText("early")
    assert panel.filtered_records() == [
        {
            "annotation_id": "102", "page": 1, "type": "Highlight",
            "annotation_type": "Highlight", "author": "Ben", "date": "",
            "status": "Open", "subject": "", "note": "Early", "rect": "second",
        }
    ]

    panel.set_status("101", "Resolved", notify=True)
    assert events[-1] == ("101", "Resolved")

    panel._navigate_index(panel.proxy.index(0, 0))
    assert events[-1] == (1, "second")
