"""Permanent redaction.

Redaction is a two-step process: mark (redaction annotations are added to the
page) then apply (the marked content is physically removed and the boxes are
burned in). Applying is irreversible — the UI warns before calling
:func:`apply_redactions`.
"""
from __future__ import annotations

import re

import fitz

from app.editor import annotation_tools as annot
from app.state.document_state import DocumentState
from app.tools import text_match


def mark_text(state: DocumentState, pattern: str, *, regex: bool = False,
              case_sensitive: bool = False) -> int:
    """Add redaction marks over every match of *pattern*. Returns match count.

    Built on :mod:`app.tools.text_match`, which locates each distinct token
    once. The previous implementation searched per *match* and added every hit
    each time, so repeated terms produced a quadratic number of stacked marks
    and an inflated count.
    """
    if not pattern:
        return 0
    # Compile regex up front so a bad pattern raises before we snapshot undo.
    needle: str | re.Pattern[str] = pattern
    if regex:
        needle = re.compile(pattern, 0 if case_sensitive else re.IGNORECASE)

    matches = text_match.find_in_document(
        state.doc, needle, case_sensitive=case_sensitive)
    return mark_matches(state, matches)


def mark_matches(state: DocumentState, matches) -> int:
    """Add redaction marks for pre-found matches, as one undoable operation.

    Unlocatable matches (``rect is None``) are skipped here and must be
    surfaced to the user by the caller — they are text that matched but cannot
    be covered, so treating them as redacted would be a false assurance.
    """
    by_page: dict[int, list] = {}
    for match in matches:
        if match.rect is not None:
            by_page.setdefault(match.page, []).append(match.rect)
    if not by_page:
        return 0

    count = 0
    state.begin_edit()
    for page_number, rects in by_page.items():
        page = state.doc[page_number]
        seen: set[tuple[int, int, int, int]] = set()
        for rect in rects:
            # Identical rects would stack invisible duplicate annots.
            key = (round(rect.x0), round(rect.y0), round(rect.x1), round(rect.y1))
            if key in seen:
                continue
            seen.add(key)
            annot.add_redaction(page, rect)
            count += 1
    if count:
        state.mark_modified()
    return count


def count_pending(state: DocumentState) -> int:
    total = 0
    for page in state.doc:
        for _ in page.annots(types=(fitz.PDF_ANNOT_REDACT,)):
            total += 1
    return total


def _preserve_crossing_artwork(page, areas):
    """Keep the appearance of partially intersecting vector paths securely.

    MuPDF can remove whole paths, but cannot cut a sensitive portion out of
    their underlying geometry. An opaque, scrubbed rendering preserves their
    outside appearance while the intersecting source paths are removed. Other
    text remains searchable, and ordinary annotations remain interactive.
    """
    crossing = False
    for drawing in page.get_drawings():
        width = max(.5, float(drawing.get("width") or 0)/2)
        rect = fitz.Rect(drawing["rect"]) + (-width, -width, width, width)
        if any(rect.intersects(a) for a in areas) and not any(a.contains(rect) for a in areas):
            crossing = True
            break
    if not crossing:
        return
    rotation = page.rotation
    page.set_rotation(0)
    try:
        scale = min(300/72, (40_000_000/max(1,page.rect.get_area()))**.5)
        matrix = fitz.Matrix(scale, scale)
        pix = page.get_pixmap(matrix=matrix, colorspace=fitz.csRGB, alpha=False, annots=False)
        for area in areas:
            pixels = (area * matrix).irect & pix.irect
            if not pixels.is_empty:
                pix.set_rect(pixels, (255,255,255))
        page.insert_image(page.rect, pixmap=pix, overlay=True)
    finally:
        page.set_rotation(rotation)


REPLACEMENT = "[redacted]"
_MIN_TERM = 3


def redacted_terms(doc: fitz.Document) -> list[str]:
    """Text under the pending marks: each covered line and each whole area.

    Collected before applying, because afterwards the page no longer has it.
    These are the strings that must not survive elsewhere in the file.
    """
    terms: list[str] = []
    for page in doc:
        for mark in page.annots(types=(fitz.PDF_ANNOT_REDACT,)):
            text = page.get_textbox(mark.rect)
            lines = [" ".join(line.split()) for line in text.splitlines()]
            for candidate in [*lines, " ".join(" ".join(lines).split())]:
                if (len(candidate) >= _MIN_TERM and any(c.isalnum() for c in candidate)
                        and candidate not in terms):
                    terms.append(candidate)
    return terms


def _term_pattern(terms: list[str]) -> re.Pattern[str] | None:
    parts = []
    # Longest first, so a phrase is replaced before its own sub-terms.
    for term in sorted(set(terms), key=len, reverse=True):
        body = r"\s+".join(re.escape(token) for token in term.split())
        head = r"(?<!\w)" if term[0].isalnum() else ""
        tail = r"(?!\w)" if term[-1].isalnum() else ""
        parts.append(head + body + tail)
    return re.compile("|".join(parts), re.IGNORECASE) if parts else None


def _decoded(data: bytes) -> str:
    if data[:2] in (b"\xff\xfe", b"\xfe\xff") or data.count(b"\x00") > len(data) // 4:
        for codec in ("utf-16", "utf-16-le", "utf-16-be"):
            try:
                return data.decode(codec)
            except UnicodeDecodeError:
                continue
    return data.decode("utf-8", errors="ignore")


def scrub_hidden_copies(doc: fitz.Document, terms: list[str]) -> dict[str, int]:
    """Remove *terms* from places outside the page content.

    Redaction only removes what lies under the marks. The same text often
    survives in document metadata, bookmarks, comments on other pages, form
    values, attachments and tag text; a reader expects it gone from those too.
    Text replaced in place becomes ``[redacted]``; attachments that contain a
    term cannot be edited safely and are removed. Returns counts by location.
    """
    found = {"metadata": 0, "bookmarks": 0, "comments": 0, "form_fields": 0,
             "attachments": 0, "other": 0}
    pattern = _term_pattern(terms)
    if pattern is None:
        return found

    def scrub(value):
        return pattern.sub(REPLACEMENT, value) if isinstance(value, str) else value

    def hit(value) -> bool:
        return isinstance(value, str) and pattern.search(value) is not None

    for name in list(doc.embfile_names()):
        info = doc.embfile_info(name)
        if (hit(name) or hit(info.get("filename")) or hit(info.get("description"))
                or pattern.search(_decoded(doc.embfile_get(name)))):
            doc.embfile_del(name)
            found["attachments"] += 1

    for page in doc:
        for annotation in list(page.annots() or []):
            kind = annotation.type[0]
            if kind == fitz.PDF_ANNOT_REDACT:
                continue
            if kind == fitz.PDF_ANNOT_FILE_ATTACHMENT:
                try:
                    payload = _decoded(annotation.get_file())
                except Exception:
                    payload = ""
                if pattern.search(payload) or hit(annotation.info.get("content")):
                    page.delete_annot(annotation)
                    found["attachments"] += 1
                continue
            info = annotation.info
            changed = {key: scrub(info.get(key)) for key in ("content", "title", "subject")
                       if hit(info.get(key))}
            kind_rc, rich = doc.xref_get_key(annotation.xref, "RC")
            if changed or (kind_rc == "string" and hit(rich)):
                if changed:
                    annotation.set_info(**changed)
                if kind_rc != "null":
                    doc.xref_set_key(annotation.xref, "RC", "null")
                annotation.update()
                found["comments"] += 1
        for widget in list(page.widgets() or []):
            changed = False
            if hit(widget.field_value):
                widget.field_value = scrub(widget.field_value)
                changed = True
            if hit(widget.field_label):
                widget.field_label = scrub(widget.field_label)
                changed = True
            if changed:
                widget.update()
                found["form_fields"] += 1

    metadata = doc.metadata or {}
    editable = ("title", "author", "subject", "keywords", "creator", "producer")
    if any(hit(metadata.get(key)) for key in editable):
        doc.set_metadata({**metadata, **{key: scrub(metadata.get(key)) for key in editable
                                         if metadata.get(key)}})
        found["metadata"] += 1
    xmp = doc.get_xml_metadata() or ""
    if xmp:
        from html import escape
        xml_pattern = _term_pattern([escape(term, quote=False) for term in terms])
        cleaned = xml_pattern.sub(REPLACEMENT, pattern.sub(REPLACEMENT, xmp))
        if cleaned != xmp:
            doc.set_xml_metadata(cleaned)
            found["metadata"] += 1

    for item in doc.get_toc(simple=False):
        xref = (item[3] or {}).get("xref", 0) if len(item) > 3 else 0
        if xref and hit(item[1]):
            doc.xref_set_key(xref, "Title", fitz.get_pdf_str(scrub(item[1])))
            found["bookmarks"] += 1

    # Remaining direct strings anywhere: tag /Alt and /ActualText, page-label
    # prefixes, link and action text. Field names stay: renaming them would
    # break form logic that refers to them.
    for xref in range(1, doc.xref_length()):
        try:
            keys = doc.xref_get_keys(xref)
        except Exception:
            continue
        is_field = "FT" in keys or doc.xref_get_key(xref, "Subtype")[1] == "/Widget"
        for key in keys:
            if key == "T" and is_field:
                continue
            kind, value = doc.xref_get_key(xref, key)
            if kind == "string" and hit(value):
                doc.xref_set_key(xref, key, fitz.get_pdf_str(scrub(value)))
                found["other"] += 1
    return found


def apply_redactions(state: DocumentState, *, scrub_hidden: bool = True,
                     report: dict[str, int] | None = None) -> int:
    """Burn all pending redaction marks into the document. Irreversible.

    With *scrub_hidden*, the redacted text is also removed from metadata,
    bookmarks, comments, form values, attachments and tag text
    (:func:`scrub_hidden_copies`); counts go into *report* when given.
    """
    pending = count_pending(state)
    if not pending:
        return 0
    # Work on a clone so an engine failure cannot leave half a document erased.
    with fitz.open(stream=state.snapshot(), filetype="pdf") as result:
        terms = redacted_terms(result) if scrub_hidden else []
        from app.tools.image_content import strip_images
        strip_images(result, transparent_only=True)
        for page in result:
            areas = [fitz.Rect(a.rect) for a in page.annots(types=(fitz.PDF_ANNOT_REDACT,))]
            if not areas:
                continue
            # Covered field values and note contents must not survive as hidden
            # interactive objects behind the black rectangle.
            for widget in list(page.widgets() or []):
                if any(area.intersects(widget.rect) for area in areas):
                    page.delete_widget(widget)
            for annotation in list(page.annots() or []):
                if annotation.type[0] != fitz.PDF_ANNOT_REDACT and any(area.intersects(annotation.rect) for area in areas):
                    page.delete_annot(annotation)
            for link in page.get_links():
                unrotated = fitz.Rect(link["from"]) * page.derotation_matrix
                if any(area.intersects(unrotated) for area in areas):
                    page.delete_link(link)
            _preserve_crossing_artwork(page, areas)
            # Never use REMOVE for images: a scan often consists of one image
            # covering the entire page. PIXELS blanks just the marked pixels.
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS,
                                  graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,
                                  text=fitz.PDF_REDACT_TEXT_REMOVE)
        hidden = scrub_hidden_copies(result, terms)
        if report is not None:
            report.update(hidden)
        data = result.tobytes(garbage=4, deflate=True)
    state.begin_edit()
    state.swap_doc_bytes(data)
    state.mark_modified()
    return pending
