"""Assemble and review a submission packet without modifying the source files."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
from html import escape
from pathlib import Path
import tempfile

import fitz

from app.tools import merge_files, ocr
from app.utils.plain_errors import plain


@dataclass(frozen=True)
class PacketPage:
    source: int
    number: int
    warning: str


@dataclass
class Packet:
    data: bytes
    names: list[str]
    pages: list[PacketPage]
    notes: list[str]


def prepare(_doc, report, cancelled, *, paths, recognize=False):
    pages, names, notes = [], [], []
    fingerprints = {}
    with tempfile.TemporaryDirectory(prefix="bmo-packet-") as temp, fitz.open() as result:
        for index, value in enumerate(paths):
            path = Path(value)
            kind = merge_files.kind_of(path)
            if not kind:
                raise ValueError(f"Unsupported file: {path.name}")
            report(index, len(paths), f"Reading {path.name}")
            try:
                piece, engine = merge_files.open_merge_source(path, kind, Path(temp), index, "auto")
                with piece:
                    if not piece.page_count:
                        raise ValueError("The document has no pages.")
                    if not piece.permissions & fitz.PDF_PERM_COPY:
                        raise PermissionError("This PDF restricts copying.")
                    if piece.metadata.get("encryption"):
                        notes.append(f"{path.name} is encrypted. The new packet will be unencrypted.")
                    if engine == "builtin":
                        notes.append(f"{path.name} used the built-in Word converter. Review its approximate layout.")
                    for page in piece:
                        if cancelled():
                            raise InterruptedError("Packet cancelled.")
                        if any(w.is_signed for w in page.widgets() or []
                               if w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE):
                            notes.append(f"The signature on {path.name}, page {page.number + 1}, certifies only the original.")
                        scale = 192 / max(page.rect.width, page.rect.height, 1)
                        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csGRAY)
                        pixels = pix.samples
                        key = (tuple(page.rect), sha256(pixels).digest())
                        warning = ""
                        if min(pixels, default=255) >= 250:
                            warning = "Possibly blank"
                        elif key in fingerprints:
                            warning = "Looks like " + fingerprints[key]
                        fingerprints.setdefault(key, f"{path.name}, page {page.number + 1}")
                        pages.append(PacketPage(index, page.number, warning))
                    result.insert_pdf(piece)
                    names.append(path.stem)
            except InterruptedError:
                raise
            except Exception as exc:
                raise ValueError(f"{path.name}: {plain(exc, 'Build a Packet')}") from exc
        if not pages:
            raise ValueError("Add a PDF, Word document or picture.")
        if recognize:
            data, _ = ocr.ocr_to_bytes(result, skip_text_pages=True,
                                        progress=lambda n, total: report(n, total, "Recognizing scanned pages"))
            if data is None:
                raise InterruptedError("Packet cancelled.")
        else:
            data = result.tobytes(garbage=3, deflate=True)
        return Packet(data, names, pages, notes)


def assemble(doc, report, cancelled, *, pages, names, order, title):
    if not order or len(order) != len(set(order)) or any(i not in range(len(doc)) for i in order):
        raise ValueError("Choose at least one page, with each page listed once.")
    sections = []
    previous = None
    for number, index in enumerate(order):
        source = pages[index].source
        if source != previous:
            sections.append((names[source], number))
        previous = source
    if order != list(range(len(doc))):
        doc.select(order)
    per_page = 28
    count = (len(sections) + per_page - 1) // per_page
    with fitz.open() as contents:
        for start in range(0, len(sections), per_page):
            report(start, len(sections), "Creating linked contents")
            if cancelled():
                raise InterruptedError("Packet cancelled.")
            page = contents.new_page(width=612, height=792)
            heading = escape(title or "Document packet")
            page.insert_htmlbox(fitz.Rect(44, 36, 568, 85), f"<h2>{heading}</h2>")
            page.insert_text((46, 102), "Contents", fontsize=14)
            for row, (label, number) in enumerate(sections[start:start + per_page]):
                y = 118 + row * 22
                page.insert_htmlbox(fitz.Rect(46, y, 508, y+21), escape(label))
                page.insert_text((527, y+15), str(count+number+1), fontsize=11)
        contents.subset_fonts()
        doc.insert_pdf(contents, start_at=0)
    for i, (_, number) in enumerate(sections):
        y = 118 + i % per_page * 22
        doc[i // per_page].insert_link({"kind": fitz.LINK_GOTO, "from": fitz.Rect(44, y, 568, y+21),
                                       "page": count + number, "to": fitz.Point(0, 0)})
    doc.set_toc([[1, "Contents", 1]] + [[1, label, count+n+1] for label, n in sections])
    doc.set_metadata({"title": title or "Document packet"})
    return doc.tobytes(garbage=3, deflate=True)
