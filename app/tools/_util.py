"""Shared helpers for the tool modules (color, fonts, variable substitution)."""
from __future__ import annotations

import datetime

import fitz
from PyQt6.QtGui import QColor

# Friendly name -> PyMuPDF base-14 font name.
FONT_MAP = {
    "Helvetica": "helv",
    "Helvetica Bold": "hebo",
    "Times": "tiro",
    "Times Bold": "tibo",
    "Courier": "cour",
    "Courier Bold": "cobo",
}
DEFAULT_FONT = "Helvetica"


def rgb(color: QColor | tuple) -> tuple[float, float, float]:
    if isinstance(color, QColor):
        r, g, b, _ = color.getRgbF()
        return (r, g, b)
    return tuple(color[:3])


def font_name(friendly: str) -> str:
    return FONT_MAP.get(friendly, "helv")


def make_font(friendly: str) -> fitz.Font:
    return fitz.Font(font_name(friendly))


def substitute(template: str, page_index: int, total: int, filename: str) -> str:
    """Replace ``{page} {total} {date} {filename}`` placeholders."""
    return (
        template.replace("{page}", str(page_index + 1))
        .replace("{total}", str(total))
        .replace("{date}", datetime.date.today().isoformat())
        .replace("{filename}", filename)
    )
