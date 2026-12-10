"""Runtime icon factory.

Icons are stored as compact stroke-based SVG bodies (Lucide-ish, 24x24 grid)
and rendered to tinted ``QIcon`` / ``QPixmap`` on demand, so they always match
the active theme without shipping per-theme PNG sets. Unknown names fall back to
a neutral dot, so a missing icon never crashes the UI.
"""
from __future__ import annotations

from functools import lru_cache

from PyQt6.QtCore import QByteArray, QRectF, Qt
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap

try:
    from PyQt6.QtSvg import QSvgRenderer
    _HAVE_SVG = True
except Exception:  # pragma: no cover - QtSvg should ship with PyQt6
    _HAVE_SVG = False

from app.ui import theme as theme_mod
from app.state.settings import get_settings

# 24x24 stroke icon bodies (inner markup only).
_BODIES: dict[str, str] = {
    "home": '<path d="M3 10l9-7 9 7M5 9v12h5v-7h4v7h5V9"/>',
    "history": '<circle cx="12" cy="12" r="9"/><path d="M12 6v6l4 2"/>',
    "pin": '<path d="M8 3h8l-1 7 4 4H5l4-4zM12 14v8"/>',
    "document": '<path d="M5 2h9l5 5v15H5zM14 2v6h5M8 12h8M8 16h8M8 19h5"/>',
    "help": '<circle cx="12" cy="12" r="9"/><path d="M9 8a3 3 0 1 1 4 3c-1 .5-1 1-1 3M12 17h.01"/>',
    "more": '<circle cx="4" cy="12" r="1"/><circle cx="12" cy="12" r="1"/><circle cx="20" cy="12" r="1"/>',
    "sort": '<path d="M3 5h11M3 10h8M3 15h5M18 4v16m-4-4 4 4 4-4"/>',
    "plus": '<path d="M12 4v16M4 12h16"/>',
    "minus": '<path d="M4 12h16"/>',
    "check": '<path d="m4 12 5 5L20 6"/>',
    "open": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
    "save": '<path d="M5 3h11l3 3v15H5z"/><path d="M8 3v6h7V3"/><rect x="8" y="13" width="8" height="6"/>',
    "save_as": '<path d="M5 3h11l3 3v9"/><path d="M5 21V3"/><path d="M5 21h7"/><path d="M16 18h6M19 15v6"/>',
    "print": '<rect x="6" y="3" width="12" height="6"/><path d="M6 18H4a2 2 0 0 1-2-2v-4a2 2 0 0 1 2-2h16a2 2 0 0 1 2 2v4a2 2 0 0 1-2 2h-2"/><rect x="6" y="14" width="12" height="7"/>',
    "search": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3"/>',
    "zoom_in": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M11 8v6M8 11h6"/>',
    "zoom_out": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M8 11h6"/>',
    "zoom_area": '<path d="M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3M8 21H5a2 2 0 0 1-2-2v-3"/><circle cx="12" cy="12" r="3.5"/>',
    "fit_page": '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 8h8v8H8z"/>',
    "fit_width": '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 9v6M17 9v6"/>',
    "actual_size": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 9l2-1v8M15 9l2-1v8M12.5 11h.01M12.5 15h.01"/>',
    "prev": '<path d="M15 6l-6 6 6 6"/>',
    "next": '<path d="M9 6l6 6-6 6"/>',
    "first": '<path d="M17 6l-6 6 6 6M7 6v12"/>',
    "last": '<path d="M7 6l6 6-6 6M17 6v12"/>',
    "rotate_cw": '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
    "rotate_ccw": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/>',
    "rotate_view": '<rect x="7" y="8" width="10" height="13" rx="1"/><path d="M4 9a8 8 0 0 1 13-5.5"/><path d="M17 1v3h-3"/>',
    "sidebar": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
    "cursor": '<path d="M5 3.5l6 16.5 2.5-6.8 6.8-2.5z"/>',
    "hand": '<path d="M7 11V6a1.5 1.5 0 0 1 3 0v4M10 10V5a1.5 1.5 0 0 1 3 0v5M13 10V6a1.5 1.5 0 0 1 3 0v6M16 11V8a1.5 1.5 0 0 1 3 0v6a6 6 0 0 1-6 6h-2a6 6 0 0 1-5.2-3l-2-3.5a1.5 1.5 0 0 1 2.6-1.5L7 14"/>',
    "highlight": '<path d="M4 20h16"/><path d="M6 16l8-8 4 4-8 8H6z"/>',
    "underline": '<path d="M6 4v6a6 6 0 0 0 12 0V4M5 20h14"/>',
    "strike": '<path d="M5 12h14"/><path d="M8 7a4 3 0 0 1 8 0M8 17a4 3 0 0 0 8 0"/>',
    "note": '<path d="M4 4h16v10l-5 5H4z"/><path d="M15 19v-5h5"/>',
    "pen": '<path d="M16 3l5 5L8 21H3v-5z"/><path d="M13.5 5.5l5 5"/>',
    "shapes": '<rect x="3" y="13" width="8" height="8" rx="1"/><circle cx="17" cy="7" r="4"/>',
    "rectangle": '<rect x="4" y="6" width="16" height="12" rx="1.5"/>',
    "circle": '<circle cx="12" cy="12" r="8"/>',
    "line": '<path d="M5 19L19 5"/>',
    "arrow": '<path d="M6 18L18 6"/><path d="M8 6h10v10"/>',
    "stamp": '<path d="M9 3a3 3 0 0 1 6 0c0 2-2 3-2 5h-2c0-2-2-3-2-5z"/><path d="M5 14h14v3H5z"/><path d="M4 20h16"/>',
    "text": '<path d="M5 6V4h14v2M12 4v16M9 20h6"/>',
    # Edit PDF ▸ Add text: a T with a plus.
    "add_text": '<path d="M3 6V4h12v2M9 4v14M6 18h6"/><path d="M18 13v8M14 17h8"/>',
    # A text box comment: a T inside a box.
    "textbox": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M8 9V8h8v1M12 8v8M10 16h4"/>',
    "bold": '<path d="M7 4h6a4 4 0 0 1 0 8H7zM7 12h7a4 4 0 0 1 0 8H7z"/>',
    "italic": '<path d="M10 4h8M6 20h8M14 4l-4 16"/>',
    "align_left": '<path d="M4 6h16M4 10h10M4 14h16M4 18h8"/>',
    "align_center": '<path d="M4 6h16M7 10h10M4 14h16M8 18h8"/>',
    "align_right": '<path d="M4 6h16M10 10h10M4 14h16M12 18h8"/>',
    "align_justify": '<path d="M4 6h16M4 10h16M4 14h16M4 18h16"/>',
    "image": '<rect x="3" y="4" width="18" height="16" rx="2"/><circle cx="9" cy="10" r="2"/><path d="M21 17l-5-5-7 7"/>',
    "redact": '<rect x="4" y="9" width="16" height="6" rx="1"/>',
    "watermark": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 14l3-4 3 3 2-2 2 3"/>',
    "merge": '<path d="M7 3v6a4 4 0 0 0 4 4h6"/><path d="M14 10l3 3-3 3"/>',
    # A stack of pages with a contents list on top.
    "packet": '<path d="M7 3h11v15H7z"/><path d="M4 6v15h11"/><path d="M10 7h5M10 10h5M10 13h3"/>',
    # A document with a grid: an Office file becoming a PDF.
    "office": '<path d="M5 2h9l5 5v15H5zM14 2v5h5"/><path d="M8 12h8M8 15h8M8 18h8M12 12v6"/>',
    # A flatbed scanner.
    "scan": '<rect x="3" y="11" width="18" height="8" rx="2"/><path d="M3 15h18M7 11V5h10v6M17 18h.01"/>',
    "split": '<path d="M17 3v6a4 4 0 0 1-4 4H7"/><path d="M10 10l-3 3 3 3"/>',
    # One page swapped for another.
    "replace_pages": '<rect x="3" y="3" width="8" height="11" rx="1"/><rect x="13" y="10" width="8" height="11" rx="1"/><path d="M15 3h3a2 2 0 0 1 2 2v2M18 5l2 2 2-2M9 21H6a2 2 0 0 1-2-2v-2M6 19l-2-2-2 2"/>',
    "delete": '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
    "extract": '<rect x="4" y="4" width="12" height="14" rx="1"/><path d="M18 9l3 0M21 9v8a2 2 0 0 1-2 2h-7"/>',
    "crop": '<path d="M6 2v14a2 2 0 0 0 2 2h14"/><path d="M2 6h14a2 2 0 0 1 2 2v14"/>',
    "compress": '<path d="M4 9h16M4 15h16"/><path d="M9 4l3 3 3-3M9 20l3-3 3 3"/>',
    "convert": '<path d="M4 7h11l-3-3M4 7l3 3"/><path d="M20 17H9l3 3M20 17l-3-3"/>',
    "flatten": '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 12h8"/>',
    "header_footer": '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M4 8h16M4 16h16"/>',
    "bates": '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M14 16h3M9 9l2-1v7"/>',
    "lock": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
    "unlock": '<rect x="5" y="11" width="14" height="9" rx="2"/><path d="M8 11V8a4 4 0 0 1 7-1.5"/>',
    "sign": '<path d="M3 18c4 0 4-9 7-9s2 6 4 6 2-4 4-4"/><path d="M3 21h18"/>',
    "shield": '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/>',
    "fullscreen": '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
    "compact": '<path d="M5 7h14M8 12h8M10 17h4"/><path d="M18 4l3 3-3 3M6 20l-3-3 3-3"/>',
    "undo": '<path d="M9 7L4 12l5 5"/><path d="M4 12h11a5 5 0 0 1 0 10h-3"/>',
    "redo": '<path d="M15 7l5 5-5 5"/><path d="M20 12H9a5 5 0 0 0 0 10h3"/>',
    "link": '<path d="M10 13a5 5 0 0 0 7 0l2-2a5 5 0 0 0-7-7l-1 1"/><path d="M14 11a5 5 0 0 0-7 0l-2 2a5 5 0 0 0 7 7l1-1"/>',
    "eraser": '<path d="M3 16l7-7 7 7-4 4H7z"/><path d="M14 6l4 4M6 20h14"/>',
    "settings": '<circle cx="12" cy="12" r="3"/><path d="M9 3h6l.5 3 2 1 2.8-1 3 5-2.3 2v2l2.3 2-3 5-2.8-1-2 1-.5 3H9l-.5-3-2-1-2.8 1-3-5L3 15v-2L.7 11l3-5 2.8 1 2-1z" transform="translate(2 0) scale(.84)"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8h.01"/>',
    "sun": '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5L19 19M19 5l-1.5 1.5M6.5 17.5L5 19"/>',
    "moon": '<path d="M21 13a8 8 0 1 1-9-9 6 6 0 0 0 9 9z"/>',
    "speaker": '<path d="M11 5L6 9H3v6h3l5 4z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 6a9 9 0 0 1 0 12"/>',
    "two_page": '<rect x="3" y="4" width="8" height="16" rx="1"/><rect x="13" y="4" width="8" height="16" rx="1"/>',
    "continuous": '<rect x="6" y="2" width="12" height="7" rx="1"/><rect x="6" y="11" width="12" height="7" rx="1"/>',
    "single_page": '<rect x="6" y="3" width="12" height="18" rx="1"/>',
    "goto": '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M9 12h6M13 9l3 3-3 3"/>',
    "outline": '<path d="M8 6h12M8 12h12M8 18h12M4 6h.01M4 12h.01M4 18h.01"/>',
    "thumbnails": '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
    "comment": '<path d="M4 4h16v12H8l-4 4z"/>',
    "layers": '<path d="M12 3l9 5-9 5-9-5z"/><path d="M3 13l9 5 9-5"/>',
    # Two pages side by side with a difference mark.
    "compare": '<rect x="2" y="4" width="8" height="16" rx="1"/><rect x="14" y="4" width="8" height="16" rx="1"/><path d="M12 7v10M5 9h2M17 9h2M17 13h2"/>',
    # Comment bubbles shared between two people.
    "shared_review": '<path d="M3 4h11v8H7l-4 3z"/><path d="M10 15h7l4 3v-9h-4"/>',
    "attach": '<path d="M21 11l-9 9a5 5 0 0 1-7-7l9-9a3.5 3.5 0 0 1 5 5l-9 9a2 2 0 0 1-3-3l8-8"/>',
    "url": '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18A14 14 0 0 1 12 3z"/>',
    "close": '<path d="M5 5l14 14M19 5L5 19"/>',
    "minimize": '<path d="M5 12h14"/>',
    "maximize": '<rect x="5" y="5" width="14" height="14" rx="1"/>',
    "dot": '<circle cx="12" cy="12" r="3"/>',
    # --- One icon per command (November 30, 2026 audit: shield, T, image and
    # list icons each stood for six or more different commands).
    "edit_text": '<path d="M3 5V3h10v2M8 3v13M6 16h4"/><path d="M13 21l.8-3.2 6.5-6.5 2.4 2.4-6.5 6.5z"/>',
    "copy_text": '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v9a2 2 0 0 0 2 2h3"/><path d="M11.5 12h6M14.5 12v6"/>',
    "snapshot": '<rect x="3" y="4" width="18" height="16" rx="1" stroke-dasharray="3 2"/><path d="M7 16l3.5-4 2.5 2.5 3-3.5 2 2"/>',
    "edit_image": '<rect x="3" y="3" width="14" height="12" rx="1.5"/><circle cx="7.5" cy="7.5" r="1.5"/><path d="M17 11l-3-3-6 7"/><path d="M13 21l.7-2.8 5.6-5.6 2.1 2.1-5.6 5.6z"/>',
    "image_add": '<rect x="2" y="3" width="15" height="13" rx="1.5"/><circle cx="6.5" cy="7.5" r="1.5"/><path d="M17 12l-3-3-7 7"/><path d="M19 14v8M15 18h8"/>',
    "summary": '<path d="M4 4h16v11H9l-5 4z"/><path d="M8 8h8M8 11h5"/>',
    "ocr": '<path d="M3 7V4h3M18 4h3v3M21 17v3h-3M6 20H3v-3"/><path d="M6.5 16l3-8 3 8M7.6 13.2h3.8M16 11.5a2 2 0 1 0 0 4.5 2 2 0 0 0 0-4.5zM18 11v5"/>',
    "clean_scan": '<path d="M13 2H5v20h8"/><path d="M13 2l6 6v3"/><path d="M18 13l1.2 3 3 1.2-3 1.2-1.2 3-1.2-3-3-1.2 3-1.2z"/>',
    "ocr_fix": '<path d="M3 15l3.5-10L10 15M4.3 11.5h4.4"/><path d="M13 5h7M16.5 5v9"/><path d="M10 19l3 3 7-7"/>',
    "word": '<path d="M5 2h9l5 5v15H5zM14 2v5h5"/><path d="M7.5 11l1.5 6 2-5 2 5 1.5-6"/>',
    "table": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 9h18M3 14h18M9 4v16M15 4v16"/>',
    "markdown": '<rect x="2" y="5" width="20" height="14" rx="2"/><path d="M6 15V9l2.5 3L11 9v6M16 9v6M14 13l2 2 2-2"/>',
    "archive": '<rect x="3" y="4" width="18" height="5" rx="1"/><path d="M5 9v11h14V9M10 13h4"/>',
    "preflight": '<path d="M10 6h11M10 12h11M10 18h11"/><path d="M3 6l1.5 1.5L7 5M3 12l1.5 1.5L7 11M3 18l1.5 1.5L7 17"/>',
    "tags": '<path d="M3 3h8l10 10-8 8L3 11z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
    "standards": '<circle cx="12" cy="9" r="6"/><path d="M9 14.5L8 22l4-2 4 2-1-7.5"/><path d="M9.5 9l2 2 3-3.5"/>',
    "form_fill": '<rect x="3" y="4" width="18" height="6" rx="1"/><rect x="3" y="14" width="18" height="6" rx="1"/><path d="M6 6h6M6 16v2"/>',
    "profile": '<rect x="2" y="5" width="20" height="14" rx="2"/><circle cx="8" cy="11" r="2.5"/><path d="M4.5 17a3.5 3.5 0 0 1 7 0M14 10h5M14 14h4"/>',
    "reset": '<path d="M4 12a8 8 0 1 0 2.3-5.7L4 8.5"/><path d="M4 4v4.5h4.5"/><path d="M10 10l4 4M14 10l-4 4"/>',
    "form_field": '<rect x="2" y="7" width="20" height="10" rx="2"/><path d="M6 10v4M5 10h2M5 14h2"/>',
    "checkbox": '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 12l3 3 5-6"/>',
    "radio": '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="3.5"/>',
    "dropdown": '<rect x="2" y="7" width="20" height="10" rx="2"/><path d="M15 11l2 2 2-2"/>',
    "field_list": '<path d="M9 6h12M9 12h12M9 18h12"/><rect x="2.5" y="4" width="4" height="4" rx=".8"/><rect x="2.5" y="10" width="4" height="4" rx=".8"/><rect x="2.5" y="16" width="4" height="4" rx=".8"/>',
    "rules": '<path d="M10 4H8a2 2 0 0 0-2 2v14M3 10h7M14 10l6 8M20 10l-6 8"/>',
    "tab_order": '<path d="M3 7h11M10 3l4 4-4 4"/><path d="M21 17H10M14 13l-4 4 4 4"/><path d="M18 3v8M6 13v8"/>',
    "detect_fields": '<rect x="2" y="5" width="12" height="6" rx="1" stroke-dasharray="2 2"/><path d="M2 15h8"/><circle cx="17" cy="15" r="4"/><path d="M22 20l-2-2"/>',
    "certificate": '<rect x="3" y="3" width="18" height="13" rx="2"/><path d="M7 7h10M7 11h5"/><circle cx="16" cy="15" r="3"/><path d="M14.5 17.5L14 22l2-1 2 1-.5-4.5"/>',
    "sign_check": '<path d="M2 14c3 0 3-7 6-7s2 5 3 5 2-3 3-3"/><path d="M2 18h9"/><path d="M14 18l3 3 6-7"/>',
    "find_sensitive": '<circle cx="10" cy="10" r="7"/><path d="M21 21l-6-6"/><circle cx="10" cy="8.5" r="2"/><path d="M6.5 13.5a4 4 0 0 1 7 0"/>',
    "inspect": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "sanitize": '<path d="M20 3l-7 7"/><path d="M13 10l-7 4 4 7 7-6z"/><path d="M9 17l2-1M11 19l2-1"/>',
    "fingerprint": '<path d="M7 11a5 5 0 0 1 10 0v2a9 9 0 0 1-1 4"/><path d="M12 11v3a8 8 0 0 1-2 5"/><path d="M4 15a12 12 0 0 0 0-4 8 8 0 0 1 14-5"/><path d="M8 20a10 10 0 0 0 1.5-4"/>',
    "verify": '<path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z"/><path d="M8.5 12l2.5 2.5 4.5-5"/>',
    "audit_log": '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 4V3h6v1M8.5 10h7M8.5 14h7M8.5 18h4"/>',
    "update": '<path d="M21 12a9 9 0 0 1-15.5 6.2M3 12A9 9 0 0 1 18.5 5.8"/><path d="M18 2v4h-4M6 22v-4h4"/>',
    "export": '<path d="M13 3H5v18h14v-7"/><path d="M11 13l10-10M15 3h6v6"/>',
    "import": '<path d="M13 3H5v18h14v-7"/><path d="M21 3l-9 9M12 6v6h6"/>',
    "data_export": '<path d="M8 3H6a2 2 0 0 0-2 2v4l-2 3 2 3v4a2 2 0 0 0 2 2h2M16 3h2a2 2 0 0 1 2 2v4l2 3-2 3v4a2 2 0 0 1-2 2h-2"/>',
    "search_redact": '<circle cx="10" cy="10" r="7"/><path d="M21 21l-6-6"/><rect x="6" y="8.5" width="8" height="3" rx=".5"/>',
    "folder_search": '<path d="M3 6a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v3"/><path d="M3 6v12a2 2 0 0 0 2 2h6"/><circle cx="17" cy="16" r="3.5"/><path d="M22 21l-2.5-2.5"/>',
    "apply_redact": '<rect x="3" y="6" width="12" height="5" rx="1"/><rect x="3" y="14" width="9" height="4" rx="1"/><path d="M14 18l3 3 5-6"/>',
    "rotate_180": '<path d="M4 12a8 8 0 0 1 14.9-4"/><path d="M19 3v5h-5"/><path d="M20 12a8 8 0 0 1-14.9 4"/><path d="M5 21v-5h5"/>',
    "booklet": '<path d="M12 6c-2-1.5-5-2-9-2v14c4 0 7 .5 9 2 2-1.5 5-2 9-2V4c-4 0-7 .5-9 2zM12 6v14"/>',
    "second_view": '<rect x="2" y="4" width="20" height="16" rx="2"/><path d="M12 4v16M5 8h4M15 8h4M5 11h4M15 11h4"/>',
    "batch": '<rect x="7" y="7" width="13" height="14" rx="1"/><path d="M4 17V4h12"/><path d="M11 13l2 2 4-4"/>',
    "focus": '<path d="M4 8V4h4M16 4h4v4M20 16v4h-4M8 20H4v-4"/><path d="M8 10h8M8 14h5"/>',
    "present": '<rect x="3" y="3" width="18" height="12" rx="1"/><path d="M12 15v4M8 21l4-2 4 2M10 7l4 2-4 2z"/>',
    "measure_area": '<path d="M4 4h16v16H4z" stroke-dasharray="3 2"/><path d="M8 8h8v8H8z"/>',
    "ruler": '<path d="M3 17L17 3l4 4L7 21z"/><path d="M7 13l2 2M10 10l2 2M13 7l2 2"/>',
    "insert_pages": '<rect x="3" y="3" width="10" height="14" rx="1"/><path d="M17 8v8M13 12h8"/><path d="M7 21h12"/>',
    "signature_field": '<rect x="2" y="7" width="20" height="10" rx="2"/><path d="M5 14c2 0 2-4 4-4s1 3 2 3 1-2 2-2M15 14h4"/>',
    # Comment types added for Priority 3 of the audit.
    "markup": '<path d="M4 20h9"/><path d="M6 16l7-7 3 3-7 7H6z"/><path d="M17 4h4M19 2v4"/>',
    "insert_text": '<path d="M4 6h16M4 11h7M15 11h5"/><path d="M9 21l4-6 4 6"/>',
    "replace_text": '<path d="M3 8h10"/><path d="M5 4h6M8 4v8"/><path d="M13 20l3-8 3 8M14.2 17h3.6"/><path d="M15 6h4l-2-2M19 6l-2 2"/>',
    "squiggly": '<path d="M7 4v6a5 5 0 0 0 10 0V4"/><path d="M3 19l2-2 2 2 2-2 2 2 2-2 2 2 2-2 2 2 2-2"/>',
    "area_highlight": '<rect x="3" y="5" width="18" height="14" rx="1" stroke-dasharray="3 2"/><path d="M7 15l3-3 2 2 2-3 3 4"/><path d="M7 9h4"/>',
    "callout": '<rect x="9" y="3" width="12" height="9" rx="1.5"/><path d="M12 7h6"/><path d="M9 10l-6 10M3 20l1-4M3 20l4-1"/>',
    "cloud": '<path d="M7 18a4 4 0 0 1-.6-7.9A5.5 5.5 0 0 1 17 8.5a4.5 4.5 0 0 1 .5 9.5z"/>',
    "polygon": '<path d="M12 3l9 7-3.5 10h-11L3 10z"/>',
    "polyline": '<path d="M3 18l5-9 5 6 4-10 4 5"/><circle cx="3" cy="18" r="1"/><circle cx="21" cy="10" r="1"/>',
    "initials": '<path d="M3 16l2.5-8L8 16M3.8 13.5h3.4"/><path d="M11 8v8h3.5a2 2 0 0 0 0-4H11h3a2 2 0 0 0 0-4z"/><path d="M3 20h18"/>',
    # Original document monogram.
    "logo": '<path d="M5 2h10l4 4v16H5zM15 2v5h4M9 9h3a2.5 2.5 0 0 1 0 5H9h3a2.5 2.5 0 0 1 0 5H9V9"/>',
}


def _svg(name: str, color: str) -> bytes:
    if name == "logo":
        from app.utils.paths import asset_path
        return asset_path("bmo-logo.svg").read_bytes()
    body = _BODIES.get(name, _BODIES["dot"])
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
        f'fill="none" stroke="{color}" stroke-width="1.8" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    ).encode("utf-8")


@lru_cache(maxsize=512)
def _pixmap(name: str, color: str, size: int) -> QPixmap:
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    if _HAVE_SVG:
        renderer = QSvgRenderer(QByteArray(_svg(name, color)))
        painter = QPainter(pm)
        renderer.render(painter, QRectF(0, 0, size, size))
        painter.end()
    else:  # pragma: no cover - fallback: a filled dot
        painter = QPainter(pm)
        painter.setBrush(QColor(color))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(size // 3, size // 3, size // 3, size // 3)
        painter.end()
    return pm


def _current_color(role: str) -> str:
    # An explicit hex color (e.g. "#FFFFFF") is used as-is; otherwise *role*
    # names a palette entry that follows the active theme.
    if role.startswith("#"):
        return role
    pal = theme_mod.palette(get_settings().get("theme", "dark"))
    return pal.get(role, pal["text"])


def pixmap(name: str, size: int = 20, role: str = "text") -> QPixmap:
    return _pixmap(name, _current_color(role), size)


def icon(name: str, size: int = 20, role: str = "text") -> QIcon:
    """Return a themed :class:`QIcon` for *name* (``role`` picks the palette
    color: ``text``, ``accent``, ``danger``, ``muted`` ...)."""
    return QIcon(pixmap(name, size, role))


# --- Theme-aware icon registry ----------------------------------------------
# Icons are tinted with the active theme's color at creation time, so they must
# be re-tinted when the theme changes — otherwise dark-theme (near-white) icons
# stay invisible on the light toolbar, and vice-versa. Widgets register a setter
# via themed(); refresh_theme_icons() re-applies them all on a theme switch.
_icon_refreshers: list = []


def themed(setter, name: str, size: int = 20, role: str = "text"):
    """Apply icon *name* through *setter*(QIcon) now, and re-apply it on every
    theme change. *setter* is typically ``button.setIcon`` / ``action.setIcon``,
    or a small lambda for ``QTabWidget.setTabIcon``."""
    def apply() -> None:
        setter(icon(name, size, role))
    apply()
    _icon_refreshers.append(apply)


def refresh_theme_icons() -> None:
    """Re-tint every registered icon for the current theme, dropping any whose
    target widget has since been deleted."""
    alive = []
    for apply in _icon_refreshers:
        try:
            apply()
            alive.append(apply)
        except RuntimeError:
            pass  # underlying C/C++ object was deleted
    _icon_refreshers[:] = alive
