"""Recovery through the editing window, including delayed and failed writes."""
from threading import Event, get_ident
from time import monotonic

import fitz
import pytest
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QMessageBox

from app.security import encryption
from app.state import crash_recovery
from app.state.recovery_writer import RecoveryWriter
from app.tools import page_manager
from test_window_layout_state import qt_app, window


def test_checkpoint_returns_while_writer_is_busy_and_keeps_latest_edit(window, make_pdf, monkeypatch):
    win, _ = window()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Discard)
    win.open_path(make_pdf())
    state = win.current_state()
    original_store = crash_recovery.store
    entered, release, newest = Event(), Event(), Event()
    rotations = []
    gui = get_ident()

    def slow_store(entry, data, *args, **kwargs):
        assert get_ident() != gui
        entered.set()
        assert release.wait(10)
        with fitz.open(stream=data, filetype="pdf") as doc:
            rotations.append(doc[0].rotation)
        result = original_store(entry, data, *args, **kwargs)
        if len(rotations) == 2:
            newest.set()
        return result

    monkeypatch.setattr(crash_recovery, "store", slow_store)
    try:
        page_manager.rotate(state, [0], 90)
        # Rendering has already cached this revision. The timer must perform
        # neither a live serialisation nor an export on the GUI thread.
        with monkeypatch.context() as guard:
            guard.setattr(state, "snapshot", lambda: pytest.fail("timer serialized the document"))
            guard.setattr(state, "export_bytes", lambda: pytest.fail("timer exported the document"))
            win._checkpoint_recovery()
        assert entered.wait(3)
        for _ in range(2):
            page_manager.rotate(state, [0], 90)
            win._checkpoint_recovery()
        win._checkpoint_recovery()
    finally:
        release.set()
    assert newest.wait(5)
    assert rotations == [90, 270]
    entry, = crash_recovery.pending()
    with fitz.open(stream=entry.read_bytes(), filetype="pdf") as doc:
        assert doc[0].rotation == 270
    assert not entry.document.read_bytes().startswith(b"%PDF")
    assert win.save()
    win.close()
    assert not crash_recovery.pending()


def test_closing_tab_discards_inflight_recovery(window, make_pdf, monkeypatch):
    win, _ = window()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Discard)
    win.open_path(make_pdf())
    original_store = crash_recovery.store
    entered, release = Event(), Event()

    def slow_store(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return original_store(*args, **kwargs)

    monkeypatch.setattr(crash_recovery, "store", slow_store)
    page_manager.rotate(win.current_state(), [0], 90)
    win._checkpoint_recovery()
    try:
        assert entered.wait(3)
        win.close_current_tab()
        assert win.tabs.count() == 0
    finally:
        release.set()
    win.close()  # Waits for the ordered discard before the application exits.
    assert not crash_recovery.pending()


def test_failed_checkpoint_can_retry_same_revision(window, make_pdf, monkeypatch):
    win, _ = window()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Discard)
    win.open_path(make_pdf())
    original_store = crash_recovery.store
    page_manager.rotate(win.current_state(), [0], 90)
    monkeypatch.setattr(crash_recovery, "store", lambda *args, **kwargs: None)
    win._checkpoint_recovery()
    deadline = monotonic() + 3
    while win.current_tab().recovery_revision != -1 and monotonic() < deadline:
        QTest.qWait(10)
    assert "Recovery failed" in win.status.currentMessage()
    monkeypatch.setattr(crash_recovery, "store", original_store)
    win._checkpoint_recovery()
    deadline = monotonic() + 3
    while not crash_recovery.pending() and monotonic() < deadline:
        QTest.qWait(10)
    assert len(crash_recovery.pending()) == 1


@pytest.mark.parametrize("previously_saved", [False, True])
def test_worker_preserves_pdf_passwords_and_permissions(make_state, tmp_path, monkeypatch,
                                                       previously_saved):
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    state = make_state()
    encryption.encrypt(state, user_pw="reader", owner_pw="owner",
                       permissions={"print": True, "annotate": True})
    if previously_saved:
        path = state.save(tmp_path / "protected.pdf")
        state.open_path(path, "reader")
    page_manager.rotate(state, [0], 90)
    state.snapshot()
    writer = RecoveryWriter()
    writer.submit("0" * 32, state.recovery_snapshot())
    writer.shutdown()
    entry, = crash_recovery.pending()
    protected = entry.read_bytes()
    with fitz.open(stream=protected, filetype="pdf") as doc:
        assert doc.needs_pass and not doc.authenticate("wrong")
        assert doc.authenticate("reader") == 2
        assert not doc.permissions & fitz.PDF_PERM_COPY
        assert doc[0].rotation == 90
        assert doc.authenticate("owner") & 4
