"""Per-document ``.bmo`` sidecar files.

Stores BMO-specific metadata that should not be written into the PDF itself:
user bookmarks, personal review state, and last-view position. The sidecar
lives next to the PDF as ``<name>.pdf.bmo``.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def sidecar_path(pdf_path: str | Path) -> Path:
    p = Path(pdf_path)
    return p.with_suffix(p.suffix + ".bmo")


def load_sidecar(pdf_path: str | Path) -> dict[str, Any]:
    path = sidecar_path(pdf_path)
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def save_sidecar(pdf_path: str | Path, data: dict[str, Any]) -> None:
    try:
        sidecar_path(pdf_path).write_text(
            json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    except OSError:
        pass


def get_bookmarks(pdf_path: str | Path) -> list[dict[str, Any]]:
    return load_sidecar(pdf_path).get("bookmarks", [])


def set_bookmarks(pdf_path: str | Path, bookmarks: list[dict[str, Any]]) -> None:
    data = load_sidecar(pdf_path)
    data["bookmarks"] = bookmarks
    save_sidecar(pdf_path, data)


def get_review_metadata(pdf_path: str | Path) -> dict[str, dict[str, Any]]:
    """Return BMO-only personal review state keyed by PDF annotation xref.

    Annotation content remains portable in the PDF/XFDF.  Personal statuses
    and subjects stay next to the local document so a reviewer never silently
    writes collaboration metadata into somebody else's PDF.
    """
    value = load_sidecar(pdf_path).get("review_metadata", {})
    if not isinstance(value, dict):
        return {}
    return {str(key): dict(entry) for key, entry in value.items()
            if isinstance(entry, dict)}


def set_review_metadata(pdf_path: str | Path, metadata: dict[str, dict[str, Any]]) -> None:
    data = load_sidecar(pdf_path)
    data["review_metadata"] = {
        str(key): dict(value) for key, value in metadata.items()
        if isinstance(value, dict)
    }
    save_sidecar(pdf_path, data)
