"""Transactional editing of existing PDF text and independent raster images.

Coordinates are unrotated page coordinates. Work is performed on a clone, so a
refused edit never changes the source. Text editing lives in
:mod:`app.editor.paragraphs` and :mod:`app.editor.paragraph_editor`.
"""
from __future__ import annotations

import fitz

from app.editor.paragraph_editor import checked_rect as _rect, replace_text  # noqa: F401
from app.editor.paragraphs import NoTextHere, TextBlock, TextRun, text_at, text_blocks  # noqa: F401


def image_at(page: fitz.Page, point) -> dict:
    for info in reversed(page.get_image_info(xrefs=True)):
        if fitz.Rect(info["bbox"]).contains(point):
            if not info["xref"]:
                raise ValueError("Inline images cannot yet be edited independently.")
            return info
    raise ValueError("No raster image at this location. Vector artwork is not a raster image.")


def move_image(data: bytes, page_index: int, image: dict, dx: float, dy: float) -> bytes:
    with fitz.open(stream=data, filetype="pdf") as doc:
        original = fitz.Rect(image["bbox"])
        bounds = doc[page_index].rect * doc[page_index].derotation_matrix
        dx = max(bounds.x0-original.x0, min(dx, bounds.x1-original.x1))
        dy = max(bounds.y0-original.y0, min(dy, bounds.y1-original.y1))
    return transform_image(data, page_index, image, original + (dx, dy, dx, dy))


def transform_image(data: bytes, page_index: int, image: dict, target) -> bytes:
    """Translate an isolated image placement, retaining its pixels and transform.

    insert_image creates one q/cm/Do/Q stream per placement. Editing that
    placement instead of the shared image resource preserves other copies,
    alpha masks, rotation, and tagged-document structure.
    """
    import re
    number = rb"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?"
    pattern = rb"\s*q\s+(" + rb"\s+".join([number]*6) + rb")\s+cm\s+/([^\s/]+)\s+Do\s+Q\s*"
    with fitz.open(stream=data, filetype="pdf") as doc:
        page = doc[page_index]
        original = fitz.Rect(image["bbox"])
        target = _rect(target, page)
        resources = {item[7]: item[0] for item in page.get_images(full=True)}
        for stream in reversed(page.get_contents()):
            match = re.fullmatch(pattern, doc.xref_stream(stream))
            if not match or resources.get(match[2].decode("ascii")) != image["xref"]:
                continue
            matrix = fitz.Matrix(*map(float, match[1].split()))
            box = fitz.Rect(0, 0, 1, 1) * matrix * page.transformation_matrix
            if max(abs(a-b) for a,b in zip(box, original)) > .1:
                continue
            sx, sy = target.width/original.width, target.height/original.height
            change = fitz.Matrix(sx, 0, 0, sy, target.x0-original.x0*sx, target.y0-original.y0*sy)
            matrix = matrix * page.transformation_matrix * change * ~page.transformation_matrix
            contents = b"q\n" + " ".join(f"{v:.8g}" for v in matrix).encode("ascii") + b" cm\n/" + match[2] + b" Do\nQ\n"
            doc.update_stream(stream, contents)
            return doc.tobytes(garbage=4, deflate=True)
    # The existing editor handles independent images in compound streams.
    return replace_image(data, page_index, image["xref"], target)


def replace_image(data: bytes, page_index: int, xref: int, rect, replacement: bytes | None = None,
                  rotation: int = 0) -> bytes:
    with fitz.open(stream=data, filetype="pdf") as doc:
        page = doc[page_index]
        if doc.xref_get_key(doc.pdf_catalog(), "StructTreeRoot")[0] != "null":
            raise ValueError("Image editing currently supports untagged PDFs; changing this image could invalidate its structure references.")
        target = _rect(rect, page)
        uses = [(p.number, item) for p in doc for item in p.get_image_info(xrefs=True)
                if item["xref"] == xref]
        if len(uses) != 1 or uses[0][0] != page_index:
            raise ValueError("This image resource is shared. Independent editing is unavailable to avoid changing other placements.")
        if replacement is None:
            pix = fitz.Pixmap(doc, xref)
            smask = doc.extract_image(xref).get("smask", 0)
            if smask:
                pix = fitz.Pixmap(pix, fitz.Pixmap(doc, smask))
            replacement = pix.tobytes("png")
        if rotation not in (0, 90, 180, 270):
            raise ValueError("Image rotation must be 0, 90, 180 or 270 degrees.")
        from app.tools.image_content import strip_images
        strip_images(doc, xrefs={xref})
        page.insert_image(target, stream=replacement, rotate=rotation, keep_proportion=True)
        return doc.tobytes(garbage=4, deflate=True)
