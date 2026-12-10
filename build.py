r"""Clean one-folder export of BMO via PyInstaller.

Why this exists:
    The project lives inside a OneDrive-synced folder. Every build writes
    hundreds of MB into build/ and dist/; OneDrive immediately starts uploading
    them and holds the files open. The *next* build's clean step then trips over
    those locks -> "PermissionError: [WinError 5] Access is denied". A plain
    ``pyinstaller BMO.spec --clean`` has no retry, so it dies instantly.

    This script removes the problem at the source: it builds into
    %LOCALAPPDATA%\BMO_Build, which OneDrive never touches. Nothing under the
    OneDrive tree is created or locked, so the export is clean every time.

Usage:
    python build.py                # clean export -> <localappdata>\BMO_Build\dist\BMO\BMO.exe
    python build.py --installer    # also compile BMO_Setup.iss into installer\
    python build.py --onlycyber    # same, but compile with the OnlyCyber Setup compiler (ocscc)
    python build.py --reset-state  # re-arm the first-run welcome tour + default-PDF prompt

In PyCharm: run the "Clean Export" configuration (the Run button).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import subprocess
import sys
import time
from pathlib import Path

ROOT = os.path.dirname(os.path.abspath(__file__))
SPEC = "BMO.spec"

# Build outside OneDrive. %LOCALAPPDATA% is per-user, always writable, never synced.
BUILD_HOME = os.environ.get(
    "BMO_BUILD_HOME",
    os.path.join(os.environ["LOCALAPPDATA"], "BMO_Build"),
)
WORKPATH = os.path.join(BUILD_HOME, "build")
DISTPATH = os.path.join(BUILD_HOME, "dist")
EXE_OUT = os.path.join(DISTPATH, "BMO", "BMO.exe")

# Where to drop the compiled installer (single file -> fine to keep in OneDrive).
INSTALLER_OUT = os.path.join(ROOT, "installer")
ISCC_CANDIDATES = [
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    r"C:\Program Files\Inno Setup 6\ISCC.exe",
    os.path.join(os.environ["LOCALAPPDATA"], "Programs", "Inno Setup 6", "ISCC.exe"),
]
# OnlyCyber Setup reads the same .iss script. Set OCSCC to use a copy elsewhere.
OCSCC_CANDIDATES = [
    os.environ.get("OCSCC", ""),
    os.path.join(os.path.dirname(ROOT), "OnlyCyber App Installer", "bin", "ocscc.exe"),
]

# Per-user settings file (app/utils/paths.py: %AppData%\BMO\settings.json) and the
# first-run flags that gate the welcome tour and the "set as default PDF" prompt.
SETTINGS_FILE = os.path.join(
    os.environ.get("APPDATA", os.path.join(os.path.expanduser("~"), "AppData", "Roaming")),
    "BMO", "settings.json",
)
FIRST_RUN_KEYS = ("welcome_shown", "default_prompt_shown")


def _force_writable(func, path, _exc):
    """rmtree onexc handler: clear the read-only bit, then retry the op."""
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_tree(path: str, label: str) -> None:
    """Delete a directory tree, retrying past transient OneDrive/AV locks."""
    resolved = Path(path).resolve()
    allowed = {Path(BUILD_HOME).resolve() / name for name in ("build", "dist")}
    if resolved not in allowed or Path(BUILD_HOME).resolve() in (Path(ROOT).resolve(), Path(Path(ROOT).anchor)):
        raise ValueError(f"Refusing to remove unapproved build directory: {resolved}")
    if not os.path.isdir(path):
        return
    for attempt in range(1, 6):
        try:
            shutil.rmtree(path, onexc=_force_writable)
            print(f"  removed {label}")
            return
        except PermissionError:
            print(f"  {label} is locked (OneDrive sync or open file) "
                  f"-- retry {attempt}/5 ...")
            time.sleep(2)
    sys.exit(
        f"\nERROR: could not delete {label} after several tries.\n"
        f"       Pause OneDrive (taskbar -> OneDrive -> Pause syncing) or close\n"
        f"       any running BMO / Explorer window, then run Clean Export again."
    )


def check_running_app() -> None:
    """Never terminate a user's editing session to build a release."""
    result = subprocess.run(["tasklist", "/FI", "IMAGENAME eq BMO.exe", "/FO", "CSV", "/NH"],
                            capture_output=True, text=True, check=False)
    if '"BMO.exe"' in result.stdout:
        sys.exit("Close BMO normally before building so unsaved work is preserved.")


def find_iscc() -> str | None:
    for path in ISCC_CANDIDATES:
        if os.path.isfile(path):
            return path
    return None


def find_ocscc() -> str | None:
    for path in OCSCC_CANDIDATES:
        if path and os.path.isfile(path):
            return path
    return None


def build_installer(onlycyber: bool = False) -> None:
    if onlycyber:
        name, compiler = "OnlyCyber Setup", find_ocscc()
        missing = ("\nERROR: OnlyCyber Setup (ocscc.exe) not found. Set OCSCC to its path "
                   "or adjust OCSCC_CANDIDATES in build.py.")
    else:
        name, compiler = "Inno Setup", find_iscc()
        missing = ("\nERROR: Inno Setup (ISCC.exe) not found. Install Inno Setup 6 or "
                   "adjust ISCC_CANDIDATES in build.py.")
    if not compiler:
        sys.exit(missing)
    print(f">> Compiling installer with {name} ...")
    # Keep notices current even when packaging an already built executable.
    # Inno also includes the same notices at the installation root.
    shutil.copytree(Path(ROOT)/"licenses", Path(DISTPATH)/"BMO/_internal/licenses", dirs_exist_ok=True)
    os.makedirs(INSTALLER_OUT, exist_ok=True)
    # Feed the external dist path and output dir into the .iss via /D defines.
    # Both compilers take the same switches.
    result = subprocess.run([
        compiler,
        f"/DSourceDir={os.path.join(DISTPATH, 'BMO')}",
        f"/O{INSTALLER_OUT}",
        os.path.join(ROOT, "BMO_Setup.iss"),
    ])
    if result.returncode != 0:
        sys.exit(f"\nERROR: {name} failed (exit {result.returncode}).")
    print(f">> Installer written to {INSTALLER_OUT}")


def reset_first_run_state() -> None:
    """Re-arm the first-run prompts by clearing their flags in settings.json.

    Only the first-run keys are touched -- theme, zoom, recent files, etc. are
    preserved. Next launch shows the welcome tour and the default-PDF prompt.
    """
    if not os.path.isfile(SETTINGS_FILE):
        print(f">> No settings file at {SETTINGS_FILE}\n"
              f"   First-run state is already fresh -- nothing to reset.")
        return
    try:
        data = json.loads(open(SETTINGS_FILE, encoding="utf-8").read())
        if not isinstance(data, dict):
            raise ValueError("settings.json is not a JSON object")
    except (json.JSONDecodeError, OSError, ValueError) as exc:
        sys.exit(f"ERROR: could not read {SETTINGS_FILE}: {exc}")
    for key in FIRST_RUN_KEYS:
        data[key] = False
    try:
        with open(SETTINGS_FILE, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
    except OSError as exc:
        sys.exit(f"ERROR: could not write {SETTINGS_FILE}: {exc}")
    print(">> First-run state reset. The welcome tour and the 'set as default PDF'\n"
          "   prompt will appear again on the next launch.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Clean export of BMO.")
    parser.add_argument("--installer", action="store_true",
                        help="also compile BMO_Setup.iss after building")
    parser.add_argument("--onlycyber", action="store_true",
                        help="compile the installer with OnlyCyber Setup (ocscc) instead "
                             "of Inno Setup; implies --installer")
    parser.add_argument("--reset-state", action="store_true",
                        help="re-arm the first-run welcome tour + default-PDF "
                             "prompt (no build); leaves other settings intact")
    args = parser.parse_args()

    if args.reset_state:
        reset_first_run_state()
        return

    os.chdir(ROOT)
    print(f">> Clean Export -> {BUILD_HOME}")
    check_running_app()
    from scripts.release_manifest import build as prepare_source
    print(f">> Source and dependency inventory: {prepare_source(Path(BUILD_HOME)/'release')}")

    # Wipe the external build/dist (the real output) ...
    remove_tree(WORKPATH, "build (work)")
    remove_tree(DISTPATH, "dist")
    print(">> Running PyInstaller (--clean --noconfirm) ...")
    import PyInstaller.__main__
    PyInstaller.__main__.run([
        SPEC, "--clean", "--noconfirm",
        "--workpath", WORKPATH,
        "--distpath", DISTPATH,
    ])

    if not os.path.isfile(EXE_OUT):
        sys.exit("\nERROR: build finished but BMO.exe was not produced.")
    from scripts.verify_build import verify
    from scripts.check_packaged_runtime import check
    verify(Path(DISTPATH)/"BMO", Path(WORKPATH)/"BMO")
    check(EXE_OUT, Path(BUILD_HOME)/"validation"/"packaged-runtime.json")
    print(f"\n>> Clean Export complete:\n   {EXE_OUT}")

    if args.installer or args.onlycyber:
        build_installer(onlycyber=args.onlycyber)


if __name__ == "__main__":
    main()
