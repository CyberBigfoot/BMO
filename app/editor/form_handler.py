"""AcroForm support — list, fill, reset, and import/export form-field data.

XFA forms are not interactively editable here (they are rare and largely
deprecated); BMO renders their background and edits any AcroForm fields present.
"""
from __future__ import annotations

import json
from pathlib import Path

import fitz

from app.state.document_state import DocumentState

_WIDGET_TYPE_NAMES = {
    fitz.PDF_WIDGET_TYPE_TEXT: "text",
    fitz.PDF_WIDGET_TYPE_CHECKBOX: "checkbox",
    fitz.PDF_WIDGET_TYPE_RADIOBUTTON: "radio",
    fitz.PDF_WIDGET_TYPE_COMBOBOX: "combo",
    fitz.PDF_WIDGET_TYPE_LISTBOX: "list",
    fitz.PDF_WIDGET_TYPE_SIGNATURE: "signature",
    fitz.PDF_WIDGET_TYPE_BUTTON: "button",
}


def has_forms(doc: fitz.Document) -> bool:
    try:
        return bool(doc.is_form_pdf)
    except Exception:
        return False


def list_fields(doc: fitz.Document) -> list[dict]:
    fields: list[dict] = []
    for pno in range(doc.page_count):
        for w in doc[pno].widgets() or []:
            fields.append({
                "page": pno,
                "name": w.field_name or "",
                "type": _WIDGET_TYPE_NAMES.get(w.field_type, "other"),
                "value": w.field_value,
                "options": list(getattr(w, "choice_values", []) or []),
            })
    return fields


def set_field(state: DocumentState, page: int, name: str, value) -> bool:
    if not any(w.field_name == name for w in state.doc[page].widgets() or []):
        return False
    from app.editor.form_automation import fill
    data = fill(state.snapshot(), {name: value})
    state.begin_edit()
    state.swap_doc_bytes(data)
    state.mark_modified()
    return True


def reset_form(state: DocumentState) -> None:
    state.begin_edit()
    for pno in range(state.page_count):
        for w in state.doc[pno].widgets() or []:
            try:
                if w.field_type == fitz.PDF_WIDGET_TYPE_CHECKBOX:
                    w.field_value = False
                elif w.field_type in (fitz.PDF_WIDGET_TYPE_TEXT,
                                      fitz.PDF_WIDGET_TYPE_COMBOBOX,
                                      fitz.PDF_WIDGET_TYPE_LISTBOX):
                    w.field_value = ""
                else:
                    continue
                w.update()
            except Exception:
                continue
    state.mark_modified()


def export_data(doc: fitz.Document) -> dict[str, object]:
    data: dict[str, object] = {}
    for f in list_fields(doc):
        if f["type"] not in ("button", "signature") and f["name"]:
            data[f["name"]] = f["value"]
    return data


def export_json(doc: fitz.Document, path: str | Path) -> Path:
    path = Path(path)
    path.write_text(json.dumps(export_data(doc), indent=2, ensure_ascii=False),
                    encoding="utf-8")
    return path


def export_xml(doc: fitz.Document, path: str | Path) -> Path:
    path = Path(path)
    from xml.sax.saxutils import escape, quoteattr
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', "<fields>"]
    for name, value in export_data(doc).items():
        lines.append(f"  <field name={quoteattr(str(name))}>{escape(str(value))}</field>")
    lines.append("</fields>")
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def export_fdf(doc: fitz.Document, path: str | Path) -> Path:
    path = Path(path)
    parts = ["%FDF-1.2", "1 0 obj", "<< /FDF << /Fields ["]
    for name, value in export_data(doc).items():
        parts.append(f"<< /T {fitz.get_pdf_str(name)} /V {fitz.get_pdf_str(str(value))} >>")
    parts += ["] >> >>", "endobj", "trailer", "<< /Root 1 0 R >>", "%%EOF"]
    path.write_text("\n".join(parts), encoding="latin-1")
    return path


def import_data(state: DocumentState, data: dict) -> int:
    from app.editor.form_automation import fill, values
    known = values(state.doc)
    supplied = {key: value for key, value in data.items() if key in known}
    if not supplied:
        return 0
    result = fill(state.snapshot(), supplied)
    state.begin_edit()
    state.swap_doc_bytes(result)
    state.mark_modified()
    return len(supplied)


def import_json(state: DocumentState, path: str | Path) -> int:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("Form data JSON must be an object of name → value.")
    return import_data(state, data)


def _read_fdf_fields(items, data, prefix="", depth=0):
    if depth > 64:
        raise ValueError("FDF field nesting exceeds the supported depth.")
    for i in range(items.pdf_array_len()):
        field = items.pdf_array_get(i)
        name = field.pdf_dict_gets("T").pdf_to_text_string()
        full_name = ".".join(part for part in (prefix, name) if part)
        value = field.pdf_dict_gets("V")
        if value.pdf_is_string():
            data[full_name] = value.pdf_to_text_string()
        elif value.pdf_is_name():
            data[full_name] = value.pdf_to_name()
        elif not value.pdf_is_null():
            raise ValueError(f"Unsupported FDF field value for {full_name}.")
        children = field.pdf_dict_gets("Kids")
        if children.pdf_is_array():
            _read_fdf_fields(children, data, full_name, depth + 1)


def import_file(state: DocumentState, path: str | Path) -> int:
    path = Path(path)
    if path.suffix.lower() == ".json":
        return import_json(state, path)
    if path.suffix.lower() == ".xml":
        from xml.etree import ElementTree
        root = ElementTree.parse(path).getroot()
        if root.tag != "fields":
            raise ValueError("Expected an XML form with a fields element.")
        return import_data(state, {field.attrib["name"]: field.text or ""
                                   for field in root.findall("field")})
    if path.suffix.lower() != ".fdf":
        raise ValueError("Choose a JSON, XML, or FDF form data file.")
    with fitz.open(stream=path.read_bytes(), filetype="pdf") as doc:
        trailer = fitz.mupdf.pdf_document_from_fz_document(doc.this).pdf_trailer()
        fields = trailer.pdf_dict_getp("Root/FDF/Fields")
        if not fields.pdf_is_array():
            raise ValueError("Expected an FDF fields array.")
        data = {}
        _read_fdf_fields(fields, data)
    return import_data(state, data)
