"""Owner-password restrictions must be honored and must not be strippable.

A PDF with only an owner password opens without a prompt, but its security
settings can forbid printing, copying and changes. BMO used to open such files
fully editable and saved an unrestricted copy through *Remove password
protection* without ever asking for the owner password.
"""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest

from app.security import encryption, permissions
from app.state.document_state import DocumentState

OWNER = "owner-secret"


def _restricted(tmp_path, perms=fitz.PDF_PERM_ACCESSIBILITY, user_pw="", name="restricted.pdf"):
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), "Restricted content", fontsize=12)
    path = tmp_path / name
    doc.save(path, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw=OWNER, user_pw=user_pw,
             permissions=perms)
    doc.close()
    return path


def test_restricted_document_cannot_be_changed_or_unprotected(tmp_path):
    state = DocumentState()
    state.open_path(_restricted(tmp_path))          # no password prompt needed
    assert not state.owner_access
    assert not state.allows(permissions.PRINT | permissions.COPY | permissions.ANY_EDIT)
    with pytest.raises(PermissionError):
        state.begin_edit()
    with pytest.raises(PermissionError):
        encryption.remove_encryption(state)
    with pytest.raises(PermissionError):
        encryption.encrypt(state, user_pw="new")
    assert state.is_encrypted and not state.remove_encryption


def test_owner_password_unlocks_and_can_remove_protection(tmp_path):
    state = DocumentState()
    state.open_path(_restricted(tmp_path))
    assert not state.unlock_owner("wrong")
    assert not state.owner_access
    assert state.unlock_owner(OWNER)
    assert state.allows(permissions.PRINT | permissions.MODIFY)
    encryption.remove_encryption(state)
    out = tmp_path / "unlocked.pdf"
    state.save(out)
    saved = fitz.open(out)
    assert not saved.metadata.get("encryption")


def test_password_kind_decides_access(tmp_path):
    path = _restricted(tmp_path, perms=fitz.PDF_PERM_PRINT, user_pw="user-pw", name="both.pdf")
    as_user = DocumentState()
    as_user.open_path(path, "user-pw")
    assert not as_user.owner_access
    assert as_user.allows(permissions.PRINT) and not as_user.allows(permissions.COPY)
    as_owner = DocumentState()
    as_owner.open_path(path, OWNER)
    assert as_owner.owner_access and as_owner.allows(permissions.COPY)


def test_permitted_annotations_work_and_restrictions_survive_undo(tmp_path):
    state = DocumentState()
    state.open_path(_restricted(tmp_path, perms=fitz.PDF_PERM_ANNOTATE | fitz.PDF_PERM_PRINT))
    state.begin_edit()                               # commenting is allowed
    state.doc[0].add_text_annot((100, 100), "note")
    state.mark_modified()
    state.undo()                                     # reloads plain working bytes
    assert not state.allows(permissions.MODIFY | permissions.COPY)
    assert state.allows(permissions.ANNOTATE)


@pytest.fixture
def window(tmp_path, monkeypatch):
    from PyQt6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    import app.state.settings as settings_mod
    settings_mod._INSTANCE = None
    from app.main_window import MainWindow
    win = MainWindow()
    win.show()
    yield win
    win.close()
    win.deleteLater()
    app.processEvents()


def test_window_disables_forbidden_commands_until_unlocked(window, tmp_path, monkeypatch):
    labels = {a.property("command_label"): a for a in window._document_actions}
    missing = sorted(set(permissions.COMMAND_PERMISSIONS) - set(labels))
    assert not missing, f"permission map names unknown commands: {missing}"

    window.open_path(str(_restricted(tmp_path)))
    window._update_document_command_state()
    for label in ("Print", "Copy text", "Edit text", "Highlight", "Delete pages…", "Fill form"):
        assert not labels[label].isEnabled(), label
    assert labels["Unlock restrictions…"].isEnabled()

    from PyQt6.QtWidgets import QInputDialog
    monkeypatch.setattr(QInputDialog, "getText", staticmethod(lambda *a, **k: (OWNER, True)))
    window.unlock_restrictions()
    for label in ("Print", "Copy text", "Edit text", "Highlight", "Delete pages…", "Fill form"):
        assert labels[label].isEnabled(), label
