"""The version lives in four places and has drifted before.

`app/__init__.py`, `version_info.txt` (Windows resource), `BMO_Setup.iss`
(installer) and `README.md` must all agree, or the installed app reports a
different version from the installer that produced it.
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app import __version__

ROOT = Path(__file__).resolve().parents[1]


def _read(name: str) -> str:
    return (ROOT / name).read_text(encoding="utf-8")


def test_version_is_a_three_part_number():
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__), __version__


def test_windows_version_resource_matches():
    source = _read("version_info.txt")
    parts = tuple(int(p) for p in __version__.split("."))

    for field in ("filevers", "prodvers"):
        found = re.search(rf"{field}=\((\d+), *(\d+), *(\d+), *(\d+)\)", source)
        assert found, f"{field} not found in version_info.txt"
        assert tuple(int(g) for g in found.groups()[:3]) == parts, field

    for field in ("FileVersion", "ProductVersion"):
        found = re.search(rf"StringStruct\('{field}', *'([\d.]+)'\)", source)
        assert found, f"{field} not found in version_info.txt"
        assert found.group(1).startswith(__version__), field


def test_installer_script_matches():
    found = re.search(r'#define +MyAppVersion +"([\d.]+)"', _read("BMO_Setup.iss"))
    assert found, "MyAppVersion not found in BMO_Setup.iss"
    assert found.group(1) == __version__


def test_readme_does_not_cite_a_stale_version():
    cited = set(re.findall(r"BMO_Setup_([\d.]+)\.exe", _read("README.md")))
    assert cited, "README no longer shows the installer filename"
    assert cited == {__version__}, f"README cites {cited}, code is {__version__}"
