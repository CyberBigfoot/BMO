"""Write immutable recovery snapshots in revision order outside the Qt thread."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from threading import Lock

from PyQt6.QtCore import QObject, pyqtSignal

from app.state import crash_recovery


@dataclass(frozen=True)
class RecoverySnapshot:
    data: bytes
    name: str
    path: str | None
    revision: int
    encryption: dict | None = None
    protected_source: bytes | None = None
    password: str | None = None

    def pdf_bytes(self) -> bytes:
        if self.encryption is not None:
            # MuPDF and the GUI must never run concurrently in one process.
            from app.state.process_worker import isolated_document
            options = self.encryption
            return isolated_document(lambda doc, report, cancelled: doc.tobytes(**options),
                                     self.data)
        if self.protected_source is not None:
            from app.security.envelope import EncryptionEnvelope
            return EncryptionEnvelope(self.protected_source, self.password or "").protect(self.data)
        return self.data


class RecoveryWriter(QObject):
    failed = pyqtSignal(str, int, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="PDF recovery")
        self._lock = Lock()
        self._pending: dict[str, RecoverySnapshot | None] = {}

    def submit(self, entry_id: str, snapshot: RecoverySnapshot | None) -> None:
        # One queued operation per tab. A save/close replaces a queued write
        # with a discard, or schedules it immediately after an in-flight write.
        with self._lock:
            queued = entry_id in self._pending
            self._pending[entry_id] = snapshot
            if not queued:
                self._executor.submit(self._write, entry_id)

    def _write(self, entry_id: str) -> None:
        with self._lock:
            snapshot = self._pending.pop(entry_id)
        if snapshot is None:
            crash_recovery.discard(entry_id)
            return
        try:
            entry = crash_recovery.store(entry_id, snapshot.pdf_bytes(), snapshot.name,
                                         snapshot.path, protected=True)
            if not entry:
                raise OSError("Recovery copy could not be written")
        except Exception as exc:
            self.failed.emit(entry_id, snapshot.revision, str(exc))

    def shutdown(self) -> None:
        self._executor.shutdown(wait=True)
