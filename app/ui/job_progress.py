"""Progress UI for background document jobs.

Replaces the ``QProgressDialog`` + ``QApplication.processEvents()`` idiom, which
only repainted between pages and left the window dead in between. The job runs
on its own thread (:mod:`app.state.document_job`), so this dialog just listens:
Cancel requests interruption and returns immediately instead of blocking.

Modal to the window rather than application-modal, and only shown after a short
delay, so operations that turn out to be quick never flash a dialog.
"""
from __future__ import annotations

import time

from app.ui.dialogs.responsive import fit_dialog
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QProgressBar,
    QVBoxLayout,
)

SHOW_DELAY_MS = 300


class JobProgressDialog(QDialog):
    """Shows a running :class:`~app.state.document_job.DocumentJob`."""

    def __init__(self, title: str, job, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(360)
        # No close button: cancelling must go through the job so the thread is
        # interrupted rather than orphaned behind a dismissed dialog.
        self.setWindowFlag(Qt.WindowType.WindowCloseButtonHint, False)

        self._job = job
        self._started = time.monotonic()

        lay = QVBoxLayout(self)
        self.label = QLabel(job.label or "Working…")
        self.label.setWordWrap(True)
        lay.addWidget(self.label)

        self.bar = QProgressBar()
        self.bar.setRange(0, 0)          # indeterminate until told otherwise
        lay.addWidget(self.bar)

        self.elapsed = QLabel("")
        self.elapsed.setObjectName("Muted")
        lay.addWidget(self.elapsed)

        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.buttons.rejected.connect(self._cancel)
        lay.addWidget(self.buttons)

        job.progressed.connect(self._on_progress)
        job.completed.connect(self._on_completed)

        self._tick = QTimer(self)
        self._tick.timeout.connect(self._update_elapsed)
        self._tick.start(500)

        # Don't flash for work that finishes almost immediately.
        QTimer.singleShot(SHOW_DELAY_MS, self._show_if_running)

    # ------------------------------------------------------------------ slots
    def _show_if_running(self) -> None:
        if self._job is not None and self._job.isRunning() and not self.isVisible():
            fit_dialog(self)
            self.show()

    def _on_progress(self, done: int, total: int, label: str) -> None:
        if total > 0:
            self.bar.setRange(0, total)
            self.bar.setValue(done)
        else:
            self.bar.setRange(0, 0)
        if label:
            self.label.setText(label)

    def _on_completed(self, _revision: int, _result) -> None:
        self._tick.stop()
        self._job = None
        self.accept()

    def _cancel(self) -> None:
        self.label.setText("Cancelling…")
        self.buttons.setEnabled(False)
        if self._job is not None:
            self._job.cancel()

    def _update_elapsed(self) -> None:
        seconds = int(time.monotonic() - self._started)
        if seconds >= 2:
            mins, secs = divmod(seconds, 60)
            self.elapsed.setText(f"{mins}:{secs:02d} elapsed" if mins else f"{secs}s elapsed")

    def reject(self) -> None:  # Esc must cancel the job, not just close the dialog
        self._cancel()
