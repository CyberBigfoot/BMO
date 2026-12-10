"""BMO — application entry point.

PDF arguments open directly in the editor or in an existing window in the
same desktop session. Starting BMO without files shows the splash and applies
the configured startup behavior.

``--merge <files…>`` is the second entry point: Explorer's "Merge into PDF with
BMO" right-click verb starts BMO this way with the whole selection, and the
Merge Files dialog opens instead of the main window. See
:mod:`app.utils.shell_merge`.
"""
from __future__ import annotations

import sys
from pathlib import Path

MERGE_FLAG = "--merge"


def _set_app_user_model_id() -> None:
    """Group the taskbar icon under BMO (Windows)."""
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("BMO.PDF.Suite.1")
    except Exception:
        pass


def _new_application():
    from PyQt6.QtCore import Qt
    from PyQt6.QtWidgets import QApplication

    # HiDPI: keep fractional scaling crisp (125%, 150%, …).
    try:
        QApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    except Exception:
        pass

    app = QApplication(sys.argv)
    app.setApplicationName("BMO")
    app.setApplicationDisplayName("BMO PDF Suite")
    app.setOrganizationName("BMO")

    return app


def _bootstrap():
    """Configure the editor or standalone merge dialog after any fast handoff."""
    from PyQt6.QtGui import QFont, QFontDatabase, QIcon
    from PyQt6.QtWidgets import QApplication

    app = QApplication.instance() or _new_application()
    # PyQt6 aborts the process on an exception that escapes a slot; report
    # it and keep the open documents instead.
    from app.utils import crash_handler
    crash_handler.install()

    from app.utils.paths import asset_path
    icon_file = asset_path("bmo_icon.ico")
    if icon_file.exists():
        app.setWindowIcon(QIcon(str(icon_file)))
    _set_app_user_model_id()

    # Point the (built-in) OCR engine at our bundled language data so OCR works
    # out of the box. Only set it if present and the user hasn't overridden it.
    import os
    tessdata = asset_path("tessdata")
    if (tessdata / "eng.traineddata").exists() and not os.environ.get("TESSDATA_PREFIX"):
        os.environ["TESSDATA_PREFIX"] = str(tessdata)

    # Bundled fonts (Inter / JetBrains Mono) if present.
    fonts_dir = asset_path("fonts")
    if fonts_dir.exists():
        for font_file in fonts_dir.glob("*.ttf"):
            QFontDatabase.addApplicationFont(str(font_file))
    if "Inter" in QFontDatabase.families():
        app.setFont(QFont("Inter", 10))

    from app.state.settings import get_settings
    from app.ui import theme as theme_mod
    settings = get_settings()
    theme_name = settings.get("theme", "dark")
    theme_mod.apply_theme(app, theme_name, settings.get("ui_scale", 100))
    return app, settings, theme_name


def _editor_window(server):
    from PyQt6.QtCore import Qt
    from app.main_window import MainWindow
    from app.utils import crash_handler

    window = MainWindow()
    # Release the editor and its native widgets while QApplication is alive.
    window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    server.open_requested.connect(window.open_from_shell)
    crash_handler.install(checkpoint=window._checkpoint_recovery, parent=lambda: window)
    return window


def merge_main(claim) -> int:
    """Run the Merge Files dialog for an Explorer "Merge into PDF" launch.

    *claim* is the :class:`~app.utils.merge_queue.MergeClaim` this process won.
    Draining it here rather than in ``main`` means the coalescing window runs
    concurrently with the (much slower) Qt import above, so waiting for
    stragglers is usually free.
    """
    app, _settings, _theme = _bootstrap()

    from PyQt6.QtWidgets import QMessageBox
    from app.ui.dialogs.merge_files_dialog import MergeFilesDialog

    paths = claim.collect()
    dialog = MergeFilesDialog(paths, standalone=True)
    if not dialog.exec() or dialog.result_path is None:
        return 0

    merged = dialog.result_path
    if not dialog.open_when_done:
        QMessageBox.information(app.activeWindow(), "Merge into PDF",
                                f"Saved:\n{merged}")
        return 0

    from app.utils.pdf_open import PdfOpenServer
    paths = [str(Path(merged).absolute())]
    server = PdfOpenServer.for_launch(app, paths)
    if server is None:
        return 0
    window = _editor_window(server)
    window.show()
    window.open_path(merged)
    try:
        return app.exec()
    finally:
        server.close()


def main() -> int:
    args = sys.argv[1:]
    if len(args) == 2 and args[0] == "--self-test":
        from app.runtime_check import run
        return run(args[1])
    if args and args[0] == MERGE_FLAG:
        # Explorer may start one BMO per selected file; only the process that
        # wins the claim shows a dialog. Done before Qt is imported so the
        # losers cost almost nothing.
        from app.utils.merge_queue import submit
        claim = submit(args[1:])
        if claim is None:
            return 0
        try:
            return merge_main(claim)
        finally:
            claim.release()

    from app.utils.pdf_open import PdfOpenServer
    from PyQt6.QtCore import QTimer

    paths = [str(Path(arg).absolute()) for arg in args if arg.lower().endswith(".pdf")]
    app = _new_application()
    server = PdfOpenServer.for_launch(app, paths)
    if server is None:
        return 0
    app, settings, theme_name = _bootstrap()

    window = _editor_window(server)

    def launch() -> None:
        window.show()
        if paths:
            for path in paths:
                window.open_path(path)
        else:
            behavior = settings.get("startup_behavior", "empty")
            last = settings.get("last_file", "")
            if behavior == "last_file" and last and Path(last).exists():
                window.open_path(last)
            elif behavior == "previous_session":
                session = settings.get("last_session", []) or []
                for path in session:
                    if Path(path).exists():
                        window.open_path(path)
            elif behavior == "file_picker":
                window.open_file_dialog()
        # Anything parked under %AppData%\BMO\recovery means the last session
        # ended abnormally — offer it back before the first-run prompts.
        QTimer.singleShot(300, window.offer_crash_recovery)
        # First-run experience: a quick welcome tour, then the offer to make
        # BMO the default PDF reader (Windows only).
        QTimer.singleShot(600, window.run_first_run_prompts)

    if paths:
        launch()
    else:
        from app.ui import theme as theme_mod
        from app.ui.splash import BmoSplash
        splash = BmoSplash(theme_mod.resolve_theme(theme_name))
        splash.show_then(launch, delay_ms=1500)

    try:
        return app.exec()
    finally:
        server.close()


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    sys.exit(main())
