"""Security-critical behavior: redaction actually removes text, encryption
round-trips, integrity lock/verify detects tampering."""
from __future__ import annotations

import fitz
import pytest

from app.security import encryption, integrity, redaction
from app.state.document_state import DocumentState
from app.utils import sidecar


# ------------------------------------------------------------------ redaction
def test_redaction_removes_text_permanently(make_state):
    state = make_state(texts=("Public intro SECRET-123 public outro",))
    marked = redaction.mark_text(state, "SECRET-123")
    assert marked == 1
    assert redaction.count_pending(state) == 1

    applied = redaction.apply_redactions(state)
    assert applied == 1
    text = state.doc[0].get_text("text")
    assert "SECRET-123" not in text
    assert "Public intro" in text            # surrounding text survives
    # And it stays gone after a save/reopen cycle.
    data = state.export_bytes()
    reopened = fitz.open(stream=data, filetype="pdf")
    assert "SECRET" not in reopened[0].get_text("text")
    reopened.close()


def test_redaction_regex_mode(make_state):
    state = make_state(texts=("Call 555-1234 or 555-9876 today",))
    marked = redaction.mark_text(state, r"555-\d{4}", regex=True)
    assert marked == 2
    redaction.apply_redactions(state)
    text = state.doc[0].get_text("text")
    assert "555-1234" not in text and "555-9876" not in text


def test_redaction_no_matches_is_noop(make_state):
    state = make_state()
    assert redaction.mark_text(state, "not-in-document") == 0
    assert redaction.count_pending(state) == 0
    assert redaction.apply_redactions(state) == 0
    assert not state.is_modified


# ----------------------------------------------------------------- encryption
def test_encrypt_round_trip(make_state, tmp_path):
    state = make_state()
    # Distinct owner password: authenticating with the *user* password must
    # then enforce the restricted permission set (owner auth grants all).
    encryption.encrypt(state, user_pw="hunter2", owner_pw="admin42",
                       permissions={"print": True, "copy": False})
    target = tmp_path / "locked.pdf"
    state.save(target)

    plain = fitz.open(str(target))
    assert plain.needs_pass
    assert not plain.authenticate("wrong")
    assert plain.authenticate("hunter2")
    perms = encryption.permissions_summary(plain)
    assert perms["print"] is True
    assert perms["copy"] is False
    plain.close()


def test_encrypt_requires_a_password(make_state):
    state = make_state()
    try:
        encryption.encrypt(state)
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError for empty passwords")


def test_remove_encryption(make_state, tmp_path):
    state = make_state()
    encryption.encrypt(state, user_pw="pw")
    locked = tmp_path / "locked.pdf"
    state.save(locked)
    state.close()

    reopened = DocumentState()
    reopened.open_path(locked, password="pw")
    encryption.remove_encryption(reopened)
    unlocked = tmp_path / "unlocked.pdf"
    reopened.save(unlocked)
    reopened.close()

    check = fitz.open(str(unlocked))
    assert not check.needs_pass
    check.close()


def test_restrictions_need_a_distinct_permissions_password(make_state):
    """Owner auth grants everything, so restrictions without a separate
    permissions password would silently do nothing."""
    state = make_state()
    with pytest.raises(ValueError, match="permissions password"):
        encryption.encrypt(state, user_pw="pw", permissions={"print": False})
    with pytest.raises(ValueError, match="permissions password"):
        encryption.encrypt(state, user_pw="pw", owner_pw="pw",
                           permissions={**encryption.DEFAULT_PERMISSIONS, "copy": False})
    assert state.enc is None and not state.is_modified

    # Still allowed: an open password with nothing restricted, and
    # restrictions guarded by an owner password alone.
    assert encryption.password_problem("pw", "", None) is None
    assert encryption.password_problem("", "owner", {"print": False}) is None


# ------------------------------------------------------------------ integrity
@pytest.fixture
def isolated_appdata(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))


def test_integrity_lock_and_verify(make_pdf, isolated_appdata):
    pdf = make_pdf()
    digest = integrity.lock_hash(pdf)
    assert digest and integrity.locked_hash(pdf) == digest

    ok, current, locked = integrity.verify(pdf)
    assert ok and current == locked

    pdf.write_bytes(pdf.read_bytes() + b"tampered")
    ok, current, locked = integrity.verify(pdf)
    assert not ok
    assert current != locked


def test_verify_without_baseline(make_pdf, isolated_appdata):
    pdf = make_pdf()
    ok, current, locked = integrity.verify(pdf)
    assert ok and locked is None and current


def test_rewriting_the_sidecar_cannot_forge_a_match(make_pdf, isolated_appdata):
    """Someone who can edit the PDF's folder can't make a tampered file match."""
    pdf = make_pdf()
    integrity.lock_hash(pdf)
    pdf.write_bytes(pdf.read_bytes() + b"tampered")
    sidecar.save_sidecar(pdf, {"locked_sha256": integrity.sha256_file(pdf)})

    ok, current, locked = integrity.verify(pdf)
    assert not ok and current != locked


def test_legacy_sidecar_baseline_is_reported_but_not_trusted(make_pdf, isolated_appdata):
    pdf = make_pdf()
    sidecar.save_sidecar(pdf, {"locked_sha256": "0" * 64, "bookmarks": [{"page": 1}]})

    ok, _current, locked = integrity.verify(pdf)
    assert ok and locked is None
    assert integrity.legacy_sidecar_hash(pdf) == "0" * 64

    integrity.lock_hash(pdf)
    assert integrity.legacy_sidecar_hash(pdf) is None
    assert sidecar.get_bookmarks(pdf) == [{"page": 1}]      # other sidecar data kept
