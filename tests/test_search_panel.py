"""Search panel debounce, result snippets, and canvas compatibility."""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

from app.viewer.search_panel import SearchPanel


class _Canvas:
    def __init__(self) -> None:
        self.hits = []
        self.active = -1
        self.centered = None
        self.clear_count = 0

    def clear_search_hits(self) -> None:
        self.hits = []
        self.active = -1
        self.clear_count += 1

    def set_search_hits(self, hits, active) -> None:
        self.hits = list(hits)
        self.active = active

    def center_on_hit(self, page, rect) -> None:
        self.centered = (page, rect)


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def _wait_for(predicate, timeout_ms: int = 15000) -> bool:
    deadline = time.monotonic() + timeout_ms / 1000
    while time.monotonic() < deadline:
        if predicate():
            return True
        QTest.qWait(20)
    return predicate()


def _finish(panel: SearchPanel) -> None:
    panel._close()
    _wait_for(lambda: not panel._workers)
    panel.close()


def test_search_debounces_and_populates_page_snippets(qapp, make_state):
    state = make_state(("Alpha on the first page", "A second Alpha result"))
    canvas = _Canvas()
    panel = SearchPanel()
    panel.attach(canvas, state)
    panel.show()

    panel.input.setText("Alpha")
    QTest.qWait(100)
    assert panel.count.text() == "Waiting…"
    assert not panel._workers

    assert _wait_for(lambda: len(panel._hits) == 2)
    assert panel.results_list.count() == 2
    assert "Page 1" in panel.results_list.item(0).text()
    assert "Alpha" in panel.results_list.item(0).text()
    assert canvas.hits == panel._hits
    assert canvas.centered is not None

    panel.find_next()
    assert panel._active == 1
    assert panel.results_list.currentRow() == 1
    _finish(panel)


def test_search_scope_and_case_sensitive_compatibility(qapp, make_state):
    state = make_state(("alpha only", "Alpha only"))
    canvas = _Canvas()
    panel = SearchPanel()
    panel.attach(canvas, state)
    panel.show()

    panel.case_cb.setChecked(True)
    assert len(panel._plain_search("Alpha")) == 1
    state.set_current_page(1)
    panel.scope.setCurrentIndex(1)
    panel.input.setText("Alpha")

    assert _wait_for(lambda: len(panel._hits) == 1)
    assert panel._hits[0][0] == 1
    assert "Page 2" in panel.results_list.item(0).text()
    _finish(panel)
