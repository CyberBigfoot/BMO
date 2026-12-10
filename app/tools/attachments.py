"""Embedded file attachments and embedded-image extraction.

PDFs can carry arbitrary files (the *embedded files* / attachments feature) and
they contain raster images as XObjects. This module exposes both: managing the
attachment list, and pulling every embedded image out to disk in its original
encoding (no re-rendering, so quality is preserved).
"""
from __future__ import annotations

from pathlib import Path

from app.state.document_state import DocumentState


# ----------------------------------------------------------------- attachments
def list_attachments(state: DocumentState) -> list[dict]:
    """Return one entry per embedded file: ``name``, ``filename``, ``desc``,
    ``size`` (uncompressed bytes)."""
    out: list[dict] = []
    for name in state.doc.embfile_names():
        try:
            info = state.doc.embfile_info(name)
        except Exception:
            info = {}
        out.append({
            "name": name,
            "filename": info.get("filename", name),
            "desc": info.get("desc", ""),
            "size": int(info.get("size", info.get("length", 0)) or 0),
        })
    return out


def add_attachment(state: DocumentState, file_path: str | Path, desc: str = "") -> str:
    """Embed *file_path* into the document; undoable. Returns the entry name
    actually used (de-duplicated if a clash occurs)."""
    file_path = Path(file_path)
    data = file_path.read_bytes()
    existing = set(state.doc.embfile_names())
    name = file_path.name
    i = 2
    while name in existing:
        name = f"{file_path.stem} ({i}){file_path.suffix}"
        i += 1
    state.begin_edit()
    state.doc.embfile_add(name, data, filename=file_path.name, desc=desc)
    state.mark_modified()
    return name


def extract_attachment(state: DocumentState, name: str, out_path: str | Path) -> Path:
    """Write an embedded file out to *out_path*."""
    out_path = Path(out_path)
    out_path.write_bytes(state.doc.embfile_get(name))
    return out_path


def delete_attachment(state: DocumentState, name: str) -> None:
    """Remove an embedded file; undoable."""
    state.begin_edit()
    state.doc.embfile_del(name)
    state.mark_modified()


# --------------------------------------------------------------- image extract
def extract_images(state: DocumentState, out_dir: str | Path,
                   indices: list[int] | None = None) -> list[Path]:
    """Save every embedded raster image to *out_dir* in its native format.

    Each unique image (by xref) is written once even if it appears on multiple
    pages. Returns the list of files written.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    base = state.path.stem if state.path else "document"
    idxs = list(indices) if indices is not None else list(range(state.page_count))
    seen: set[int] = set()
    written: list[Path] = []
    for i in idxs:
        for img in state.doc.get_page_images(i, full=True):
            xref = img[0]
            if xref in seen:
                continue
            seen.add(xref)
            try:
                extracted = state.doc.extract_image(xref)
            except Exception:
                continue
            if not extracted or not extracted.get("image"):
                continue
            ext = extracted.get("ext", "png")
            target = out_dir / f"{base}_img{len(written) + 1:03d}.{ext}"
            target.write_bytes(extracted["image"])
            written.append(target)
    return written
