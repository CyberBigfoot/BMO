"""OCR — add an invisible, searchable text layer to scanned/image pages.

The OCR **engine itself (Tesseract + Leptonica) is compiled into PyMuPDF's native
library** — there is no separate program to install. BMO ships the language data
(``assets/tessdata/eng.traineddata``) and points the engine at it explicitly, so
OCR works out of the box right after installation, offline. If the bundled data
is somehow missing we fall back to a system Tesseract install (via
``TESSDATA_PREFIX`` / PATH); only when *neither* is found does :func:`is_available`
return ``False`` and the UI explain how to enable it.

OCR creates a temporary image-and-text PDF. Its raster image is removed and
only its invisible text is overlaid onto each original page. Page geometry,
metadata, bookmarks and interactive content remain in place. Existing searchable
words are masked during recognition so mixed text-and-scan pages also work.

Tesseract's layout analysis can skip a heading that stands on its own, so text
that is still unread after the first pass is recognized again by itself. Pages
are read the way they are displayed; if that gives gibberish, the other
orientations are tried, so sideways scans work too.
"""
from __future__ import annotations

import re
from typing import Callable

import fitz

from app.state.document_state import DocumentState
from app.utils.paths import asset_path

DEFAULT_DPI = 300

# Friendly name -> Tesseract language code, for the small built-in picker. Users
# only get languages whose trained data they've installed; unknown codes fail
# gracefully at OCR time with a clear Tesseract error.
LANGUAGES: dict[str, str] = {
    "English": "eng",
    "French": "fra",
    "German": "deu",
    "Spanish": "spa",
    "Italian": "ita",
    "Portuguese": "por",
    "Dutch": "nld",
    "Russian": "rus",
    "Chinese (Simplified)": "chi_sim",
    "Japanese": "jpn",
    "Arabic": "ara",
}


def bundled_tessdata() -> str | None:
    """Path to BMO's bundled ``tessdata`` folder, if the language data is present."""
    try:
        folder = asset_path("tessdata")
        if (folder / "eng.traineddata").exists():
            return str(folder)
    except Exception:
        pass
    return None


def resolve_tessdata() -> str | None:
    """The tessdata folder to use: the bundled one first, else a system install."""
    from app.tools.ocr_languages import data_dir
    try:
        folder = data_dir()
        if (folder / "eng.traineddata").exists():
            return str(folder)
    except OSError:
        pass
    bundled = bundled_tessdata()
    if bundled:
        return bundled
    try:
        return fitz.get_tessdata()
    except Exception:
        return None


def is_available() -> bool:
    """True if usable OCR language data can be located (bundled or system)."""
    return resolve_tessdata() is not None


def unavailable_message() -> str:
    return (
        "OCR language data couldn't be found.\n\n"
        "BMO normally ships it under ‘assets/tessdata’; if you're running from a "
        "modified build, reinstall BMO, or install Tesseract-OCR and set the "
        "TESSDATA_PREFIX environment variable to its ‘tessdata’ folder."
    )


def page_has_text(page: fitz.Page) -> bool:
    """Whether a page already has an extractable text layer."""
    return bool(page.get_text("text").strip())


def needs_ocr_count(state: DocumentState) -> int:
    """How many pages currently lack a text layer (i.e. would be OCR'd)."""
    return sum(1 for i in range(state.page_count) if not page_has_text(state.doc[i]))


def scanned_pages(doc: fitz.Document) -> list[int]:
    """Pages that are scans, or have pictures whose words have not been read."""
    from app.editor.scans import needs_recognition
    return [i for i in range(doc.page_count) if needs_recognition(doc[i])]


def _mask_words(pix: fitz.Pixmap, words, matrix) -> None:
    # Mask individual words, not entire text blocks: an image can occupy the
    # whitespace between lines of searchable text.
    for word in words:
        rect = (fitz.Rect(word[:4]) * matrix).irect & pix.irect
        if not rect.is_empty:
            pix.set_rect(rect, (255, 255, 255))


def _unread_text(pix: fitz.Pixmap, scale: float) -> list[fitz.IRect]:
    """Areas of *pix* whose remaining ink is shaped like lines of text."""
    import numpy as np
    cell = max(2, round(2.5 * scale))          # about 2.5 pt
    gray = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.stride)[:, :pix.width * 3]
    gray = gray.reshape(pix.height, pix.width, 3).min(2)
    h, w = gray.shape[0] // cell, gray.shape[1] // cell
    if not h or not w:
        return []
    dark = (gray[:h * cell, :w * cell] < 110).reshape(h, cell, w, cell).mean((1, 3))
    grid = dark > .04
    if not .00002 < grid.mean() < .25:
        return []                              # blank, or a photograph
    # Join letters and words along a line.
    joined = grid.copy()
    for shift in range(1, 4):
        joined[:, shift:] |= grid[:, :-shift]
    seen = np.zeros_like(joined)
    found = []
    for y, x in zip(*np.where(joined)):
        if seen[y, x]:
            continue
        stack, seen[y, x] = [(y, x)], True
        x0 = x1 = x
        y0 = y1 = y
        count = 0
        while stack:
            a, b = stack.pop()
            count += 1
            y0, y1, x0, x1 = min(y0, a), max(y1, a), min(x0, b), max(x1, b)
            for c, d in ((a+1, b), (a-1, b), (a, b+1), (a, b-1), (a+1, b+1), (a-1, b-1), (a+1, b-1), (a-1, b+1)):
                if 0 <= c < h and 0 <= d < w and joined[c, d] and not seen[c, d]:
                    seen[c, d] = True
                    stack.append((c, d))
        tall, wide = (y1 - y0 + 1) * 2.5, (x1 - x0 + 1) * 2.5
        share = count / ((y1 - y0 + 1) * (x1 - x0 + 1))
        if 6 <= tall <= 80 and wide >= 14 and wide >= 1.1 * tall and share > .35:
            pad = 2 * cell
            found.append(fitz.IRect(x0 * cell, y0 * cell, (x1 + 1) * cell, (y1 + 1) * cell)
                         + (-pad, -pad, pad, pad) & pix.irect)
        if len(found) > 60:
            return []
    return found


def _looks_like_words(text: str) -> bool:
    dense = "".join(text.split())
    if not dense:
        return False
    letters = sum(c.isalnum() for c in dense)
    return letters / len(dense) >= .7 and any(
        sum(c.isalnum() for c in token) >= 3 for token in text.split())


def _quality(text: str) -> tuple[int, float]:
    """(readable characters, share of all characters that are readable)."""
    tokens = text.split()
    dense = sum(len(token) for token in tokens)
    good = 0
    for token in tokens:
        alnum = sum(c.isalnum() for c in token)
        runs = [run for run in re.findall(r"[^\W_]+", token) if len(run) >= 3]
        # Upside-down pages read as letters too, but with capitals in odd places.
        usual = all(run.islower() or run.isupper() or run[1:].islower() or not run.upper().isupper()
                    for run in runs)
        if (runs and usual and alnum >= .8 * len(token)) or any("぀" <= c <= "鿿" for c in token):
            good += len(token)
    return good, good / dense if dense else 0.0


def _readable(text: str) -> bool:
    good, share = _quality(text)
    return good >= 6 and share >= .7 or good >= 60 and share >= .4


def _render(page: fitz.Page, zoom: float) -> tuple[fitz.Pixmap, float]:
    # Bound memory on large drawings and high-DPI scans.
    scale = min(zoom, (40_000_000 / max(1, abs(page.rect.get_area()))) ** .5)
    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False, annots=False)
    # Preserve existing text without adding duplicate OCR words.
    _mask_words(pix, page.get_text("words"), page.rotation_matrix * fitz.Matrix(scale, scale))
    return pix, scale


def _read_page(page: fitz.Page, zoom: float, language: str, tessdata: str) -> tuple[list[bytes], int]:
    """Recognize a page; returns (text-only PDFs, orientation they were read in)."""
    shown = page.rotation
    best, attempts = None, 0
    for turn in dict.fromkeys((shown, 0, 90, 270, 180)):
        page.set_rotation(turn)
        pix, scale = _render(page, zoom)
        if not attempts and pix.is_unicolor:
            return [], shown
        data = pix.pdfocr_tobytes(language=language, tessdata=tessdata)
        with fitz.open("pdf", data) as recognized:
            text = recognized[0].get_text()
            words, size = recognized[0].get_text("words"), recognized[0].rect
        quality = _quality(text)
        if best is None or quality[0] * quality[1] > 1.5 * best[0]:
            best = (quality[0] * quality[1], data, text, words, size, pix, scale, turn)
        attempts += 1
        if _readable(text) or not text.strip():
            break       # fine as it is, or there is nothing to read
    _, data, text, words, size, pix, scale, turn = best
    results = [data] if text.strip() else []
    if not size.is_empty:
        _mask_words(pix, words, fitz.Matrix(pix.width / size.width, pix.height / size.height))
        unread = _unread_text(pix, scale)
        if unread:
            again = fitz.Pixmap(fitz.csRGB, pix.irect, False)
            again.clear_with(255)
            for area in unread:
                again.copy(pix, area)
            data = again.pdfocr_tobytes(language=language, tessdata=tessdata)
            with fitz.open("pdf", data) as recognized:
                if _looks_like_words(recognized[0].get_text()):
                    results.append(data)
    return results, turn


def ocr_to_bytes(
    src: fitz.Document,
    *,
    language: str = "eng",
    dpi: int = DEFAULT_DPI,
    skip_text_pages: bool = False,
    pages: list[int] | None = None,
    progress: Callable[[int, int], bool] | None = None,
) -> tuple[bytes | None, int]:
    """Rebuild *src* with searchable text, returning ``(pdf_bytes, pages_ocrd)``.

    Pure with respect to the app: it takes a plain :class:`fitz.Document` and
    never touches :class:`DocumentState`, so it can run on a background worker's
    private copy (see :mod:`app.state.document_job`). Returns ``(None, 0)`` when
    cancelled. ``progress(done, total)`` may return ``True`` to cancel. *pages*
    limits recognition to those page numbers (0-based).
    """
    tessdata = resolve_tessdata()
    if tessdata is None:
        raise RuntimeError(unavailable_message())

    # Clone the entire document, retaining catalog structures and page objects.
    # OCR contributes only an invisible text layer; original images, widgets,
    # links, annotations, tags, page boxes, outlines and attachments stay put.
    out = fitz.open(stream=src.tobytes(), filetype="pdf")
    zoom = max(72, int(dpi)) / 72.0
    wanted = list(range(src.page_count)) if pages is None else [
        i for i in dict.fromkeys(pages) if 0 <= i < src.page_count]
    total = len(wanted)
    ocr_count = 0
    cancelled = False

    try:
        for done, i in enumerate(wanted, 1):
            page = out[i]
            if not (skip_text_pages and page_has_text(page)):
                rotation = page.rotation
                found = False
                try:
                    layers, turn = _read_page(page, zoom, language, tessdata)
                    page.set_rotation(0)
                    for layer in layers:
                        with fitz.open("pdf", layer) as text_pdf:
                            from app.tools.image_content import strip_images
                            strip_images(text_pdf)
                            page.show_pdf_page(page.rect, text_pdf, 0, rotate=turn)
                            found = True
                finally:
                    page.set_rotation(rotation)
                ocr_count += found
            if progress is not None and progress(done, total):
                cancelled = True
                break

        if cancelled:
            return None, 0
        data = out.tobytes(garbage=3, deflate=True)
    finally:
        out.close()
    return data, ocr_count


def ocr_document(
    state: DocumentState,
    *,
    language: str = "eng",
    dpi: int = DEFAULT_DPI,
    skip_text_pages: bool = False,
    progress: Callable[[int, int], bool] | None = None,
) -> int:
    """Synchronous OCR of the open document; returns pages made searchable.

    Kept for batch processing (which owns a private ``DocumentState`` per file)
    and for tests. The interactive path runs :func:`ocr_to_bytes` on a
    background job instead, so the window stays responsive.
    """
    data, ocr_count = ocr_to_bytes(
        state.doc, language=language, dpi=dpi,
        skip_text_pages=skip_text_pages, progress=progress)
    if data is None or not ocr_count:
        return 0
    state.begin_edit()
    state.swap_doc_bytes(data)
    state.mark_modified()
    return ocr_count
