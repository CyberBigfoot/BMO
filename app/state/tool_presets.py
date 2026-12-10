"""Local annotation-style presets.

The values intentionally live in BMO's settings, not in a document or a cloud
profile.  That gives a single reviewer a small personal tool chest while
keeping exported PDFs and XFDF free of BMO-only state.
"""
from __future__ import annotations

from typing import Any

from app.state.settings import get_settings


def _normalise(value: dict[str, Any]) -> dict[str, Any] | None:
    try:
        color = str(value["color"])
        width = float(value.get("width", 2.0))
        opacity = float(value.get("opacity", 1.0))
    except (KeyError, TypeError, ValueError):
        return None
    if not color.startswith("#"):
        return None
    return {
        "color": color,
        "width": max(0.5, min(width, 20.0)),
        "opacity": max(0.1, min(opacity, 1.0)),
    }


def default_for(tool: str) -> dict[str, Any] | None:
    defaults = get_settings().get("tool_defaults", {})
    if not isinstance(defaults, dict):
        return None
    raw = defaults.get(tool)
    return _normalise(raw) if isinstance(raw, dict) else None


def set_default(tool: str, style: dict[str, Any]) -> None:
    value = _normalise(style)
    if value is None:
        return
    settings = get_settings()
    defaults = settings.get("tool_defaults", {})
    defaults = dict(defaults) if isinstance(defaults, dict) else {}
    defaults[tool] = value
    settings.set("tool_defaults", defaults)


def list_presets(tool: str | None = None) -> list[dict[str, Any]]:
    raw = get_settings().get("tool_presets", [])
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict) or (tool and entry.get("tool") != tool):
            continue
        style = _normalise(entry)
        name = str(entry.get("name", "")).strip()
        if style and name:
            out.append({"name": name, "tool": str(entry.get("tool", "")), **style})
    return out


def save_preset(name: str, tool: str, style: dict[str, Any]) -> None:
    name = name.strip()
    value = _normalise(style)
    if not name or value is None:
        return
    settings = get_settings()
    existing = [p for p in list_presets() if not (p["tool"] == tool and p["name"].casefold() == name.casefold())]
    existing.append({"name": name, "tool": tool, **value})
    # A small personal tool chest should stay scannable.
    settings.set("tool_presets", existing[-30:])


def remove_preset(name: str, tool: str) -> None:
    settings = get_settings()
    kept = [p for p in list_presets()
            if not (p["tool"] == tool and p["name"].casefold() == name.casefold())]
    settings.set("tool_presets", kept)
