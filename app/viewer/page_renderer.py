"""Background page rasteriser.

PyMuPDF is not thread-safe, so the worker never touches the document the UI
mutates: the canvas pushes a full byte snapshot whenever content changes (a
"generation" bump — the same snapshot the undo stack already takes) and the
worker process renders from its own private ``fitz.Document``. The Qt
thread only transports messages and creates detached QImages.

Requests are coalesced per page (a newer zoom replaces a queued older one) and
results come back to the GUI thread as ``QImage`` via a queued signal; the
canvas converts to ``QPixmap`` there, because pixmaps must only be created on
the GUI thread.
"""
from __future__ import annotations

import threading

import fitz
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter


def apply_reading_mode(img: QImage, mode: str) -> None:
    """Apply the night/sepia/contrast color filter to a rendered page image."""
    if mode == "night":
        img.invertPixels()
    elif mode == "sepia":
        painter = QPainter(img)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Multiply)
        painter.fillRect(img.rect(), QColor(244, 232, 200))
        painter.end()
    elif mode == "contrast":
        painter = QPainter(img)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Overlay)
        painter.fillRect(img.rect(), QColor(40, 40, 40))
        painter.end()


class PageRenderThread(QThread):
    # page index, zoom, dpr, reading mode, generation, image (null on failure),
    # clip (page-coordinate (x0, y0, x1, y1) tuple for tile renders, else None)
    image_ready = pyqtSignal(int, float, float, str, int, QImage, object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._stopping = False
        self._doc_bytes: bytes | None = None
        self._doc_gen = -1
        # page index -> (zoom, dpr, mode, generation, clip); insertion order =
        # FIFO, re-requesting a page replaces its queued parameters.
        self._pending: dict[int, tuple] = {}

    # ------------------------------------------------------------- requests
    def set_document(self, data: bytes | None, generation: int) -> None:
        """Swap the worker's private document snapshot; drops queued renders."""
        with self._lock:
            self._doc_bytes = data
            self._doc_gen = generation
            self._pending.clear()
        self._wake.set()

    def request(self, idx: int, zoom: float, dpr: float, mode: str,
                generation: int, clip: tuple | None = None) -> None:
        with self._lock:
            self._pending[idx] = (zoom, dpr, mode, generation, clip)
        self._wake.set()

    def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        self.wait(3000)

    # ----------------------------------------------------------------- loop
    def run(self) -> None:  # noqa: D401 - QThread entry point
        import multiprocessing as mp
        import time
        from app.state.process_worker import render_server
        ctx = mp.get_context("spawn")
        channel, child = ctx.Pipe()
        process = ctx.Process(target=render_server, args=(child,), daemon=True)
        process.start()
        child.close()
        sent_generation = -1
        try:
            while not self._stopping:
                self._wake.wait(0.1)
                with self._lock:
                    if not self._pending:
                        self._wake.clear()
                        continue
                    idx = next(iter(self._pending))
                    zoom, dpr, mode, gen, clip = self._pending.pop(idx)
                    data = self._doc_bytes if gen != sent_generation else None
                    valid = gen == self._doc_gen and self._doc_bytes is not None
                if not valid:
                    continue
                img = QImage()
                try:
                    channel.send((data, idx, zoom, dpr, clip))
                    started = time.monotonic()
                    while not channel.poll(0.05):
                        if self._stopping:
                            return
                        if not process.is_alive() or time.monotonic() - started > 30:
                            raise RuntimeError("Render worker did not respond")
                    ok, payload = channel.recv()
                    if ok:
                        sent_generation = gen
                        width, height, stride, samples = payload
                        img = QImage(samples, width, height, stride,
                                     QImage.Format.Format_RGB888).copy()
                        if mode != "normal":
                            apply_reading_mode(img, mode)
                except (EOFError, BrokenPipeError, OSError, RuntimeError):
                    self.image_ready.emit(idx, zoom, dpr, mode, gen, img, clip)
                    return
                self.image_ready.emit(idx, zoom, dpr, mode, gen, img, clip)
        finally:
            if process.is_alive():
                try:
                    channel.send(None)
                except (BrokenPipeError, OSError):
                    pass
                process.join(0.2)
            if process.is_alive():
                process.terminate()
                process.join(2)
            channel.close()
            process.close()
