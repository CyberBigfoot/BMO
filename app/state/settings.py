"""Application settings, persisted to ``%AppData%\\BMO\\settings.json``.

A single :class:`Settings` instance is shared process-wide via
:func:`get_settings`. Values fall back to :data:`DEFAULTS` when the file is
missing or a key is absent, so upgrades never crash on an old settings file.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from app.utils.paths import settings_file

DEFAULTS: dict[str, Any] = {
    "pdf_search_folders": [],
    "block_open_url": False,
    "allowed_url_hosts": [],
    "theme": "system",               # dark | light | system (system follows Windows)
    "default_zoom": "fit_width",     # fit_page | fit_width | 100 | <int %>
    "default_view_mode": "continuous",  # single | continuous | two_page (Acrobat's default scrolls)
    "single_key_tools": True,        # V, H, Z, S, U, D, K, X pick tools (Acrobat's accelerators)
    "recent_files_count": 10,        # 5 | 10 | 20
    "recovery_interval": 1,          # independent protected recovery, minutes
    "auto_save_interval": 0,         # minutes; 0 = off
    "auto_lock_timeout": 0,          # minutes; 0 = off
    "secure_clipboard": 0,           # seconds; 0 = off
    "ocr_language": "eng",           # language last used for text recognition
    "snapshot_dpi": 300,             # snapshot-tool render resolution
    "watermark_on_print": "",        # empty = off, else watermark text
    "print_last": {},                # Print dialog choices remembered between prints
    "startup_behavior": "empty",     # empty | last_file | previous_session | file_picker
    "last_session": [],              # tab paths open when BMO last closed
    "tts_rate": 0.0,                 # read-aloud speed (-1..1)
    "tts_voice": "",                 # read-aloud voice name ("" = system default)
    "last_pfx_path": "",             # last digital ID used for signing
    "language": "en_US",
    "check_for_updates": True,
    "last_update_check": 0,          # epoch seconds of the last successful check
    "update_skipped_version": "",    # a version the user chose to skip
    "last_file": "",
    "window_geometry": "",           # hex-encoded QMainWindow.saveGeometry()
    "window_maximized": False,
    "sidebar_visible": True,
    "sidebar_width": 240,            # splitter width of the left sidebar
    "sidebar_panel": 0,              # last active sidebar tab index
    "right_panel_width": 220,
    # Workspace comfort controls.  These stay deliberately small: BMO is a
    # desktop editor, so the user should be able to tune density without
    # turning every document view into a settings project.
    "ribbon_density": "comfortable",  # comfortable | compact
    "ui_scale": 100,                 # 100 | 110 | 125 | 150
    "default_prompt_shown": False,   # first-run "set as default PDF reader" prompt
    "shell_merge_menu": True,        # Explorer right-click "Merge into PDF with BMO"
    "welcome_shown": False,          # first-run guided welcome tour
    # User-authored content. These were written to settings.json without being
    # declared here; they must stay listed or load() would discard them.
    "batch_recipes": [],
    "form_templates": [],            # reusable AcroForm field templates
    "tool_defaults": {},             # per-tool colour/width/opacity defaults
    "tool_presets": [],              # named annotation style presets
    "last_stamp": {},                # the stamp the Stamp tool places next
    "stamp_name": "",                # name on dynamic stamps ("" = Windows user name)
    "stamp_own_color": True,         # stamps keep their own colors (green Approved…)
}


class Settings:
    def __init__(self) -> None:
        self._data: dict[str, Any] = dict(DEFAULTS)
        self._policy = {}
        self.policy_error = ""
        self.load()
        self._load_policy()

    # ------------------------------------------------------------------ io
    def load(self) -> None:
        path = settings_file()
        if path.exists():
            try:
                stored = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(stored, dict):
                    # ``k in stored`` was always true, so the filter was a no-op
                    # and keys from removed features accumulated forever. Every
                    # key BMO actually persists is declared in DEFAULTS.
                    self._data.update({key: _stored_value(key, value)
                                       for key, value in stored.items() if key in DEFAULTS})
            except (ValueError, OSError):
                pass  # keep defaults; a corrupt file should not block startup

    def _load_policy(self):
        path = Path(os.environ.get("PROGRAMDATA", "C:/ProgramData")) / "BMO" / "policy.json"
        allowed = {"check_for_updates", "recovery_interval", "auto_save_interval", "startup_behavior",
                   "theme", "ui_scale", "block_open_url", "allowed_url_hosts"}
        try:
            if not path.exists():
                return
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("Expected a JSON object")
            for key, value in data.items():
                if key not in allowed or type(value) is not type(DEFAULTS[key]):
                    raise ValueError(f"Unsupported policy value: {key}")
                if key.endswith("interval") and not 0 <= value <= 120:
                    raise ValueError(f"Unsupported interval: {key}")
                if key == "ui_scale" and value not in (100, 110, 125, 150):
                    raise ValueError("Unsupported interface scale")
                if key == "allowed_url_hosts" and any(not isinstance(host, str) or not host for host in value):
                    raise ValueError("Hostnames must be nonempty strings")
            self._policy = data
        except (OSError, ValueError) as exc:
            self.policy_error = f"Managed policy could not be loaded: {exc}"

    def is_managed(self, key):
        return key in self._policy

    def save(self) -> None:
        try:
            settings_file().write_text(
                json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8"
            )
        except OSError:
            pass

    # --------------------------------------------------------------- access
    def get(self, key: str, default: Any = None) -> Any:
        return self._policy.get(key, self._data.get(key, DEFAULTS.get(key, default)))

    def set(self, key: str, value: Any) -> None:
        if self.is_managed(key):
            return
        self._data[key] = value
        self.save()

    def update(self, values: dict[str, Any]) -> None:
        self._data.update({k:v for k,v in values.items() if not self.is_managed(k)})
        self.save()

    def as_dict(self) -> dict[str, Any]:
        return {**self._data, **self._policy}


_INSTANCE: Settings | None = None


def _stored_value(key: str, value: Any) -> Any:
    default = DEFAULTS[key]
    if key == "default_zoom":
        if value in ("fit_width", "fit_page"):
            return value
        zoom = str(value)
        if len(zoom) <= 3 and zoom.isascii() and zoom.isdecimal() and 10 <= int(zoom) <= 800:
            return zoom
        return default
    if type(default) is int:
        if type(value) is int or (isinstance(value, str) and value.isascii()
                                  and value.isdecimal() and len(value) <= 10):
            number = int(value)
            # Qt takes a signed int in milliseconds when starting a timer.
            factor = {"auto_save_interval": 60000, "recovery_interval": 60000,
                      "auto_lock_timeout": 60000, "secure_clipboard": 1000}.get(key, 1)
            if key == "last_update_check" or 0 <= number <= 2_147_483_647 // factor:
                return number
        return default
    if type(default) is float:
        return value if type(value) in (int, float) and -1 <= value <= 1 else default
    if key in ("last_session", "pdf_search_folders", "allowed_url_hosts") and isinstance(value, list):
        return [item for item in value if isinstance(item, str) and item]
    return value if type(value) is type(default) else default


def get_settings() -> Settings:
    global _INSTANCE
    if _INSTANCE is None:
        _INSTANCE = Settings()
    return _INSTANCE
