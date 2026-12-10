"""Visual signatures + inspection of existing signature fields.

BMO supports *visual* signatures (drawn, typed, or image) placed onto a page.
Cryptographic PKI signing/validation is out of scope for v1, so
:func:`validate_signatures` reports the *presence and population* of signature
fields rather than asserting cryptographic trust — and says so honestly.
"""
from __future__ import annotations

import os
import tempfile
from collections import OrderedDict
from pathlib import Path

import fitz

from app.state.document_state import DocumentState

_FONTS_DIR = Path(r"C:\Windows\Fonts")

# Friendly name -> font filename, in a sensible signature-ish order. Only the
# ones actually installed are offered to the user (see available_fonts()).
_FONT_FILES = OrderedDict([
    ("Segoe Script", "segoesc.ttf"),
    ("Segoe Print", "segoepr.ttf"),
    ("Lucida Handwriting", "LHANDW.TTF"),
    ("Monotype Corsiva", "MTCORSVA.TTF"),
    ("Brush Script", "BRUSHSCI.TTF"),
    ("Freestyle Script", "FREESCPT.TTF"),
    ("Mistral", "MISTRAL.TTF"),
    ("Vladimir Script", "VLADIMIR.TTF"),
    ("Gabriola", "Gabriola.ttf"),
    ("Ink Free", "Inkfree.ttf"),
    ("Comic Sans MS", "comic.ttf"),
])


def available_fonts() -> list[str]:
    """Friendly names of the signature fonts installed on this machine."""
    names = [n for n, fn in _FONT_FILES.items() if (_FONTS_DIR / fn).exists()]
    return names or ["Default"]


def _font_path(font_name: str | None) -> Path | None:
    fn = _FONT_FILES.get(font_name or "")
    if fn:
        fp = _FONTS_DIR / fn
        if fp.exists():
            return fp
    # Fall back to the first installed script font.
    for cand in _FONT_FILES.values():
        fp = _FONTS_DIR / cand
        if fp.exists():
            return fp
    return None


def render_typed_signature(name: str, font_name: str | None = None,
                           color=(20, 30, 60), fontsize: int = 120) -> Path:
    """Render *name* in the chosen handwriting font to a transparent PNG and
    return its path. Rendered large so it stays crisp when scaled on the page."""
    from PIL import Image, ImageDraw, ImageFont

    font = None
    fp = _font_path(font_name)
    if fp is not None:
        try:
            font = ImageFont.truetype(str(fp), fontsize)
        except Exception:
            font = None
    if font is None:
        font = ImageFont.load_default()

    pad = max(24, fontsize // 4)
    dummy = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    bbox = dummy.textbbox((0, 0), name or " ", font=font)
    w = bbox[2] - bbox[0] + 2 * pad
    h = bbox[3] - bbox[1] + 2 * pad
    img = Image.new("RGBA", (max(w, 80), max(h, 48)), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((pad - bbox[0], pad - bbox[1]), name or "", font=font,
                             fill=(*color, 255))
    # mkstemp leaves the fd open, which on Windows locks the file so it can
    # never be unlinked. Close it before handing the path back; the caller is
    # responsible for deleting the file once the signature is placed.
    fd, tmp_name = tempfile.mkstemp(suffix=".png")
    os.close(fd)
    out = Path(tmp_name)
    img.save(out)
    return out


def add_signature_image(state: DocumentState, page_index: int, rect: fitz.Rect,
                        image_path: str | Path) -> None:
    state.begin_edit()
    page = state.doc[page_index]
    page.insert_image(rect, filename=str(image_path), keep_proportion=True, overlay=True,
                      rotate=page.rotation)   # upright on rotated pages
    state.mark_modified()


def list_signature_fields(doc: fitz.Document) -> list[dict]:
    out: list[dict] = []
    for pno in range(doc.page_count):
        page = doc[pno]
        for w in page.widgets() or []:
            if w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE:
                signed = bool(getattr(w, "is_signed", False) or w.field_value)
                out.append({
                    "page": pno,
                    "name": w.field_name or "(unnamed)",
                    "signed": signed,
                    "rect": w.rect,
                })
    return out


def validate_signatures(doc: fitz.Document) -> dict:
    fields = list_signature_fields(doc)
    signed = [f for f in fields if f["signed"]]
    return {
        "fields": fields,
        "count": len(fields),
        "signed": len(signed),
        "note": ("BMO reports signature-field presence and population. "
                 "Cryptographic certificate validation is not performed in v1."),
    }
