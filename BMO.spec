# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for BMO PDF Suite (one-folder build).

Build:
    pyinstaller BMO.spec

Produces ``dist/BMO/BMO.exe`` plus its support folder, ready for Inno Setup.
"""
from PyInstaller.utils.hooks import collect_submodules
from pathlib import Path
import os
import sys
import PyQt6

# DLL discovery must not pick up unrelated tools from the developer's PATH.
# In particular, Poppler's ICU has the same filename as Windows ICU but lacks
# the unversioned exports required by Qt. Bundling it prevents QtCore loading.
qt_bin = Path(PyQt6.__file__).parent / "Qt6" / "bin"
windows = Path(os.environ["SystemRoot"])
os.environ["PATH"] = os.pathsep.join(map(str, (
    qt_bin, Path(sys.base_prefix), windows / "System32", windows,
)))

block_cipher = None

# Bundle the whole assets tree (icons, fonts, splash art, sounds).
datas = [("assets/" + name, "assets/" + name) for name in ("icons", "fonts", "sounds", "tessdata")
         if (Path(SPECPATH) / "assets" / name).is_dir()]
datas += [("assets/" + name, "assets") for name in ("bmo-logo.svg", "bmo-pdf-logo.png", "bmo_icon.ico")]
datas += [("licenses", "licenses"), ("LICENSE.txt", "."), ("NOTICE.txt", "."), ("DEPLOYMENT.md", "."), ("PRIVACY.md", ".")]

# PyMuPDF + the Qt modules used at runtime (some are imported lazily).
hiddenimports = [
    "cloudpickle",
    "app.state.process_worker",
    "fitz",
    "pymupdf",
    "PyQt6.QtSvg",
    "PyQt6.QtPrintSupport",
    "PyQt6.QtMultimedia",
    "openpyxl",              # imported lazily in app/tools/tables.py
    "docx",                  # python-docx, imported lazily in tools/docx_import.py
    "fontTools.subset",      # trims fonts added while editing text
] + collect_submodules("reportlab") + collect_submodules("fontTools.ttLib.tables")

# Trim modules we never use to keep the dist small.
excludes = [
    "tkinter", "unittest", "pydoc", "doctest", "test", "tests",
    "matplotlib", "numpy.testing", "PyQt6.QtQml", "PyQt6.QtQuick",
    "PyQt6.QtWebEngineCore", "PyQt6.QtWebEngineWidgets", "PyQt6.Qt3DCore",
]

a = Analysis(
    ["main.py"],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=excludes,
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

# Fail clearly if a cached analysis or another tool supplies foreign binaries.
trusted_binary_roots = (Path(SPECPATH).resolve(), Path(sys.base_prefix).resolve(), windows.resolve())
for destination, source, kind in a.binaries:
    if not any(Path(source).resolve().is_relative_to(root) for root in trusted_binary_roots):
        raise ValueError(f"Unexpected external build dependency: {source}. Rebuild with --clean.")

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="BMO",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,                       # GUI app — no console window
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon="assets/bmo_icon.ico",
    version="version_info.txt",
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[
        # UPX can break some Qt DLLs; exclude the most fragile.
        "Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll", "Qt6Pdf.dll",
        "vcruntime140.dll", "python3*.dll",
    ],
    name="BMO",
)
