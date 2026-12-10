"""The per-tab document model.

Wraps a single :class:`fitz.Document`, owns the undo/redo history (full-bytes
snapshots), tracks the modified flag, the integrity hash, and the encryption
*intent* to re-apply on save. The UI never touches ``fitz`` directly for
mutations — tools call :meth:`begin_edit` then mutate ``state.doc`` then
:meth:`mark_modified`, which keeps undo and the dirty flag consistent.
"""
from __future__ import annotations

import hashlib
import os
import tempfile
from pathlib import Path
from typing import Any

import fitz
from PyQt6.QtCore import QObject, pyqtSignal


class PasswordRequired(Exception):
    """Raised by :meth:`open_path` when a user password is needed/incorrect."""


class SignedDocumentError(RuntimeError):
    """A destructive rewrite needs an explicitly acknowledged separate copy."""


class DocumentState(QObject):
    # Content/structure changed — consumers should re-render everything.
    changed = pyqtSignal()
    # Current page index changed (value = new 0-based index).
    page_changed = pyqtSignal(int)
    # Dirty flag flipped (value = is_modified).
    modified_changed = pyqtSignal(bool)

    MAX_UNDO = 25
    # Undo snapshots are whole-document copies, so a 25-deep history on a large
    # scan can reach several GB. Evict on total size as well as depth.
    MAX_UNDO_BYTES = 512 * 1024 * 1024

    def __init__(self) -> None:
        super().__init__()
        self.doc: fitz.Document | None = None
        self.path: Path | None = None
        self._modified = False
        self._undo: list[bytes] = []
        self._redo: list[bytes] = []
        self.current_page = 0
        # Bumped on every content change. Background jobs capture it when they
        # start and refuse to apply their result if it moved on meanwhile; it
        # also keys the serialized-bytes cache below.
        self._revision = 0
        # One serialization per revision, shared by the undo stack, the render
        # thread and search. Without it a single annotation stroke serialized
        # the whole document twice (begin_edit, then the canvas re-snapshot).
        self._snapshot: bytes | None = None
        self._snapshot_rev = -1
        self._plain_source_revision = -1
        self._undo_bytes = 0

        # Encryption intent (re-applied on save).
        self.was_encrypted = False
        self.enc: dict[str, Any] | None = None   # new encryption to apply
        self.remove_encryption = False
        self.password: str | None = None
        self._envelope = None
        self._signed_original: bytes | None = None
        self.has_signatures = False
        self.signature_status = "Not validated"
        # Set once an acknowledged copy has broken the signatures it carries;
        # from then on there is nothing left to protect in that file.
        self.signatures_invalidated = False

        # Owner-password permissions, captured at open: undo and job results
        # reload from plain working bytes, which carry no permission flags.
        self.permissions = -1
        self.owner_access = True
        self._protected_source: bytes | None = None

        # Integrity.
        self.opened_sha256: str | None = None
        self.locked_sha256: str | None = None
        self.sharing_terms: set[str] = set()

    # ----------------------------------------------------------- lifecycle
    def open_path(self, path: str | Path, password: str | None = None) -> None:
        path = Path(path)
        data = path.read_bytes()
        doc = fitz.open(stream=data, filetype="pdf")
        access = 0
        if doc.needs_pass:
            access = doc.authenticate(password) if password else 0
            if not access:
                doc.close()
                raise PasswordRequired(str(path))
        elif password:
            # Readable without a password; the owner password unlocks the rest.
            access = doc.authenticate(password)
        from app.security import permissions
        encrypted = bool(doc.metadata.get("encryption"))
        envelope = None
        if encrypted:
            from app.security.envelope import EncryptionEnvelope
            envelope = EncryptionEnvelope(data, password or "")
        self.was_encrypted = encrypted
        self.password = password if encrypted else None
        self.enc = None
        self.remove_encryption = False
        self._envelope = envelope
        self.permissions = doc.permissions if encrypted else -1
        self.owner_access = (not encrypted or bool(access & 4)
                             or permissions.is_complete(doc.permissions))
        self._protected_source = data if encrypted else None
        self.signatures_invalidated = False
        self.has_signatures = self._has_signed_widget(doc)
        self._signed_original = data if self.has_signatures else None
        self.signature_status = "Not validated" if self.has_signatures else "No signatures"
        self._set_doc(doc)
        self.path = path
        self.sharing_terms.clear()
        self.opened_sha256 = hashlib.sha256(data).hexdigest()
        if not encrypted and not doc.is_repaired and doc.version_count == 1:
            self._plain_source_revision = self._revision
        self.current_page = 0
        self._modified = False
        self._clear_history()
        self.changed.emit()
        self.modified_changed.emit(False)

    @staticmethod
    def _has_signed_widget(doc: fitz.Document) -> bool:
        # Also find widgets in PDFs with a missing or inaccurate AcroForm flag.
        for i in range(doc.page_count):
            if any(entry[1] == fitz.PDF_ANNOT_WIDGET for entry in doc.page_annot_xrefs(i)):
                page = doc[i]
                if any(widget.is_signed for widget in page.widgets(types=[fitz.PDF_WIDGET_TYPE_SIGNATURE])):
                    return True
        return False

    def load_bytes(self, data: bytes, filetype: str = "pdf") -> None:
        self._reset_protection()
        self._set_doc(fitz.open(stream=data, filetype=filetype))
        self.path = None
        self.current_page = 0
        self._modified = True
        self._clear_history()
        self.changed.emit()

    def new_blank(self, width: float = 612, height: float = 792) -> None:
        self._reset_protection()
        doc = fitz.open()
        doc.new_page(width=width, height=height)
        self._set_doc(doc)
        self.path = None
        self.current_page = 0
        self._modified = True
        self._clear_history()
        self.changed.emit()

    def swap_doc_bytes(self, data: bytes) -> None:
        """Replace the in-memory document content while keeping path/identity.

        Callers that want this on the undo stack must call :meth:`begin_edit`
        before and :meth:`mark_modified` after.
        """
        self._set_doc(fitz.open(stream=data, filetype="pdf"))
        self.current_page = min(self.current_page, max(0, self.page_count - 1))

    def _set_doc(self, doc: fitz.Document) -> None:
        old = self.doc
        self.doc = doc
        self._revision += 1
        if old is not None and old is not doc:
            try:
                old.close()
            except Exception:
                pass

    def close(self) -> None:
        if self.doc is not None:
            try:
                self.doc.close()
            except Exception:
                pass
        self.doc = None
        self._clear_history()
        self._snapshot = None
        self._reset_protection()

    def _reset_protection(self) -> None:
        self.sharing_terms.clear()
        self.was_encrypted = False
        self.enc = None
        self.remove_encryption = False
        self.password = None
        self._envelope = None
        self._signed_original = None
        self.has_signatures = False
        self.signature_status = "No signatures"
        self.signatures_invalidated = False
        self.permissions = -1
        self.owner_access = True
        self._protected_source = None

    # --------------------------------------------------------- permissions
    def allows(self, permission: int) -> bool:
        """Whether the security settings permit any of the *permission* bits
        (``fitz.PDF_PERM_*``) with the password the document was opened with."""
        return self.owner_access or bool(self.permissions & permission)

    def unlock_owner(self, password: str) -> bool:
        """Gain full rights with the document's owner (permissions) password."""
        if self.owner_access:
            return True
        if not password or self._protected_source is None:
            return False
        probe = fitz.open(stream=self._protected_source, filetype="pdf")
        try:
            granted = bool(probe.authenticate(password) & 4)
        finally:
            probe.close()
        self.owner_access = granted
        return granted

    def _require_edit_rights(self) -> None:
        from app.security import permissions
        if not self.allows(permissions.ANY_EDIT):
            raise PermissionError(permissions.LOCKED_MESSAGE)

    # --------------------------------------------------------------- query
    @property
    def is_open(self) -> bool:
        return self.doc is not None and not self.doc.is_closed

    @property
    def revision(self) -> int:
        """Monotonic content counter — see :attr:`_revision`."""
        return self._revision

    @property
    def page_count(self) -> int:
        return self.doc.page_count if self.doc else 0

    @property
    def is_modified(self) -> bool:
        return self._modified

    @property
    def is_encrypted(self) -> bool:
        if self.enc is not None:
            return True
        return self.was_encrypted and not self.remove_encryption

    @property
    def display_name(self) -> str:
        if self.path:
            return self.path.name
        return "Untitled.pdf"

    def get_page(self, index: int) -> fitz.Page:
        return self.doc[index]

    # ----------------------------------------------------------- undo/redo
    def begin_edit(self) -> None:
        """Snapshot the current document before a mutation (call once per op)."""
        if self.doc is None:
            return
        self._require_edit_rights()
        data = self.snapshot()
        if data is None:
            return
        self._undo.append(data)
        self._undo_bytes += len(data)
        # Evict oldest history on either depth or total bytes. The byte budget
        # always leaves one level standing: on a document whose single snapshot
        # exceeds the budget, dropping everything would silently disable undo.
        while len(self._undo) > self.MAX_UNDO or (
            len(self._undo) > 1 and self._undo_bytes > self.MAX_UNDO_BYTES
        ):
            self._undo_bytes -= len(self._undo.pop(0))
        self._redo.clear()

    def mark_modified(self) -> None:
        self._revision += 1
        if not self._modified:
            self._modified = True
            self.modified_changed.emit(True)
        self.changed.emit()

    def mark_saved(self) -> None:
        if self._modified:
            self._modified = False
            self.modified_changed.emit(False)

    @property
    def can_undo(self) -> bool:
        return bool(self._undo)

    @property
    def can_redo(self) -> bool:
        return bool(self._redo)

    def undo(self) -> bool:
        if not self._undo or self.doc is None:
            return False
        current = self.snapshot()
        if current is not None:
            self._redo.append(current)
        data = self._undo.pop()
        self._undo_bytes -= len(data)
        self._reload(data)
        self.mark_modified()
        return True

    def redo(self) -> bool:
        if not self._redo or self.doc is None:
            return False
        current = self.snapshot()
        if current is not None:
            self._undo.append(current)
            self._undo_bytes += len(current)
        data = self._redo.pop()
        self._reload(data)
        self.mark_modified()
        return True

    def _reload(self, data: bytes) -> None:
        self._set_doc(fitz.open(stream=data, filetype="pdf"))
        self.current_page = min(self.current_page, max(0, self.page_count - 1))

    def _clear_history(self) -> None:
        self._undo.clear()
        self._redo.clear()
        self._undo_bytes = 0

    # ------------------------------------------------------------ navigate
    def set_current_page(self, index: int) -> None:
        if self.doc is None:
            return
        index = max(0, min(index, self.page_count - 1))
        if index != self.current_page:
            self.current_page = index
            self.page_changed.emit(index)

    # ---------------------------------------------------------------- save
    def save(self, target: str | Path | None = None, *,
             allow_signature_invalidation: bool = False) -> Path:
        """Save to *target* (or the current path). Uses a temp file + atomic
        replace so the original is never left half-written."""
        if self.doc is None:
            raise RuntimeError("No document open")
        target = Path(target) if target else self.path
        if target is None:
            raise RuntimeError("No target path; use Save As")

        same_target = self.path is not None and target.resolve() == self.path.resolve()
        if self.is_modified:
            self._require_edit_rights()
        protects_signatures = self.has_signatures and not self.signatures_invalidated
        if protects_signatures and self.is_modified:
            if not allow_signature_invalidation or same_target:
                raise SignedDocumentError(
                    "These edits invalidate existing digital signatures. "
                    "Save an explicitly acknowledged separate copy to keep the signed original.")
        data = (self._signed_original if protects_signatures and not self.is_modified
                and self.enc is None and not self.remove_encryption else self.export_bytes())
        # Validate the complete output before touching the original. Keep the
        # live document open: it is memory-backed, including documents opened
        # from disk, so Windows file replacement cannot strand the session.
        reopened = fitz.open(stream=data, filetype="pdf")
        if reopened.needs_pass and not reopened.authenticate(self.password or ""):
            reopened.close()
            raise RuntimeError("Saved PDF failed password verification; original preserved.")
        output_encrypted = bool(reopened.metadata.get("encryption"))
        if output_encrypted != self.is_encrypted or reopened.page_count != self.page_count:
            reopened.close()
            raise RuntimeError("Saved PDF failed preservation checks; original preserved.")
        from app.security.envelope import EncryptionEnvelope
        tmp = None
        try:
            envelope = EncryptionEnvelope(data, self.password or "") if output_encrypted else None
            fd, name = tempfile.mkstemp(prefix=".bmo-", suffix=".tmp", dir=target.parent)
            tmp = Path(name)
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(tmp, target)
        except BaseException:
            reopened.close()
            raise
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
        self._set_doc(reopened)
        self.path = target
        self.opened_sha256 = self._hash_file(target)
        self.remove_encryption = False
        self.was_encrypted = output_encrypted
        self.enc = None
        self._envelope = envelope
        self._protected_source = data if output_encrypted else None
        if not output_encrypted:
            self.permissions = -1
            self.owner_access = True
        if allow_signature_invalidation and protects_signatures and self.is_modified:
            self.signature_status = "Modified after signing — validation required"
            self._signed_original = data
            # This copy's signatures are already broken; later saves of it
            # have nothing left to protect and must not be refused.
            self.signatures_invalidated = True
        self.mark_saved()
        self.changed.emit()
        return target

    def export_bytes(self) -> bytes:
        if self.doc is None:
            raise RuntimeError("No document open")
        if self.enc is None and self.was_encrypted and not self.remove_encryption:
            if self._envelope is None:
                raise RuntimeError("Encryption credentials unavailable; refusing an unprotected export.")
            return self._envelope.protect(self.snapshot())
        return self.doc.tobytes(**self._save_kwargs())

    def recovery_snapshot(self):
        """Hand off the bytes already captured by the canvas for this revision."""
        from app.state.recovery_writer import RecoverySnapshot
        if self._snapshot_rev != self.revision or self._snapshot is None:
            raise RuntimeError("No current document snapshot is available for recovery")
        source = None
        if self.enc is None and self.is_encrypted:
            source = self._protected_source
            if source is None:
                raise RuntimeError("Cannot preserve the document's encryption for recovery")
        return RecoverySnapshot(self._snapshot, self.display_name,
                                str(self.path) if self.path else None, self.revision,
                                self._save_kwargs() if self.enc is not None else None,
                                source, self.password)

    def snapshot(self) -> bytes | None:
        """Plain working bytes of the current document, cached per revision.

        Unlike :meth:`export_bytes` this deliberately skips the encryption
        intent: undo, the render thread and background workers all need
        readable content, not a save-ready artefact.

        Every consumer must go through here rather than calling
        ``doc.tobytes()`` directly — that duplication is what made each edit
        serialize the document twice on the GUI thread. Returns ``None`` if the
        document can't be serialized, which callers already handle.
        """
        if self.doc is None:
            return None
        if self._snapshot is not None and self._snapshot_rev == self._revision:
            return self._snapshot
        try:
            # MuPDF retains the immutable source buffer. Only reuse it if it
            # still describes the live, plain document with no older revisions.
            doc = self.doc
            if self._revision == self._plain_source_revision and not doc.is_dirty:
                data = doc.stream
            else:
                data = doc.tobytes()
        except Exception:
            return None
        self._snapshot = data
        self._snapshot_rev = self._revision
        return data

    def _save_kwargs(self) -> dict[str, Any]:
        kwargs: dict[str, Any] = {"garbage": 3, "deflate": True}
        if self.enc is not None:
            kwargs.update(
                encryption=self.enc.get("method", fitz.PDF_ENCRYPT_AES_256),
                owner_pw=self.enc.get("owner_pw", ""),
                user_pw=self.enc.get("user_pw", ""),
                permissions=self.enc.get("permissions", -1),
            )
        elif self.remove_encryption:
            kwargs["encryption"] = fitz.PDF_ENCRYPT_NONE
        elif self.was_encrypted:
            kwargs["encryption"] = fitz.PDF_ENCRYPT_KEEP
        return kwargs

    # ----------------------------------------------------------- integrity
    @staticmethod
    def _hash_file(path: str | Path) -> str | None:
        try:
            h = hashlib.sha256()
            with open(path, "rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            return h.hexdigest()
        except OSError:
            return None

    def current_file_hash(self) -> str | None:
        return self._hash_file(self.path) if self.path else None

    def is_externally_modified(self) -> bool:
        """True if the file on disk changed since we opened/saved it."""
        if not self.path or not self.opened_sha256:
            return False
        current = self._hash_file(self.path)
        return current is not None and current != self.opened_sha256
