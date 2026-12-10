"""Small filesystem/formatting helpers shared across the app."""
from __future__ import annotations

from pathlib import Path


def human_size(num_bytes: int) -> str:
    """Format a byte count as a friendly string (e.g. ``1.4 MB``)."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(size)} {unit}"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TB"


def unique_path(path: Path) -> Path:
    """Return ``path`` or a non-colliding sibling like ``name (2).pdf``."""
    if not path.exists():
        return path
    stem, suffix, parent = path.stem, path.suffix, path.parent
    i = 2
    while True:
        candidate = parent / f"{stem} ({i}){suffix}"
        if not candidate.exists():
            return candidate
        i += 1


def is_pdf(path: str | Path) -> bool:
    return str(path).lower().endswith(".pdf")
