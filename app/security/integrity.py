"""Content integrity: SHA-256 hashing and a recorded baseline per file.

Baselines are kept in the user's own profile (``%AppData%\\BMO\\integrity.json``),
keyed by the file's full path on this PC. They used to be stored in the
``<name>.pdf.bmo`` sidecar next to the PDF, where anyone able to change the PDF
could also rewrite the expected hash and make a tampered file "match". BMO no
longer trusts those sidecar values; :func:`legacy_sidecar_hash` only reports
that one exists so the user can record a new baseline.
"""
from __future__ import annotations

import hashlib
import json
import os
import uuid
from pathlib import Path

from app.utils.paths import appdata_dir
from app.utils.sidecar import load_sidecar, save_sidecar, sidecar_path

_LEGACY_KEY = "locked_sha256"


def sha256_file(path: str | Path) -> str | None:
    try:
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ------------------------------------------------------------ baseline store
def _store() -> Path:
    return appdata_dir() / "integrity.json"


def _key(pdf_path: str | Path) -> str:
    return os.path.normcase(str(Path(pdf_path).resolve()))


def _load() -> dict[str, str]:
    try:
        data = json.loads(_store().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {str(k): v for k, v in data.items() if isinstance(v, str)}


def _save(data: dict[str, str]) -> None:
    store = _store()
    temporary = store.with_name(f".integrity-{uuid.uuid4().hex}.tmp")
    try:
        temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False),
                             encoding="utf-8")
        temporary.replace(store)
    finally:
        temporary.unlink(missing_ok=True)


def lock_hash(pdf_path: str | Path) -> str | None:
    """Record the file's current hash as its baseline.

    Returns the digest, or None if the file couldn't be read or the baseline
    couldn't be stored.
    """
    digest = sha256_file(pdf_path)
    if digest is None:
        return None
    try:
        data = _load()
        data[_key(pdf_path)] = digest
        _save(data)
    except OSError:
        return None
    _drop_legacy(pdf_path)
    return digest


def locked_hash(pdf_path: str | Path) -> str | None:
    return _load().get(_key(pdf_path))


def legacy_sidecar_hash(pdf_path: str | Path) -> str | None:
    """A baseline left in the sidecar by an older BMO. Never trusted."""
    value = load_sidecar(pdf_path).get(_LEGACY_KEY)
    return value if isinstance(value, str) else None


def _drop_legacy(pdf_path: str | Path) -> None:
    data = load_sidecar(pdf_path)
    if _LEGACY_KEY not in data:
        return
    del data[_LEGACY_KEY]
    if data:
        save_sidecar(pdf_path, data)
    else:
        try:
            sidecar_path(pdf_path).unlink()
        except OSError:
            pass


def verify(pdf_path: str | Path) -> tuple[bool, str | None, str | None]:
    """Return ``(matches, current, locked)``. ``matches`` is True when there is
    no baseline, or when the current hash equals it."""
    locked = locked_hash(pdf_path)
    current = sha256_file(pdf_path)
    if locked is None:
        return True, current, None
    return (current == locked), current, locked
