"""Cancellable background document operations.

Long document work (OCR, compression, exports, batch runs) used to execute on
the GUI thread behind a ``QProgressDialog`` pumped with ``processEvents()``,
which leaves the window unresponsive and cancels only between pages. This is
the same shape as :class:`app.viewer.search_panel._SearchWorker`, the pattern
already proven in BMO: subclass ``QThread``, hand the worker *bytes or a path*
rather than a live document, and report through signals.

**PyMuPDF is not thread-safe.** A job therefore opens its document in a
separate process; this QThread only bridges progress and result messages. The GUI thread stays the only
owner of the real document, and the job's result is applied there.

Because a job can outlive the edits it started from, every result carries the
document *revision* it was computed against. Callers that replace document
content must compare it against :attr:`DocumentState.revision` and refuse a
stale result — silently swapping in an OCR pass computed before the user's last
twenty annotations would destroy work that undo cannot recover, since the undo
snapshot itself predates the job.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

import fitz
from PyQt6.QtCore import QThread, pyqtSignal

# work(doc, report, cancelled) -> JobResult | Any
#   report(done, total, label="") -> bool   True means "the user cancelled"
#   cancelled() -> bool
WorkFn = Callable[..., Any]


@dataclass
class JobResult:
    """Outcome of one background operation."""

    ok: bool = True
    payload: Any = None
    message: str = ""
    cancelled: bool = False


def apply_document_bytes(state, revision: int, data: bytes) -> bool:
    """Swap job-produced content into *state*, refusing a stale result.

    Every job that *replaces* the document must go through here rather than
    calling ``swap_doc_bytes`` itself, so the staleness check can't be
    forgotten at one call site. Returns ``False`` when the document moved on
    while the job was running; the caller should offer to re-run rather than
    discard the user's edits.

    Jobs that only *write files* (image export, batch, split) need no guard —
    they don't touch the open document at all.
    """
    if state is None or not state.is_open:
        return False
    if revision != state.revision:
        return False
    state.begin_edit()
    state.swap_doc_bytes(data)
    state.mark_modified()
    return True


class DocumentJob(QThread):
    """Runs *work* against a private copy of a document, off the GUI thread."""

    # done, total, label — total <= 0 means "indeterminate".
    progressed = pyqtSignal(int, int, str)
    # revision the work was computed against, JobResult
    completed = pyqtSignal(int, object)

    def __init__(
        self,
        revision: int,
        source: bytes | str | None,
        password: str | None,
        work: WorkFn,
        label: str = "",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._revision = revision
        self._source = source
        self._password = password
        self._work = work
        self.label = label

    @property
    def revision(self) -> int:
        return self._revision

    # ------------------------------------------------------------------ api
    def cancel(self) -> None:
        self.requestInterruption()

    def _report(self, done: int, total: int = 0, label: str = "") -> bool:
        """Progress callback handed to the work function.

        Returns ``True`` when the user has asked to cancel, which matches the
        ``progress(...) -> bool`` contract the existing tools already use (see
        ``app/tools/batch.py`` and ``app/tools/ocr.py``), so they need no change.
        """
        self.progressed.emit(int(done), int(total), label)
        return self.isInterruptionRequested()

    # --------------------------------------------------------------- thread
    def run(self) -> None:  # noqa: D401 - QThread entry point
        try:
            from app.state.process_worker import isolated_document
            result = isolated_document(
                self._work, self._source, self._password,
                report=self._report, cancelled=self.isInterruptionRequested)
            if not isinstance(result, JobResult):
                result = JobResult(ok=True, payload=result)
            if self.isInterruptionRequested():
                result.cancelled = True
                result.ok = False
        except Exception as exc:
            result = JobResult(ok=False, message=str(exc),
                               cancelled=self.isInterruptionRequested())
        self.completed.emit(self._revision, result)
