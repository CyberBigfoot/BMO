"""Small, memory-only recent-PDF previews rendered in an isolated process."""
from pathlib import Path
from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from app.state.document_job import DocumentJob


def render_previews(paths):
    """Return a trusted worker callable; never open MuPDF documents in Qt threads."""
    def work(_doc, report, cancelled):
        import fitz
        result = {}
        for path in paths[:20]:
            if cancelled():
                break
            try:
                file = Path(path)
                if not file.is_file() or file.stat().st_size > 32*1024*1024:
                    continue
                with fitz.open(file) as doc:
                    if doc.needs_pass or not len(doc):
                        continue
                    page = doc[0]
                    if page.rect.is_empty:
                        continue
                    scale = min(76/page.rect.width, 100/page.rect.height)
                    result[path] = page.get_pixmap(matrix=fitz.Matrix(scale,scale), alpha=False).tobytes("png")
            except Exception:
                continue  # A missing/unsupported file still has an ordinary file icon.
        return result
    return work


class HomePreviews(QObject):
    ready = pyqtSignal(str, bytes)

    def __init__(self, parent):
        super().__init__(parent)
        self.cache = {}
        self.pending = []
        self.attempted = set()
        self.job = None
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._start)
        self.deadline = QTimer(self)
        self.deadline.setSingleShot(True)
        self.deadline.timeout.connect(self._cancel)

    def request(self, entries):
        paths = [str(e["path"]) for e in entries if not e.get("encrypted")][:20]
        for path in paths:
            if path in self.cache:
                self.ready.emit(path, self.cache[path])
        self.pending = [p for p in paths if p not in self.attempted]
        if not self.job and self.pending:
            self.timer.start(250)

    def invalidate(self, path):
        self.cache.pop(str(path), None)
        self.attempted.discard(str(path))

    def _start(self):
        if self.job or not self.pending:
            return
        paths, self.pending = self.pending, []
        self.attempted.update(paths)
        job = DocumentJob(0, None, None, render_previews(paths), parent=self)
        self.job = job
        job.completed.connect(self._received)
        job.finished.connect(self._finished)
        self.deadline.start(15000)
        job.start()

    def _received(self, _revision, result):
        if result.ok and not result.cancelled and isinstance(result.payload, dict):
            self.cache.update(result.payload)
            while len(self.cache) > 40:
                self.cache.pop(next(iter(self.cache)))
            for path, png in result.payload.items():
                self.ready.emit(path, png)

    def _finished(self):
        self.deadline.stop()
        job, self.job = self.job, None
        if job:
            job.deleteLater()
        if self.pending:
            self.timer.start(250)

    def _cancel(self):
        if self.job:
            self.job.cancel()

    def shutdown(self):
        self.timer.stop()
        self.deadline.stop()
        self.pending = []
        if self.job:
            self.job.cancel()
            self.job.wait(5000)
            if self.job.isRunning():
                self.job.wait()  # The existing process bridge forcibly cancels its child.

