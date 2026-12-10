"""DocumentState: undo/redo history, dirty flag, atomic save, tamper check."""
from __future__ import annotations

import fitz
import pytest

from app.state.document_state import DocumentState, PasswordRequired


def test_open_and_flags(make_state):
    state = make_state()
    assert state.is_open and state.page_count == 3
    assert not state.is_modified
    assert state.opened_sha256


def test_password_required(make_state, tmp_path):
    doc = fitz.open()
    doc.new_page()
    locked = tmp_path / "locked.pdf"
    doc.save(str(locked), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="pw")
    doc.close()
    state = DocumentState()
    with pytest.raises(PasswordRequired):
        state.open_path(locked)
    state.open_path(locked, password="pw")
    assert state.is_open and state.was_encrypted
    state.close()


def test_undo_redo_cycle(make_state):
    state = make_state()
    state.begin_edit()
    state.doc.delete_page(0)
    state.mark_modified()
    assert state.page_count == 2 and state.can_undo

    assert state.undo()
    assert state.page_count == 3 and state.can_redo
    assert state.redo()
    assert state.page_count == 2


def test_save_clears_dirty_and_rehashes(make_state, tmp_path):
    state = make_state()
    before = state.opened_sha256
    state.begin_edit()
    state.doc.new_page()
    state.mark_modified()
    target = tmp_path / "out.pdf"
    state.save(target)
    assert not state.is_modified
    assert state.path == target
    assert state.opened_sha256 and state.opened_sha256 != before
    check = fitz.open(str(target))
    assert check.page_count == 4
    check.close()


def test_external_modification_detected(make_state):
    state = make_state()
    assert not state.is_externally_modified()
    state.path.write_bytes(state.path.read_bytes() + b"x")
    assert state.is_externally_modified()
