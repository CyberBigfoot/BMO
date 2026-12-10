"""Create and delete AcroForm fields (the counterpart of form_handler, which
fills them). Field geometry is expected in unrotated page coordinates, the
same convention the annotation helpers use."""
from __future__ import annotations

import fitz

from app.state.document_state import DocumentState

FIELD_KINDS = {
    "text": fitz.PDF_WIDGET_TYPE_TEXT,
    "checkbox": fitz.PDF_WIDGET_TYPE_CHECKBOX,
    "dropdown": fitz.PDF_WIDGET_TYPE_COMBOBOX,
    "signature": fitz.PDF_WIDGET_TYPE_SIGNATURE,
}

KIND_LABELS = {
    "radio": "Radio group",
    "text": "Text field",
    "checkbox": "Checkbox",
    "dropdown": "Dropdown",
    "signature": "Signature field",
}


def _existing_names(doc: fitz.Document) -> set[str]:
    names: set[str] = set()
    for page in doc:
        for w in page.widgets() or []:
            if w.field_name:
                names.add(w.field_name)
    return names


def unique_name(doc: fitz.Document, base: str) -> str:
    base = (base or "Field").strip() or "Field"
    names = _existing_names(doc)
    if base not in names:
        return base
    n = 2
    while f"{base}_{n}" in names:
        n += 1
    return f"{base}_{n}"


def add_field(state: DocumentState, page_index: int, rect: fitz.Rect,
              kind: str, name: str, options: list[str] | None = None) -> str:
    """Add an AcroForm field; returns the (de-duplicated) field name."""
    ftype = FIELD_KINDS.get(kind)
    if ftype is None:
        raise ValueError(f"Unknown field type: {kind}")
    rect = fitz.Rect(rect)
    rect.normalize()
    if rect.width < 8 or rect.height < 8:
        raise ValueError("The field area is too small.")
    name = unique_name(state.doc, name)

    widget = fitz.Widget()
    widget.field_name = name
    widget.field_type = ftype
    widget.rect = rect
    widget.border_color = (0.55, 0.62, 0.75)
    widget.fill_color = (0.97, 0.98, 1.0)
    if kind == "text":
        widget.field_value = ""
        widget.text_fontsize = max(8.0, min(14.0, rect.height * 0.55))
    elif kind == "dropdown":
        opts = [o for o in (options or []) if o.strip()]
        if not opts:
            raise ValueError("A dropdown needs at least one option.")
        widget.choice_values = opts
        widget.field_value = opts[0]

    state.begin_edit()
    page = state.doc[page_index]
    page.add_widget(widget)
    state.mark_modified()
    return name


def field_at(page: fitz.Page, point: fitz.Point):
    """The form widget whose rectangle contains *point*, or ``None``."""
    hit = None
    for w in page.widgets() or []:
        if w.rect.contains(point):
            hit = w
    return hit


def delete_field_at(state: DocumentState, page_index: int,
                    point: fitz.Point) -> str | None:
    """Delete the field under *point*; returns its name if one was removed."""
    page = state.doc[page_index]
    widget = field_at(page, point)
    if widget is None:
        return None
    name = widget.field_name or "(unnamed)"
    state.begin_edit()
    page.delete_widget(widget)
    state.mark_modified()
    return name
