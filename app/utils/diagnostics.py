"""Support reports contain versions and safe configuration, never documents."""
import importlib.metadata
import json
import platform
import sys
from pathlib import Path
from app import __version__


def report(settings=None):
    packages = {}
    for name in ("PyQt6", "PyQt6-Qt6", "PyMuPDF", "pypdf", "pyhanko", "Pillow", "cloudpickle"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = "Not installed"
    safe = ("theme", "ui_scale", "default_view_mode", "recovery_interval", "auto_save_interval", "check_for_updates")
    return {"application": "BMO", "version": __version__, "python": platform.python_version(),
            "platform": platform.system(), "os_release": platform.release(), "architecture": platform.machine(),
            "frozen": bool(getattr(sys, "frozen", False)), "packages": packages,
            "settings": {key: settings.get(key) for key in safe} if settings else {},
            "privacy": "This report excludes document contents, document names, paths, usernames and credentials."}


def export(path, settings=None):
    Path(path).write_text(json.dumps(report(settings), indent=2), encoding="utf-8")
