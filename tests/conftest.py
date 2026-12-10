"""Shared fixtures: in-memory PDFs and ready-made DocumentStates.

The tools/security modules are pure PyMuPDF logic on top of DocumentState
(QObject signals work without a QApplication), so everything here runs
headlessly.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import fitz
import pytest

from app.state.document_state import DocumentState

DEFAULT_TEXTS = ("Alpha bravo charlie", "Second page text", "Third page here")


def build_pdf(texts=DEFAULT_TEXTS, size=(612, 792)) -> fitz.Document:
    doc = fitz.open()
    for text in texts:
        page = doc.new_page(width=size[0], height=size[1])
        page.insert_text((72, 100), text, fontsize=12)
    return doc


@pytest.fixture
def make_pdf(tmp_path):
    """Write a small PDF to disk; returns its path."""
    def _make(texts=DEFAULT_TEXTS, name="doc.pdf"):
        doc = build_pdf(texts)
        target = tmp_path / name
        doc.save(str(target))
        doc.close()
        return target
    return _make


@pytest.fixture
def make_state(make_pdf):
    """A DocumentState opened on a freshly written PDF."""
    states: list[DocumentState] = []

    def _make(texts=DEFAULT_TEXTS, name="doc.pdf"):
        state = DocumentState()
        state.open_path(make_pdf(texts, name))
        states.append(state)
        return state

    yield _make
    for state in states:
        state.close()


@pytest.fixture(scope="session", autouse=True)
def qt_application_lifetime():
    """Keep Qt alive across test modules, as it is during a real app session."""
    import os
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PyQt6.QtWidgets import QApplication
    application = QApplication.instance() or QApplication([])
    yield application
    application.processEvents()

def _let_pending_reload_checks_run(application, timeout: float = 2.0) -> None:
    """Settle delayed file-change notifications before test window teardown."""
    import time
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline and any(
            getattr(widget, "_reload_pending", None)
            for widget in application.topLevelWidgets()):
        application.processEvents()
        time.sleep(0.02)


@pytest.fixture(autouse=True)
def clean_up_test_widgets(qt_application_lifetime):
    """Release synthetic windows before another test applies a global theme."""
    from PyQt6.QtCore import QCoreApplication, QEvent
    from PyQt6.QtWidgets import QMessageBox
    yield
    original = QMessageBox.question
    QMessageBox.question = lambda *args, **kwargs: QMessageBox.StandardButton.Discard
    try:
        _let_pending_reload_checks_run(qt_application_lifetime)
        for widget in qt_application_lifetime.topLevelWidgets():
            widget.close()
            widget.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qt_application_lifetime.processEvents()
    finally:
        QMessageBox.question = original
