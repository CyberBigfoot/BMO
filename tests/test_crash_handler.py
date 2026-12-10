"""An exception escaping a Qt slot must not abort BMO.

PyQt6 calls qFatal() for unhandled slot exceptions under the default
``sys.excepthook``, which ends the process (0xC0000409 on Windows). The check
runs in a child process because the failure mode is the process dying.
"""
from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

SCRIPT = textwrap.dedent("""
    import sys
    sys.path.insert(0, sys.argv[1])
    from PyQt6.QtCore import QThread, QTimer
    from PyQt6.QtWidgets import QApplication
    from app.utils import crash_handler

    app = QApplication([])
    crash_handler.install(checkpoint=lambda: print("CHECKPOINT", flush=True))

    def failing_slot():
        raise PermissionError("simulated failure in a slot")

    class FailingThread(QThread):
        def run(self):
            raise RuntimeError("simulated failure in a worker thread")

    worker = FailingThread()
    QTimer.singleShot(0, failing_slot)
    QTimer.singleShot(50, worker.start)
    QTimer.singleShot(1500, lambda: (worker.wait(2000), print("SURVIVED", flush=True), app.quit()))
    sys.exit(app.exec())
""")


def test_unhandled_slot_and_thread_exceptions_keep_the_app_running(tmp_path):
    script = tmp_path / "crash_probe.py"
    script.write_text(SCRIPT, encoding="utf-8")
    env = dict(os.environ, QT_QPA_PLATFORM="offscreen", APPDATA=str(tmp_path))
    result = subprocess.run([sys.executable, str(script), str(ROOT)], env=env,
                            capture_output=True, text=True, timeout=120)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "SURVIVED" in result.stdout
    assert "CHECKPOINT" in result.stdout
    log = (tmp_path / "BMO" / "logs" / "crash.log").read_text(encoding="utf-8")
    assert "simulated failure in a slot" in log
    assert "simulated failure in a worker thread" in log
