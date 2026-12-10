"""Background document jobs: isolation, cancellation, and the staleness guard."""
from __future__ import annotations

import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from PyQt6.QtCore import QEventLoop, QTimer
from PyQt6.QtWidgets import QApplication

from app.state.document_job import DocumentJob, JobResult, apply_document_bytes


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


def _run(job: DocumentJob, timeout_ms: int = 15000):
    """Run *job* to completion, pumping the event loop like the real app does."""
    received: list[tuple[int, JobResult]] = []
    loop = QEventLoop()
    job.completed.connect(lambda rev, res: (received.append((rev, res)), loop.quit()))
    guard = QTimer()
    guard.setSingleShot(True)
    guard.timeout.connect(loop.quit)
    guard.start(timeout_ms)
    job.start()
    loop.exec()
    job.wait(5000)
    assert received, "job never reported completion"
    return received[0]


def test_job_returns_a_payload_from_its_own_document(qt_app, make_state):
    state = make_state()

    job = DocumentJob(state.revision, state.snapshot(), None,
                      lambda doc, report, cancelled: doc.page_count)
    revision, result = _run(job)

    assert result.ok and result.payload == state.page_count
    assert revision == state.revision


def test_job_never_touches_the_live_document(qt_app, make_state):
    """The worker must operate on a private copy, not state.doc."""
    state = make_state()
    parent_pid = os.getpid()

    def work(doc, report, cancelled):
        assert os.getpid() != parent_pid
        doc.delete_page(0)          # destructive, on the worker's own copy
        return doc.page_count

    before = state.page_count
    _run(DocumentJob(state.revision, state.snapshot(), None, work))

    assert state.page_count == before, "the open document must be untouched"


def test_job_reports_failure_instead_of_raising(qt_app, make_state):
    state = make_state()

    def work(doc, report, cancelled):
        raise RuntimeError("engine exploded")

    _, result = _run(DocumentJob(state.revision, state.snapshot(), None, work))

    assert not result.ok
    assert "engine exploded" in result.message


def test_job_cancellation_is_observed_by_the_worker(qt_app, make_state):
    state = make_state()

    # Paced so the cancel reliably lands mid-run, but bounded so a broken
    # cancellation path fails the test instead of hanging it.
    def work(doc, report, cancelled):
        for i in range(2000):
            if report(i, 2000, "working"):
                return JobResult(ok=False, cancelled=True, payload=i)
            time.sleep(0.002)
        return JobResult(ok=True, payload=-1)

    job = DocumentJob(state.revision, state.snapshot(), None, work)
    QTimer.singleShot(50, job.cancel)
    _, result = _run(job)

    assert result.cancelled
    assert result.payload != -1, "the worker should have stopped early"


def test_stale_result_is_refused_rather_than_applied(make_state):
    """The guard that protects edits made while a job was running."""
    state = make_state()
    captured = state.revision

    # A slow job produced this while the user carried on annotating.
    produced = state.snapshot()

    state.begin_edit()
    state.doc[0].add_highlight_annot(fitz.Rect(72, 90, 200, 110))
    state.mark_modified()
    assert state.revision != captured

    assert apply_document_bytes(state, captured, produced) is False
    assert state.doc[0].annots() is not None
    assert len(list(state.doc[0].annots())) == 1, "the user's edit must survive"


def test_fresh_result_is_applied_and_is_undoable(make_state):
    state = make_state()
    source = fitz.open(stream=state.snapshot(), filetype="pdf")
    source.delete_page(0)
    produced = source.tobytes()
    source.close()

    before = state.page_count
    assert apply_document_bytes(state, state.revision, produced) is True
    assert state.page_count == before - 1

    assert state.undo()
    assert state.page_count == before
