"""Atomic per-document crash recovery; originals are never overwritten."""
from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from app.utils.paths import recovery_dir

MANIFEST_NAME = "manifest.json"


@dataclass
class RecoveryEntry:
    entry_id: str
    name: str
    saved_at: float
    original_path: str | None = None

    @property
    def document(self) -> Path:
        return recovery_dir() / f"{self.entry_id}.pdf"

    @property
    def when(self) -> str:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(self.saved_at))

    def read_bytes(self) -> bytes:
        from app.security.local_vault import unprotect
        return unprotect(self.document.read_bytes())


def _manifest_path() -> Path:
    return recovery_dir() / MANIFEST_NAME


def _valid_id(value):
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{32}", value) is not None


def _atomic(path, data):
    tmp = path.with_name("." + uuid.uuid4().hex + ".tmp")
    try:
        with tmp.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(5):
            try:
                tmp.replace(path)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(.04 * (attempt + 1))
    finally:
        tmp.unlink(missing_ok=True)


def _load_manifest() -> dict[str, dict]:
    try:
        raw = json.loads(_manifest_path().read_text(encoding="utf-8"))
        manifest = raw if isinstance(raw, dict) else {}
    except (OSError, json.JSONDecodeError):
        manifest = {}
    # Sidecars are authoritative, so simultaneous windows cannot lose each
    # other's recoverable documents by racing on the legacy central manifest.
    for path in recovery_dir().glob("*.json"):
        if _valid_id(path.stem):
            try:
                manifest[path.stem] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                pass
    return manifest


def _write_manifest(data: dict[str, dict]) -> None:
    try:
        _atomic(_manifest_path(), json.dumps(data, indent=2).encode("utf-8"))
    except OSError:
        pass


def _process_token(pid):
    """Creation time disambiguates Windows PID reuse after a crash."""
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes as w
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.GetProcessTimes.argtypes = [w.HANDLE] + [ctypes.POINTER(w.FILETIME)] * 4
    kernel.CloseHandle.argtypes = [w.HANDLE]
    handle = kernel.OpenProcess(0x1000, False, int(pid))
    if not handle:
        return None
    try:
        values = [w.FILETIME() for _ in range(4)]
        if kernel.GetProcessTimes(handle, *(ctypes.byref(v) for v in values)):
            return (values[0].dwHighDateTime << 32) | values[0].dwLowDateTime
    finally:
        kernel.CloseHandle(handle)


def store(entry_id: str | None, data: bytes, name: str,
          original_path: str | None = None, *, protected: bool = False) -> str | None:
    """Park *data* for recovery, returning the entry id to reuse next time.

    Passing the previous id overwrites that entry rather than accumulating one
    file per auto-save tick. Returns ``None`` if the copy couldn't be written.
    """
    entry_id = entry_id or uuid.uuid4().hex
    if not _valid_id(entry_id):
        raise ValueError("Invalid recovery identifier")
    target = recovery_dir() / f"{entry_id}.pdf"
    try:
        if protected:
            from app.security.local_vault import protect
            data = protect(data)
        _atomic(target, data)
    except (OSError, RuntimeError):
        return None
    manifest = _load_manifest()
    manifest[entry_id] = {
        "name": name,
        "saved_at": time.time(),
        "original_path": original_path,
        "owner_pid": os.getpid(),
        "owner_started": _process_token(os.getpid()),
    }
    try:
        _atomic(recovery_dir() / f"{entry_id}.json", json.dumps(manifest[entry_id]).encode("utf-8"))
    except OSError:
        return None
    _write_manifest(manifest)
    return entry_id


def discard(entry_id: str | None) -> None:
    """Drop one entry — call when its document gets saved properly."""
    if not entry_id:
        return
    if not _valid_id(entry_id):
        raise ValueError("Invalid recovery identifier")
    manifest = _load_manifest()
    if manifest.pop(entry_id, None) is not None:
        _write_manifest(manifest)
    try:
        (recovery_dir() / f"{entry_id}.pdf").unlink(missing_ok=True)
        (recovery_dir() / f"{entry_id}.json").unlink(missing_ok=True)
    except OSError:
        pass


def pending(*, exclude_active=False) -> list[RecoveryEntry]:
    """Recoverable documents left behind by an abnormal exit, newest first."""
    out: list[RecoveryEntry] = []
    for entry_id, meta in _load_manifest().items():
        if not isinstance(meta, dict) or not _valid_id(entry_id):
            continue
        if exclude_active and meta.get("owner_started"):
            try:
                if _process_token(meta.get("owner_pid", 0)) == meta["owner_started"]:
                    continue
            except (TypeError, ValueError, OverflowError):
                pass
        try:
            saved_at = float(meta.get("saved_at") or 0)
            if not 0 <= saved_at <= 1e11:
                continue
        except (ValueError, TypeError):
            continue
        entry = RecoveryEntry(
            entry_id=entry_id,
            name=str(meta.get("name") or "Untitled.pdf"),
            saved_at=saved_at,
            original_path=meta.get("original_path"),
        )
        if entry.document.exists():     # skip entries whose file went missing
            out.append(entry)
    out.sort(key=lambda e: e.saved_at, reverse=True)
    return out


def clear() -> None:
    """Remove every recovery file — call on a clean exit."""
    folder = recovery_dir()
    for child in list(folder.glob("*.pdf")) + [p for p in folder.glob("*.json") if _valid_id(p.stem)]:
        try:
            child.unlink()
        except OSError:
            pass
    for stray in folder.glob("*.tmp"):
        try:
            stray.unlink()
        except OSError:
            pass
    try:
        _manifest_path().unlink(missing_ok=True)
    except OSError:
        pass
