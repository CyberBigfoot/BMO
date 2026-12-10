"""Keep BMO running when a command fails unexpectedly.

With the default ``sys.excepthook`` in place, PyQt6 aborts the whole process
when an exception escapes a slot or a virtual override. One unguarded handler
(a locked target in Save snapshot, a corrupt picture in Insert image) closed
every open document at once. :func:`install` replaces the hook: the traceback
is appended to a local log, a recovery checkpoint is attempted and the user
sees a non-blocking message. Nothing is sent anywhere.
"""
from __future__ import annotations

import sys
import threading
import time
import traceback
from pathlib import Path
from typing import Callable

from PyQt6.QtCore import QObject, Qt, pyqtSignal

LOG_NAME = "crash.log"
_MAX_LOG_BYTES = 1_000_000


class _Reporter(QObject):
    """Lives on the GUI thread; failures from worker threads queue to it."""

    failed = pyqtSignal(str)


_reporter: _Reporter | None = None
_checkpoint: Callable[[], None] | None = None
_parent: Callable[[], object] | None = None
_dialog = None
_handling = threading.local()


def log_path() -> Path:
    from app.utils.paths import logs_dir
    return logs_dir() / LOG_NAME


def install(*, checkpoint: Callable[[], None] | None = None,
            parent: Callable[[], object] | None = None) -> None:
    """Route unhandled exceptions here. Call on the GUI thread after the
    QApplication exists; call again to attach the main window's hooks."""
    global _reporter, _checkpoint, _parent
    if _reporter is None:
        _reporter = _Reporter()
        _reporter.failed.connect(_report_on_gui_thread,
                                 Qt.ConnectionType.QueuedConnection)
    if checkpoint is not None:
        _checkpoint = checkpoint
    if parent is not None:
        _parent = parent
    sys.excepthook = handle
    threading.excepthook = lambda args: handle(args.exc_type, args.exc_value,
                                               args.exc_traceback)


def handle(exc_type, exc, tb) -> None:
    if issubclass(exc_type, (KeyboardInterrupt, SystemExit)):
        sys.__excepthook__(exc_type, exc, tb)
        return
    if getattr(_handling, "active", False):
        # A failure while reporting a failure: never recurse.
        sys.__excepthook__(exc_type, exc, tb)
        return
    _handling.active = True
    try:
        _write_log(exc_type, exc, tb)
        summary = f"{exc_type.__name__}: {exc}"
        if len(summary) > 300:
            summary = summary[:297] + "…"
        if _reporter is not None:
            _reporter.failed.emit(summary)
    except Exception:
        sys.__excepthook__(exc_type, exc, tb)
    finally:
        _handling.active = False


def _write_log(exc_type, exc, tb) -> None:
    try:
        path = log_path()
        if path.exists() and path.stat().st_size > _MAX_LOG_BYTES:
            path.replace(path.with_name(LOG_NAME + ".1"))
        with path.open("a", encoding="utf-8") as stream:
            stream.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} "
                         f"({threading.current_thread().name})\n")
            stream.write("".join(traceback.format_exception(exc_type, exc, tb)))
    except OSError:
        traceback.print_exception(exc_type, exc, tb)


def _report_on_gui_thread(summary: str) -> None:
    # This is a slot too: if reporting itself failed, the hook would queue
    # another report forever. Fall back to stderr instead.
    try:
        _show_report(summary)
    except Exception:
        traceback.print_exc()


def _dialog_visible() -> bool:
    try:
        return _dialog is not None and _dialog.isVisible()
    except RuntimeError:   # closed and deleted (WA_DeleteOnClose)
        return False


def _show_report(summary: str) -> None:
    global _dialog
    if _checkpoint is not None:
        try:
            _checkpoint()
        except Exception:
            pass
    if _dialog_visible():
        return   # One message at a time; repeated failures are only logged.
    from PyQt6.QtWidgets import QMessageBox
    parent = None
    if _parent is not None:
        try:
            parent = _parent()
        except Exception:
            parent = None
    box = QMessageBox(QMessageBox.Icon.Warning, "BMO",
                      "BMO hit an unexpected problem and stopped that action.\n\n"
                      f"{summary}\n\n"
                      "Your documents are still open. Save your work to be safe. "
                      f"Details were written to:\n{log_path()}",
                      QMessageBox.StandardButton.Ok, parent)
    box.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    box.setModal(False)
    box.show()
    _dialog = box
