"""Windows file-association registration for the ``.pdf`` type.

On Windows 10/11 an app **cannot** silently make itself the default handler —
Microsoft requires the user to confirm the choice in Settings (anti-hijack).
So this module does the two things that *are* possible:

1. Register BMO as a candidate PDF handler (per-user, no admin needed) so it
   shows up under "Open with" and in Settings → Default apps.
2. Detect whether BMO is the current default, and open the Windows "Default
   apps" page (deep-linked to BMO when possible) so the user can confirm.

All functions are safe no-ops on non-Windows platforms.
"""
from __future__ import annotations

import sys
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"

PROGID = "BMO.PDF"
APP_REG_NAME = "BMO"
CAPABILITIES_PATH = r"Software\BMO\Capabilities"
FRIENDLY_APP = "BMO PDF Suite"
FRIENDLY_TYPE = "PDF Document"
APP_DESCRIPTION = "Your Digital Document Companion — view, edit and secure PDFs."

if IS_WINDOWS:
    import winreg


def add_to_recent_docs(path: str | Path) -> None:
    """Tell the Windows shell a document was opened, so it appears in the
    taskbar jump list's Recent section and in Explorer's Recent files."""
    if not IS_WINDOWS:
        return
    try:
        import ctypes
        SHARD_PATHW = 0x00000003
        ctypes.windll.shell32.SHAddToRecentDocs(SHARD_PATHW, str(path))
    except Exception:
        pass   # cosmetic integration — never let it break opening a file


def _is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def launch_command(*args: str) -> str:
    """A shell ``command`` string that starts BMO, ending in ``"%1"``.

    *args* are inserted before the file placeholder, which is how the merge
    verb in :mod:`app.utils.shell_merge` asks for ``--merge``.
    """
    exe = Path(sys.executable)
    if _is_frozen():
        parts = [f'"{exe}"']
    else:
        # Running from source: prefer pythonw.exe so no console flashes.
        pyw = exe.with_name("pythonw.exe")
        runner = pyw if pyw.exists() else exe
        main_py = Path(__file__).resolve().parents[2] / "main.py"
        parts = [f'"{runner}"', f'"{main_py}"']
    parts.extend(args)
    parts.append('"%1"')
    return " ".join(parts)


def _launch_command() -> str:
    """The ``shell\\open\\command`` string, ending in ``"%1"``."""
    return launch_command()


def icon_spec() -> str:
    if _is_frozen():
        return f'"{Path(sys.executable)}",0'
    from app.utils.paths import asset_path
    ico = asset_path("bmo_icon.ico")
    if not ico.exists():
        return ""
    # Copy the icon to a stable per-user location so the association keeps
    # working even if the source checkout moves (or OneDrive dehydrates it).
    import os
    import shutil
    stable = Path(os.environ.get("LOCALAPPDATA", "")) / "BMO" / "bmo_icon.ico"
    try:
        stable.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ico, stable)
        return f'"{stable}",0'
    except OSError:
        return f'"{ico}",0'


def _set(root, path: str, name: str | None, value: str) -> None:
    with winreg.CreateKeyEx(root, path, 0, winreg.KEY_WRITE) as key:
        winreg.SetValueEx(key, name or "", 0, winreg.REG_SZ, value)


def notify_shell() -> None:
    """Tell Explorer its association cache is stale, so changes show at once."""
    try:
        import ctypes
        # SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, None, None)
        ctypes.windll.shell32.SHChangeNotify(0x08000000, 0x0000, None, None)
    except Exception:
        pass


_notify_shell = notify_shell


# --------------------------------------------------------------- registration
def register_pdf_handler() -> bool:
    """Register BMO (per-user) as a candidate ``.pdf`` handler. Returns success."""
    if not IS_WINDOWS:
        return False
    try:
        root = winreg.HKEY_CURRENT_USER
        cmd = _launch_command()
        icon = icon_spec()

        # ProgID describing how to open the file with BMO.
        _set(root, rf"Software\Classes\{PROGID}", None, FRIENDLY_TYPE)
        if icon:
            _set(root, rf"Software\Classes\{PROGID}\DefaultIcon", None, icon)
        _set(root, rf"Software\Classes\{PROGID}\shell\open", None, "Open with BMO")
        _set(root, rf"Software\Classes\{PROGID}\shell\open\command", None, cmd)

        # Offer BMO in the .pdf "Open with" list (without changing the default).
        _set(root, r"Software\Classes\.pdf\OpenWithProgids", PROGID, "")

        # Application registration (only meaningful when frozen to a real .exe).
        if _is_frozen():
            base = rf"Software\Classes\Applications\{Path(sys.executable).name}"
            _set(root, base, "FriendlyAppName", FRIENDLY_APP)
            _set(root, rf"{base}\shell\open\command", None, cmd)
            _set(root, rf"{base}\SupportedTypes", ".pdf", "")

        # Capabilities → makes BMO appear as a selectable app in Default apps.
        _set(root, r"Software\BMO\Capabilities", "ApplicationName", FRIENDLY_APP)
        _set(root, r"Software\BMO\Capabilities", "ApplicationDescription", APP_DESCRIPTION)
        _set(root, r"Software\BMO\Capabilities\FileAssociations", ".pdf", PROGID)
        _set(root, r"Software\RegisteredApplications", APP_REG_NAME, CAPABILITIES_PATH)

        _notify_shell()
        return True
    except OSError:
        return False


def _delete_tree(root, path: str) -> None:
    try:
        with winreg.OpenKey(root, path, 0, winreg.KEY_READ | winreg.KEY_WRITE) as key:
            while True:
                try:
                    sub = winreg.EnumKey(key, 0)
                except OSError:
                    break
                _delete_tree(root, f"{path}\\{sub}")
        winreg.DeleteKey(root, path)
    except OSError:
        pass


def unregister_pdf_handler() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        root = winreg.HKEY_CURRENT_USER
        _delete_tree(root, rf"Software\Classes\{PROGID}")
        _delete_tree(root, r"Software\BMO")
        if _is_frozen():
            _delete_tree(root, rf"Software\Classes\Applications\{Path(sys.executable).name}")
        for path, name in (
            (r"Software\Classes\.pdf\OpenWithProgids", PROGID),
            (r"Software\RegisteredApplications", APP_REG_NAME),
        ):
            try:
                with winreg.OpenKey(root, path, 0, winreg.KEY_WRITE) as key:
                    winreg.DeleteValue(key, name)
            except OSError:
                pass
        _notify_shell()
        return True
    except OSError:
        return False


# ----------------------------------------------------------------- detection
def is_registered() -> bool:
    if not IS_WINDOWS:
        return False
    try:
        winreg.CloseKey(winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, rf"Software\Classes\{PROGID}\shell\open\command"))
        return True
    except OSError:
        return False


def current_default_progid() -> str | None:
    """The ProgID Windows currently uses for ``.pdf`` (the real default)."""
    if not IS_WINDOWS:
        return None
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts\.pdf\UserChoice",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "ProgId")
            return value
    except OSError:
        return None


def is_default() -> bool:
    return current_default_progid() == PROGID


# ------------------------------------------------------------------- settings
def open_default_apps_settings() -> bool:
    """Open Windows "Default apps", deep-linked to BMO when supported (Win11)."""
    if not IS_WINDOWS:
        return False
    from PyQt6.QtCore import QUrl
    from PyQt6.QtGui import QDesktopServices
    for uri in (f"ms-settings:defaultapps?registeredAppUser={APP_REG_NAME}",
                "ms-settings:defaultapps"):
        if QDesktopServices.openUrl(QUrl(uri)):
            return True
    return False
