"""Process boundary for trusted application jobs, never untrusted pickle files.

Qt bridge threads only move messages. Every background MuPDF document belongs
to a separate process, so rendering, search and document mutations cannot race
inside the same native engine. A stuck child can be stopped without killing UI.
"""
from __future__ import annotations

import multiprocessing as mp
import time

import cloudpickle


def _document_child(channel, stop, ready, work_bytes, source, password):
    if not ready.wait(10):
        return
    import fitz
    doc = None
    try:
        work = cloudpickle.loads(work_bytes)
        if isinstance(source, bytes):
            doc = fitz.open(stream=source, filetype="pdf")
        elif source is not None:
            doc = fitz.open(source)
        if doc is not None and doc.needs_pass and not doc.authenticate(password or ""):
            raise ValueError("The document password was not accepted.")

        def report(done, total=0, label=""):
            channel.send(("progress", (done, total, label)))
            return stop.is_set()

        # Process start-up and imports take seconds on Windows; the parent's
        # idle watchdog measures silence from here, once the work has begun.
        channel.send(("started", None))
        result = work(doc, report, stop.is_set)
        channel.send(("result", cloudpickle.dumps(result)))
    except BaseException as exc:
        channel.send(("error", f"{type(exc).__name__}: {exc}"))
    finally:
        if doc is not None:
            doc.close()
        channel.close()


def isolated_document(work, source=None, password=None, *, report=None,
                      cancelled=lambda: False, timeout=None, idle_timeout=None):
    """Execute trusted code in a child, with cooperative then forced cancel.

    There is no wall-clock limit by default: OCR of a long scan or a batch
    over a large folder legitimately runs for hours, and the old fixed
    15-minute ceiling failed those jobs outright. Cancel always works, and a
    worker that dies is detected immediately. *idle_timeout* fails a job that
    sends no progress for that many seconds; *timeout* caps the total time.
    """
    ctx = mp.get_context("spawn")
    parent, child = ctx.Pipe(duplex=False)
    stop = ctx.Event()
    ready = ctx.Event()
    from app.state.windows_job import ProcessGroup
    group = ProcessGroup()
    process = ctx.Process(target=_document_child,
                          args=(child, stop, ready, cloudpickle.dumps(work), source, password),
                          daemon=True)
    try:
        process.start()
        group.assign(process.pid)
        ready.set()
    except BaseException:
        if process.pid and process.is_alive():
            process.terminate()
            process.join(2)
        group.close()
        parent.close()
        child.close()
        raise
    child.close()
    started = time.monotonic()
    last_message = None        # set by the child's "started" message
    cancel_started = None
    try:
        while True:
            if cancelled():
                stop.set()
                cancel_started = cancel_started or time.monotonic()
            if parent.poll(0.05):
                try:
                    kind, payload = parent.recv()
                except EOFError as exc:
                    raise RuntimeError("PDF worker exited without a result.") from exc
                last_message = time.monotonic()
                if kind == "progress":
                    if report:
                        report(*payload)
                elif kind == "error":
                    raise RuntimeError(payload)
                elif kind == "result":
                    return cloudpickle.loads(payload)
            now = time.monotonic()
            if cancel_started and now - cancel_started > 2:
                raise InterruptedError("Operation cancelled.")
            if timeout is not None and now - started > timeout:
                raise TimeoutError("PDF operation exceeded its time limit.")
            if (idle_timeout is not None and last_message is not None
                    and now - last_message > idle_timeout):
                raise TimeoutError("PDF operation stopped responding.")
            if not process.is_alive() and not parent.poll():
                raise RuntimeError(f"PDF worker stopped unexpectedly ({process.exitcode}).")
    finally:
        stop.set()
        process.join(0.2)
        if process.is_alive():
            process.terminate()
            process.join(2)
        group.close()
        if process.is_alive():
            process.join(2)
        parent.close()
        if not process.is_alive():
            process.close()


def render_server(channel):
    import fitz
    doc = None
    try:
        while True:
            payload = channel.recv()
            if payload is None:
                return
            data, index, zoom, dpr, clip = payload
            try:
                if data is not None:
                    if doc is not None:
                        doc.close()
                    doc = fitz.open(stream=data, filetype="pdf")
                page = doc[index]
                region = fitz.Rect(clip) if clip else page.rect
                if region.width * region.height * (zoom * dpr) ** 2 > 20_000_000:
                    raise ValueError("Render region exceeds the pixel budget.")
                pix = page.get_pixmap(matrix=fitz.Matrix(zoom * dpr, zoom * dpr),
                                      clip=region if clip else None, alpha=False)
                channel.send((True, (pix.width, pix.height, pix.stride, pix.samples)))
            except Exception as exc:
                channel.send((False, str(exc)))
    except (EOFError, BrokenPipeError):
        pass
    finally:
        if doc is not None:
            doc.close()
        channel.close()
