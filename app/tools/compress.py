"""Optimize / compress — shrink the document by recompressing streams, fonts
and images and dropping redundant objects."""
from __future__ import annotations

import fitz
import io
from PIL import Image

PRESETS = {"Lossless": (None, None), "Print — 300 DPI": (300, 90),
           "Balanced — 150 DPI": (150, 82), "Small file — 96 DPI": (96, 65)}

from app.state.document_state import DocumentState


def optimize_preview(state: DocumentState) -> tuple[int, int, bytes]:
    """Produce optimized bytes without applying them.

    Returns ``(original_size, optimized_size, data)`` so the UI can show a
    before/after comparison before the user commits.
    """
    if state.path and state.path.exists() and not state.is_modified:
        original = state.path.stat().st_size
    else:
        original = len(state.snapshot() or b"")
    return optimize_doc(state.doc, original)


def optimize_doc(doc: fitz.Document, original: int | None = None, *, preset="Lossless", progress=None) -> tuple[int, int, bytes]:
    """Optimize a plain document, for use on a background job's private copy.

    ``original`` lets the caller report the on-disk size rather than the
    in-memory one; omit it to measure the document as given.
    """
    if original is None:
        original = len(doc.tobytes())
    if preset not in PRESETS:
        raise ValueError("Unknown image optimization preset.")
    dpi, quality = PRESETS[preset]
    with fitz.open(stream=doc.tobytes(), filetype="pdf") as copy:
        if dpi:
            uses = {}
            for page in copy:
                for info in page.get_image_info(xrefs=True):
                    if info["xref"]:
                        uses.setdefault(info["xref"], []).append((page.number, fitz.Rect(info["bbox"])))
            for done, (xref, placements) in enumerate(uses.items()):
                if progress and progress(done, len(uses), "Optimizing images"):
                    raise InterruptedError("Optimization cancelled")
                info = copy.extract_image(xref)
                # Keep stencil/soft-mask images exact: replacing them could damage transparency.
                if info.get("smask") or info.get("bpc", 8) != 8 or info.get("colorspace") not in (1, 3):
                    continue
                width = max(1, round(max(r.width for _, r in placements)*dpi/72))
                height = max(1, round(max(r.height for _, r in placements)*dpi/72))
                with Image.open(io.BytesIO(info["image"])) as image:
                    if image.width*image.height > 80_000_000:
                        raise ValueError("An image exceeds the 80-megapixel optimization limit.")
                    image.thumbnail((width, height), Image.Resampling.LANCZOS)
                    if image.mode not in ("RGB", "L"):
                        image = image.convert("RGB")
                    buffer = io.BytesIO()
                    image.save(buffer, "JPEG", quality=quality, optimize=True)
                    if len(buffer.getvalue()) < len(info["image"]):
                        copy[placements[0][0]].replace_image(xref, stream=buffer.getvalue())
        data = copy.tobytes(garbage=4, deflate=True, deflate_images=True, deflate_fonts=True)
    return original, len(data), data


def apply_optimized(state: DocumentState, data: bytes) -> None:
    state.begin_edit()
    state.swap_doc_bytes(data)
    state.mark_modified()
