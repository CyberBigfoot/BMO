"""File-manager handoff, initial page layout and the Word export command."""
import os
from pathlib import Path
import subprocess
import sys
import time

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFileDialog, QMessageBox

from app.utils.pdf_open import PdfOpenServer
from test_window_layout_state import qt_app, window


def wait_until(app, predicate, timeout=30):
    end = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < end, "Timed out waiting for the editor"
        app.processEvents()
        time.sleep(0.01)


def test_direct_launch_displays_pdf_without_splash_and_exits_cleanly(make_pdf, tmp_path):
    script = """
import sys
from pathlib import Path
from PyQt6.QtCore import QTimer
from PyQt6.QtWidgets import QApplication
import main
from app.ui.splash import BmoSplash

def unexpected_splash(*args, **kwargs):
    raise AssertionError("A file-manager launch should skip the splash")

BmoSplash.show_then = unexpected_splash
create_editor = main._editor_window
def observe(server):
    window = create_editor(server)
    window.run_first_run_prompts = lambda: None
    timer = QTimer(window)
    def close_after_render():
        canvas = window.current_canvas()
        if canvas and canvas.state.path == Path(sys.argv[1]):
            first = canvas._slots.get(0)
            if first and first.pix_item is not None:
                timer.stop()
                window.close()
    timer.timeout.connect(close_after_render)
    timer.start(25)
    QTimer.singleShot(20000, lambda: QApplication.instance().exit(1))
    return window
main._editor_window = observe
sys.exit(main.main())
"""
    env = os.environ.copy()
    for key in ("APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR"):
        env[key] = str(tmp_path)
    env["QT_QPA_PLATFORM"] = "offscreen"
    subprocess.run([sys.executable, "-c", script, str(make_pdf())], env=env,
                   cwd=Path(__file__).resolve().parents[1], timeout=40, check=True)


def test_shell_open_uses_running_editor(qt_app, window, make_pdf, tmp_path, monkeypatch):
    for key in ("APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_RUNTIME_DIR"):
        monkeypatch.setenv(key, str(tmp_path))
    win, _ = window({"check_for_updates": False})
    server = PdfOpenServer(win)
    assert server.listen()
    server.open_requested.connect(win.open_from_shell)
    first = make_pdf(name="résumé with spaces.PDF")
    second = make_pdf(name="report.pdf")
    modal = QMessageBox(win)
    modal.setText("Waiting for user input")
    modal.setWindowModality(Qt.WindowModality.ApplicationModal)
    modal.show()
    qt_app.processEvents()
    assert qt_app.activeModalWidget() is modal
    script = Path(__file__).resolve().parents[1] / "main.py"
    child = subprocess.Popen([sys.executable, str(script), str(first), str(second), str(first)],
                             cwd=tmp_path, env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    try:
        wait_until(qt_app, lambda: child.poll() is not None)
        assert child.returncode == 0
        assert win.tabs.count() == 0
        modal.close()
        wait_until(qt_app, lambda: win.tabs.count() == 2 and win.current_state().path == first)
        assert win.tabs.widget(1).state.path == second
        assert len(server.pending) == 0
    finally:
        modal.close()
        if child.poll() is None:
            child.kill()
            child.wait()
        server.close()
    assert not PdfOpenServer.forward([str(first)])


def test_initial_snapshot_and_layout_follow_page_edits(window, make_pdf):
    win, _ = window({"check_for_updates": False})
    path = make_pdf()
    assert win.open_path(path)
    state = win.current_state()
    canvas = win.current_canvas()
    assert state.snapshot() == path.read_bytes()
    width, height = canvas._page_size(0)
    canvas.set_zoom(1.5)
    assert canvas._slots[0].rect.width() == 1.5 * width
    state.begin_edit()
    state.doc[0].set_rotation(90)
    state.mark_modified()
    assert canvas._page_size(0) == (height, width)
    assert state.undo()
    assert canvas._page_size(0) == (width, height)
    state.mark_saved()


def test_convert_ribbon_exports_editable_word_text(qt_app, window, make_pdf, tmp_path, monkeypatch):
    from docx import Document

    win, _ = window({"check_for_updates": False})
    assert win.open_path(make_pdf())
    state = win.current_state()
    state.begin_edit()
    state.doc[0].insert_text((72, 220), "Unsaved edit for Word")
    state.mark_modified()
    target = tmp_path / "Editable report.docx"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(target), ""))
    errors = []
    monkeypatch.setattr(QMessageBox, "critical", lambda _, title, message: errors.append(message))
    action = next(a for a in win._document_actions if a.property("command_label") == "Export to Word")
    assert action.isEnabled() and "Convert" in action.property("command_path")
    action.trigger()
    wait_until(qt_app, lambda: not win._jobs)
    assert not errors
    text = "\n".join(p.text for p in Document(target).paragraphs)
    assert "Alpha bravo charlie" in text and "Unsaved edit for Word" in text
    assert state.undo()
    state.mark_saved()
