"""Recent-files list with pinning, an encrypted-document flag, and the last
view state (reading position) per file.

Persisted to ``%AppData%\\BMO\\recent.json``. Each entry is a dict::

    {"path": str, "pinned": bool, "encrypted": bool, "ts": float,
     "view": {"page": int, "zoom_mode": str, "zoom": float, "view_mode": str}}
"""
from __future__ import annotations

import json
import time
from typing import Any

from app.state.settings import get_settings
from app.utils.paths import recent_file


class RecentFiles:
    def __init__(self) -> None:
        self._items: list[dict[str, Any]] = []
        self.load()

    def load(self) -> None:
        path = recent_file()
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(data, list):
                    self._items = [i for i in data if isinstance(i, dict) and i.get("path")]
            except (json.JSONDecodeError, OSError):
                self._items = []

    def save(self) -> None:
        try:
            recent_file().write_text(
                json.dumps(self._items, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            pass

    def add(self, path: str, encrypted: bool = False) -> None:
        old = next((i for i in self._items if i["path"] == path), None)
        self._items = [i for i in self._items if i["path"] != path]
        entry: dict[str, Any] = {
            "path": path, "pinned": bool(old and old.get("pinned")),
            "encrypted": encrypted, "ts": time.time(),
        }
        if old and isinstance(old.get("view"), dict):
            entry["view"] = old["view"]     # keep the saved reading position
        self._items.insert(0, entry)
        self._trim()
        self.save()

    # ------------------------------------------------- per-file view state
    def view_state(self, path: str) -> dict[str, Any] | None:
        """Last reading position for *path* (or ``None`` if unknown)."""
        for i in self._items:
            if i["path"] == path:
                view = i.get("view")
                return view if isinstance(view, dict) else None
        return None

    def set_view_state(self, path: str, view: dict[str, Any]) -> None:
        for i in self._items:
            if i["path"] == path:
                i["view"] = view
                self.save()
                return

    def toggle_pin(self, path: str) -> None:
        for i in self._items:
            if i["path"] == path:
                i["pinned"] = not i.get("pinned", False)
        self.save()

    def remove(self, path: str) -> None:
        self._items = [i for i in self._items if i["path"] != path]
        self.save()

    def clear(self) -> None:
        self._items = [i for i in self._items if i.get("pinned")]
        self.save()

    def items(self) -> list[dict[str, Any]]:
        # Pinned first, then by recency; capped to the configured count + pins.
        limit = int(get_settings().get("recent_files_count", 10))
        pinned = [i for i in self._items if i.get("pinned")]
        unpinned = [i for i in self._items if not i.get("pinned")][:limit]
        return pinned + unpinned

    def _trim(self) -> None:
        limit = int(get_settings().get("recent_files_count", 10))
        pinned = [i for i in self._items if i.get("pinned")]
        unpinned = [i for i in self._items if not i.get("pinned")][: max(limit, 0)]
        self._items = pinned + unpinned


_INSTANCE: RecentFiles | None = None


def get_recent_files() -> RecentFiles:
    global _INSTANCE
    if _INSTANCE is None:
        _INSTANCE = RecentFiles()
    return _INSTANCE
