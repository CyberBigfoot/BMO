"""Watermark tool — text or image, visible or metadata-embedded (invisible)."""
from __future__ import annotations

import tempfile
import math
from pathlib import Path

import fitz
from PyQt6.QtGui import QColor

from app.state.document_state import DocumentState
from app.tools._util import make_font, rgb
from app.utils.plain_errors import plain


def add_text_watermark(
    state: DocumentState,
    text: str,
    *,
    fontsize: float = 54,
    color: QColor | tuple = (0.55, 0.6, 0.7),
    opacity: float = 0.25,
    rotation: float = 45,
    position: str = "center",       # center | tile | corner
    font: str = "Helvetica",
    invisible: bool = False,
) -> None:
    if not text.strip():
        raise ValueError("Enter the text for the watermark.")
    if invisible:
        # Embed in document keywords rather than drawing anything visible.
        state.begin_edit()
        meta = state.doc.metadata or {}
        kw = meta.get("keywords", "")
        meta["keywords"] = (kw + "; " if kw else "") + f"watermark:{text}"
        state.doc.set_metadata(meta)
        state.mark_modified()
        return

    fnt = make_font(font)
    col = rgb(color)
    state.begin_edit()
    for page in state.doc:
        rect = page.rect
        # Isolate the watermark from any transforms/clipping in existing content.
        page.wrap_contents()
        size = float(fontsize)
        width = fnt.text_length(text, fontsize=size)
        height = (fnt.ascender-fnt.descender) * size
        angle = math.radians(rotation)
        rw = abs(math.cos(angle))*width + abs(math.sin(angle))*height
        rh = abs(math.sin(angle))*width + abs(math.cos(angle))*height
        factor = min(1, max(1, rect.width-40)/max(1,rw), max(1,rect.height-40)/max(1,rh))
        size *= factor; width *= factor; height *= factor; rw *= factor; rh *= factor
        # TextWriter's direct crop-box translation differs on cropped pages.
        # An uncropped overlay page gives consistent geometry in every case.
        with fitz.open() as stamp:
            target = stamp.new_page(width=rect.width, height=rect.height)
            for box in _placements(position, rect, rw, rh):
                pivot = (box.tl + box.br) / 2
                tw = fitz.TextWriter(target.rect, color=col)
                tw.append(fitz.Point(pivot.x-width/2, pivot.y+(fnt.ascender+fnt.descender)*size/2),
                          text, font=fnt, fontsize=size)
                tw.write_text(target, opacity=max(0.02, min(opacity, 1.0)), overlay=True,
                              morph=(pivot, fitz.Matrix(1, 1).prerotate(rotation)))
            old_rotation = page.rotation
            page.set_rotation(0)
            try:
                page.show_pdf_page(page.rect, stamp, 0, rotate=old_rotation, overlay=True)
            finally:
                page.set_rotation(old_rotation)
    state.mark_modified()


def _placements(position: str, rect: fitz.Rect, width: float, height: float):
    """Yield boxes in displayed page coordinates, including the crop and rotation."""
    margin_x = min(20, (rect.width - width) / 2)
    margin_y = min(20, (rect.height - height) / 2)
    if position == "tile":
        y = rect.y0 + margin_y
        while y + height <= rect.y1 - margin_y + 0.01:
            x = rect.x0 + margin_x
            while x + width <= rect.x1 - margin_x + 0.01:
                yield fitz.Rect(x, y, x + width, y + height)
                x += width + 40
            y += height + 40
        return
    if position == "corner":
        x = rect.x1 - margin_x - width
        y = rect.y1 - margin_y - height
    else:
        x = rect.x0 + (rect.width - width) / 2
        y = rect.y0 + (rect.height - height) / 2
    yield fitz.Rect(x, y, x + width, y + height)


def add_image_watermark(
    state: DocumentState,
    image_path: str | Path,
    *,
    opacity: float = 0.3,
    scale: float = 0.5,
    position: str = "center",
) -> None:
    src = _prepare_image(image_path, opacity)
    try:
        pix = fitz.Pixmap(str(src))
        iw, ih = pix.width, pix.height
        state.begin_edit()
        for page in state.doc:
            rect = page.rect
            to_pdf = page.derotation_matrix
            w = rect.width * scale
            h = w * (ih / iw) if iw else rect.height * scale
            factor = min(1, max(1,rect.width-40)/w, max(1,rect.height-40)/h)
            w *= factor; h *= factor
            old_rotation = page.rotation
            page.set_rotation(0)
            try:
                for box in _placements(position, rect, w, h):
                    page.insert_image(box * to_pdf, filename=str(src), rotate=old_rotation,
                                      keep_proportion=True, overlay=True)
            finally:
                page.set_rotation(old_rotation)
        state.mark_modified()
    finally:
        try:
            if src != Path(image_path):
                src.unlink(missing_ok=True)
        except Exception:
            pass


def _prepare_image(image_path: str | Path, opacity: float) -> Path:
    """Return a path to an image with *opacity* baked into its alpha channel."""
    image_path = Path(image_path)
    if opacity >= 0.99:
        return image_path
    try:
        import os

        from PIL import Image
        im = Image.open(image_path).convert("RGBA")
        alpha = im.split()[3].point(lambda a: int(a * max(0.0, min(opacity, 1.0))))
        im.putalpha(alpha)
        fd, tmp_name = tempfile.mkstemp(suffix=".png")
        os.close(fd)     # mkstemp leaves the fd open, which locks the file on Windows
        tmp = Path(tmp_name)
        im.save(tmp)
        return tmp
    except Exception as exc:
        raise ValueError("Couldn't prepare the watermark picture. "
                         f"{plain(exc, 'Add watermark')}") from exc
