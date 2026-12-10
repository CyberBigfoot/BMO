"""Convert / export — render pages to images or extract text/markdown."""
from __future__ import annotations

from pathlib import Path

import fitz

from app.state.document_state import DocumentState

RASTER_FORMATS = {"png": "PNG", "jpg": "JPEG", "jpeg": "JPEG", "tiff": "TIFF"}


def export_images(state: DocumentState, indices: list[int], out_dir: str | Path,
                  fmt: str = "png", dpi: int = 150) -> list[Path]:
    base = state.path.stem if state.path else "document"
    return export_images_doc(state.doc, base, indices, out_dir, fmt, dpi)


def export_images_doc(doc: fitz.Document, base: str, indices: list[int],
                      out_dir: str | Path, fmt: str = "png", dpi: int = 150,
                      progress=None) -> list[Path]:
    """Render pages of *doc* to image files.

    Takes a plain document plus the output base name so it can run on a
    background worker's private copy. ``progress(done, total)`` may return
    ``True`` to cancel.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fmt = fmt.lower()
    zoom = dpi / 72.0
    matrix = fitz.Matrix(zoom, zoom)
    written: list[Path] = []
    total = len(indices)
    for n, i in enumerate(indices):
        page = doc[i]
        if fmt == "svg":
            target = out_dir / f"{base}_p{i + 1}.svg"
            target.write_text(page.get_svg_image(matrix=matrix), encoding="utf-8")
            written.append(target)
        else:
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            target = out_dir / f"{base}_p{i + 1}.{fmt}"
            if fmt == "png":
                pix.save(str(target))
            else:
                from PIL import Image
                img = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
                img.save(str(target), RASTER_FORMATS.get(fmt, "PNG"))
            written.append(target)
        if progress is not None and progress(n + 1, total):
            break
    return written


def docx_available() -> bool:
    try:
        import pdf2docx  # noqa: F401
        return True
    except ImportError:
        return False


def export_docx(state: DocumentState, out_path: str | Path) -> Path:
    """Convert the open document to Word (layout-preserving, via pdf2docx).

    Works from a snapshot of the *current* in-memory document, so unsaved
    edits are included.
    """
    return export_docx_bytes(state.doc.tobytes(), out_path)


def export_docx_bytes(data: bytes, out_path: str | Path) -> Path:
    """Word export from raw PDF bytes, so it can run on a background job.

    pdf2docx only reads from a path, so this round-trips through a temp file
    either way — taking bytes rather than a ``DocumentState`` costs nothing and
    keeps the worker away from the live document.
    """
    import os
    import tempfile

    from pdf2docx import Converter

    out_path = Path(out_path)
    fd, tmp_name = tempfile.mkstemp(suffix=".pdf")
    os.close(fd)                     # mkstemp leaves the fd open (locks on Windows)
    tmp = Path(tmp_name)
    try:
        tmp.write_bytes(data)
        converter = Converter(str(tmp))
        try:
            converter.convert(str(out_path))
        finally:
            converter.close()
    finally:
        tmp.unlink(missing_ok=True)
    return out_path


def export_text(state: DocumentState, out_path: str | Path,
                indices: list[int] | None = None) -> Path:
    out_path = Path(out_path)
    idxs = indices if indices is not None else range(state.page_count)
    chunks = [state.doc[i].get_text("text") for i in idxs]
    out_path.write_text("\f\n".join(chunks), encoding="utf-8")
    return out_path


def export_markdown(state: DocumentState, out_path: str | Path,
                    indices: list[int] | None = None) -> Path:
    out_path = Path(out_path)
    idxs = list(indices if indices is not None else range(state.page_count))
    title = state.display_name
    lines = [f"# {title}", ""]
    for i in idxs:
        lines.append(f"## Page {i + 1}")
        lines.append("")
        text = state.doc[i].get_text("text").strip()
        lines.append(text if text else "*(no extractable text)*")
        lines.append("")
    out_path.write_text("\n".join(lines), encoding="utf-8")
    return out_path
