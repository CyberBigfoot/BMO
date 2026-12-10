"""The Explorer right-click verb: "Merge into PDF with BMO".

Select a mixture of PDFs, Word documents and photos in Explorer, right-click,
and BMO opens with them queued in the Merge Files dialog — no need to have the
app running first.

Three details make the difference between this working and *almost* working:

* **One verb name everywhere.** Explorer only shows a verb on a multi-file
  selection when *every* selected file offers a verb with the same key name.
  So ``.pdf``, ``.docx`` and every picture type register the identical key,
  :data:`VERB`. Different names per type would make the item vanish the moment
  the selection was mixed — which is exactly the case this feature exists for.
* **``MultiSelectModel=Player``.** Without it Explorer runs the command once
  per file. With it, all the paths arrive in one launch.
  :mod:`app.utils.merge_queue` still covers the cases where Windows ignores it.
* **``SystemFileAssociations``, not the ProgID.** Hanging the verb off the file
  *type* rather than off whoever currently owns ``.pdf`` means BMO adds a menu
  item without touching another app's association, and the item survives the
  user changing their default PDF reader.

Registration is per-user (``HKCU\\Software\\Classes``) so it needs no admin
rights; the installer writes the same keys machine-wide for all users. Where
both exist the shell merges them into one menu item, not two.

**Windows 11 note:** this is a classic shell verb, so it appears under
*Show more options* (Shift+F10) rather than in the short modern menu. Putting
it in the modern menu requires a packaged IExplorerCommand extension, which is
a different (MSIX-signed) delivery mechanism.

All functions are safe no-ops off Windows.
"""
from __future__ import annotations

import sys

from app.utils import file_association as fa

IS_WINDOWS = sys.platform == "win32"

# The shared verb key. Changing this orphans previously written keys, so
# unregister_merge_menu() must run against the old name first.
VERB = "BMO.MergeToPDF"
MENU_TEXT = "Merge into PDF with BMO"

# Types the verb is offered on. Kept in step with app.tools.merge_files —
# there is a test asserting the two agree.
MERGE_EXTENSIONS = (
    ".pdf", ".docx", ".doc",
    ".png", ".jpg", ".jpeg", ".jfif", ".bmp", ".gif", ".tif", ".tiff", ".webp",
)
# Windows tags most picture formats with PerceivedType=image, which covers
# camera and scanner formats the explicit list above misses.
MERGE_PERCEIVED_TYPES = ("image",)

_CLASSES = r"Software\Classes\SystemFileAssociations"

if IS_WINDOWS:
    import winreg


def _targets() -> tuple[str, ...]:
    """Every ``SystemFileAssociations`` subkey the verb is written under."""
    return MERGE_EXTENSIONS + MERGE_PERCEIVED_TYPES


def _verb_key(target: str) -> str:
    return rf"{_CLASSES}\{target}\shell\{VERB}"


def merge_command() -> str:
    """The ``command`` value, e.g. ``"C:\\...\\BMO.exe" --merge "%1"``."""
    return fa.launch_command("--merge")


# --------------------------------------------------------------- registration
def register_merge_menu() -> bool:
    """Add the verb for the current user. Returns success."""
    if not IS_WINDOWS:
        return False
    command = merge_command()
    icon = fa.icon_spec()
    root = winreg.HKEY_CURRENT_USER
    try:
        for target in _targets():
            base = _verb_key(target)
            with winreg.CreateKeyEx(root, base, 0, winreg.KEY_WRITE) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, MENU_TEXT)
                # Player: one launch receives the whole selection.
                winreg.SetValueEx(key, "MultiSelectModel", 0, winreg.REG_SZ, "Player")
                if icon:
                    winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, icon)
            with winreg.CreateKeyEx(root, rf"{base}\command", 0,
                                    winreg.KEY_WRITE) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, command)
        fa.notify_shell()
        return True
    except OSError:
        return False


def unregister_merge_menu() -> bool:
    """Remove the verb for the current user. Returns success."""
    if not IS_WINDOWS:
        return False
    root = winreg.HKEY_CURRENT_USER
    for target in _targets():
        base = _verb_key(target)
        try:
            winreg.DeleteKey(root, rf"{base}\command")
        except OSError:
            pass
        try:
            winreg.DeleteKey(root, base)
        except OSError:
            pass
    fa.notify_shell()
    return True


def registered_command() -> str | None:
    """The command currently registered for this user, if any."""
    if not IS_WINDOWS:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            rf"{_verb_key(MERGE_EXTENSIONS[0])}\command") as key:
            value, _ = winreg.QueryValueEx(key, "")
            return str(value)
    except OSError:
        return None


def is_registered() -> bool:
    return registered_command() is not None


def sync_registration(enabled: bool) -> bool:
    """Make the registry match the user's preference, cheaply.

    Called on every start, so it must do nothing in the common case. It *does*
    rewrite the keys when the stored command no longer matches — that's how a
    moved or reinstalled BMO repairs a menu item that would otherwise launch a
    path that no longer exists.
    """
    if not IS_WINDOWS:
        return False
    current = registered_command()
    if not enabled:
        return unregister_merge_menu() if current is not None else False
    if current == merge_command():
        return False
    return register_merge_menu()
