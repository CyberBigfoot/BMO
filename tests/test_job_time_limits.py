"""Long jobs that keep reporting progress must not be killed by a clock.

Every DocumentJob used to run under a fixed 15-minute ceiling, so OCR of a
long scan or a batch over a large folder failed with "PDF operation exceeded
its time limit" however healthy it was.
"""
from __future__ import annotations

import time

import pytest

from app.state import document_job, process_worker
from app.state.process_worker import isolated_document


def steady_work(doc, report, cancelled):
    for step in range(12):           # ~2.4 s, never silent for more than 0.2 s
        time.sleep(0.2)
        report(step + 1, 12, "working")
    return "finished"


def silent_work(doc, report, cancelled):
    time.sleep(4)
    return "too late"


def test_progressing_job_outlives_its_idle_window():
    assert isolated_document(steady_work, idle_timeout=1.5) == "finished"


def test_silent_job_is_stopped_by_the_idle_watchdog():
    with pytest.raises(TimeoutError, match="stopped responding"):
        isolated_document(silent_work, idle_timeout=1.5)


def test_document_jobs_have_no_wall_clock_ceiling(monkeypatch):
    calls = []

    def capture(work, source=None, password=None, **kwargs):
        calls.append(kwargs)
        return "ok"

    monkeypatch.setattr(process_worker, "isolated_document", capture)
    job = document_job.DocumentJob(0, None, None, steady_work)
    job.run()                         # synchronous: the QThread body only
    assert calls and calls[0].get("timeout") is None
    import inspect
    assert inspect.signature(isolated_document).parameters["timeout"].default is None
