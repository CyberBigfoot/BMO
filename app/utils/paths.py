"""Filesystem path helpers.

Resolves bundled assets (works both from source and inside a PyInstaller
one-folder build) and the per-user ``%AppData%\\BMO`` data directory.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_DIRNAME = "BMO"


def _base_dir() -> Path:
    """Directory that contains the ``assets`` folder.

    When frozen by PyInstaller, data files live next to the executable
    (``sys._MEIPASS`` for one-file, the exe dir for one-folder). In dev we
    walk up from this file to the project root.
    """
    if getattr(sys, "frozen", False):
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    # app/utils/paths.py -> project root is two levels up from "app".
    return Path(__file__).resolve().parents[2]


def resource_path(*relative: str) -> Path:
    """Return an absolute path to a bundled resource under the project root."""
    return _base_dir().joinpath(*relative)


def asset_path(*relative: str) -> Path:
    """Return an absolute path to a file under ``assets/``."""
    return resource_path("assets", *relative)


def appdata_dir() -> Path:
    """Return ``%AppData%\\BMO`` (created on demand)."""
    base = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    path = Path(base) / APP_DIRNAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = appdata_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def recovery_dir() -> Path:
    """Where unsaved documents are parked so a crash doesn't lose them."""
    path = appdata_dir() / "recovery"
    path.mkdir(parents=True, exist_ok=True)
    return path


def settings_file() -> Path:
    return appdata_dir() / "settings.json"


def recent_file() -> Path:
    return appdata_dir() / "recent.json"
