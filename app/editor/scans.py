"""Find scanned pages and words that are only part of a picture."""
from __future__ import annotations

import fitz


def picture_areas(page: fitz.Page) -> list[fitz.Rect]:
    """Pictures big enough to be a scanned page or a scanned passage."""
    bounds = page.rect * page.derotation_matrix
    area = max(1.0, abs(bounds.get_area()))
    return [r for r in (fitz.Rect(info["bbox"]) & bounds for info in page.get_image_info())
            if not r.is_empty and r.get_area() >= .12 * area]


def has_hidden_text(page: fitz.Page) -> bool:
    """Whether the page already carries an invisible layer of recognized text."""
    return any(span["type"] == 3 for span in page.get_texttrace())


def _words_in(words, rect) -> int:
    return sum(rect.contains(fitz.Point((w[0] + w[2]) / 2, (w[1] + w[3]) / 2)) for w in words)


def is_scanned(page: fitz.Page) -> bool:
    """A page that is a picture of a page, and has not been recognized yet.

    A stamp, page number or short note typed over a scan does not change that.
    """
    bounds = page.rect * page.derotation_matrix
    pictures = picture_areas(page)
    if not pictures or max(r.get_area() for r in pictures) < .55 * max(1.0, abs(bounds.get_area())):
        return False
    return len(page.get_text("words")) <= 12 and not has_hidden_text(page)


def needs_recognition(page: fitz.Page) -> bool:
    """Whether recognition is likely to add text: a scan, or an unread picture."""
    if is_scanned(page):
        return True
    words = page.get_text("words")
    if not words:
        return bool(page.get_image_info())
    pictures = picture_areas(page)
    if not pictures or has_hidden_text(page):
        return False
    return any(not _words_in(words, r) for r in pictures)


def scanned_at(page: fitz.Page, point) -> bool:
    """Whether a click landed on a picture whose words have not been read."""
    point = fitz.Point(point)
    words = page.get_text("words")
    if is_scanned(page):
        return True
    return not has_hidden_text(page) and any(
        r.contains(point) and _words_in(words, r) < 3 for r in picture_areas(page))


def is_scan_text(page: fitz.Page, block) -> bool:
    """Whether hidden text has a picture behind it whose words can be replaced."""
    if not block.invisible:
        return False
    rect = fitz.Rect(block.rect)
    center = (rect.tl + rect.br) / 2
    return any(fitz.Rect(info["bbox"]).contains(center) for info in page.get_image_info())
