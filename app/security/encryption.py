"""AES-256 document encryption, permission flags, and decryption.

Encryption is expressed as *intent* on :class:`DocumentState` and realised when
the document is next saved (see ``DocumentState._save_kwargs``). This keeps the
"never mutate the original until the user saves" guarantee.
"""
from __future__ import annotations

import fitz

from app.state.document_state import DocumentState

# Friendly permission keys -> PyMuPDF permission bits.
PERMISSION_BITS = {
    "print": fitz.PDF_PERM_PRINT,
    "print_hq": fitz.PDF_PERM_PRINT_HQ,
    "copy": fitz.PDF_PERM_COPY,
    "modify": fitz.PDF_PERM_MODIFY,
    "annotate": fitz.PDF_PERM_ANNOTATE,
    "form": fitz.PDF_PERM_FORM,
    "accessibility": fitz.PDF_PERM_ACCESSIBILITY,
    "assemble": fitz.PDF_PERM_ASSEMBLE,
}

DEFAULT_PERMISSIONS = {
    "print": True, "print_hq": True, "copy": True, "modify": True,
    "annotate": True, "form": True, "accessibility": True, "assemble": True,
}


def build_permissions(flags: dict[str, bool]) -> int:
    perm = 0
    for key, bit in PERMISSION_BITS.items():
        if flags.get(key, False):
            perm |= bit
    return perm


OWNER_REQUIRED = ("Only the document's permissions (owner) password can change "
                  "its security settings.")


def _require_owner(state: DocumentState) -> None:
    if state.was_encrypted and not state.owner_access:
        raise PermissionError(OWNER_REQUIRED)


def password_problem(user_pw: str, owner_pw: str,
                     permissions: dict[str, bool] | None = None) -> str | None:
    """Why these passwords can't protect the document as asked, or None.

    Whoever authenticates with the owner password gets every permission. If
    the owner password is missing (it then defaults to the open password) or
    equals the open password, everyone who can open the file is the owner, and
    any restriction the user ticked off would silently do nothing.
    """
    if not user_pw and not owner_pw:
        return "Set at least an owner or user password."
    restricted = (build_permissions(permissions or DEFAULT_PERMISSIONS)
                  != build_permissions(DEFAULT_PERMISSIONS))
    if restricted and (not owner_pw or owner_pw == user_pw):
        return ("To restrict permissions, set a permissions password that differs from "
                "the open password. Otherwise anyone who can open the file can also "
                "remove the restrictions.")
    return None


def encrypt(state: DocumentState, *, user_pw: str = "", owner_pw: str = "",
            permissions: dict[str, bool] | None = None) -> None:
    """Set AES-256 encryption intent; applied on the next save."""
    _require_owner(state)
    problem = password_problem(user_pw, owner_pw, permissions)
    if problem:
        raise ValueError(problem)
    perms = build_permissions(permissions or DEFAULT_PERMISSIONS)
    state.enc = {
        "method": fitz.PDF_ENCRYPT_AES_256,
        "owner_pw": owner_pw or user_pw,
        "user_pw": user_pw,
        "permissions": perms,
    }
    state.remove_encryption = False
    state.password = user_pw or owner_pw or None
    state.mark_modified()


def remove_encryption(state: DocumentState) -> None:
    """Set intent to save the document without encryption."""
    _require_owner(state)
    state.enc = None
    state.remove_encryption = True
    state.was_encrypted = False
    state.mark_modified()


def permissions_summary(doc: fitz.Document) -> dict[str, bool]:
    """Report currently effective permissions on an open (authenticated) doc."""
    perm = doc.permissions
    return {key: bool(perm & bit) for key, bit in PERMISSION_BITS.items()}
