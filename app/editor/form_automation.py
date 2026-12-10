"""Form detection, safe calculations, validation, radio groups and tab order."""
from __future__ import annotations
import ast
import datetime
import io
import json
import math
import re
import operator
import fitz


def rules(doc):
    kind, value = doc.xref_get_key(doc.pdf_catalog(), "BMOFormRules")
    if kind == "string":
        try:
            data = json.loads(value)
            return data if isinstance(data, dict) else {}
        except ValueError:
            pass
    return {}


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}
# Beyond 15 decimal places a double has no digits left to round.
_ROUND_DIGITS = 15


def calculate(expression, values):
    if len(expression) > 2000:
        raise ValueError("Calculation is too long.")
    tree = ast.parse(expression, mode="eval")
    if sum(1 for _ in ast.walk(tree)) > 200:
        raise ValueError("Calculation is too complex.")

    def visit(node):
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](visit(node.left), visit(node.right))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return -visit(node.operand) if isinstance(node.op, ast.USub) else visit(node.operand)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
            if node.func.id == "field" and len(node.args) == 1 and isinstance(node.args[0], ast.Constant):
                name = node.args[0].value
                if name not in values:
                    raise ValueError(f"Unknown field: {name}")
                return float(values[name] or 0)
            if node.func.id in ("min", "max", "round") and 1 <= len(node.args) <= 10:
                args = [visit(a) for a in node.args]
                if node.func.id == "round":
                    if len(args) > 2:
                        raise ValueError("round accepts one or two arguments.")
                    digits = args[1] if len(args) == 2 else 0
                    # Formulas come from the PDF. round(1, -999999999) would
                    # make Python build 10**999999999 and freeze the window.
                    if not (isinstance(digits, (int, float)) and math.isfinite(digits)
                            and digits == int(digits) and -_ROUND_DIGITS <= digits <= _ROUND_DIGITS):
                        raise ValueError(f"round digits must be a whole number from "
                                         f"-{_ROUND_DIGITS} to {_ROUND_DIGITS}.")
                    return round(args[0], int(digits))
                return (min if node.func.id == "min" else max)(args)
        raise ValueError('Use numbers, + - * /, min, max, round and field("Name") in calculations.')

    try:
        value = float(visit(tree.body))
    except ZeroDivisionError as exc:
        raise ValueError("The calculation divides by zero.") from exc
    except OverflowError as exc:
        raise ValueError("The calculation's result is too large.") from exc
    except TypeError as exc:
        raise ValueError("The calculation uses something that isn't a number.") from exc
    if not math.isfinite(value) or abs(value) > 1e100:
        raise ValueError("Calculation is outside the supported numeric range.")
    return value


def validate_value(name, value, rule):
    text = "" if value is None or value is False else str(value).strip()
    if rule.get("required") and text in ("", "Off"):
        raise ValueError(f"{name}: a value is required.")
    if not text:
        return
    if rule.get("kind") == "number":
        try:
            number = float(text)
            if not math.isfinite(number):
                raise ValueError()
        except ValueError:
            raise ValueError(f"{name}: enter a finite number.") from None
    elif rule.get("kind") == "date":
        try:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
                raise ValueError()
            datetime.date.fromisoformat(text)
        except ValueError:
            raise ValueError(f"{name}: enter a date as YYYY-MM-DD.") from None


def _ordered_rules(config):
    result, active, done = [], set(), set()

    def visit(name):
        if name in active:
            raise ValueError("Circular form calculation: " + name)
        if name in done:
            return
        active.add(name)
        expr = config[name].get("formula", "").strip()
        if expr:
            for node in ast.walk(ast.parse(expr, mode="eval")):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "field":
                    if len(node.args) == 1 and isinstance(node.args[0], ast.Constant):
                        dep = node.args[0].value
                        if dep in config:
                            visit(dep)
        active.remove(name)
        done.add(name)
        result.append(name)
    for name in config:
        visit(name)
    return result


def radio_options(widget):
    return [re.sub(rb"#([0-9A-Fa-f]{2})", lambda m: bytes([int(m[1], 16)]),
                   key.encode("utf-8")).decode("utf-8", "replace")
            for key in widget.button_states().get("normal", [])]


def values(doc):
    out = {}
    for page in doc:
        for w in page.widgets() or []:
            if w.field_type not in (fitz.PDF_WIDGET_TYPE_SIGNATURE, fitz.PDF_WIDGET_TYPE_BUTTON):
                value = w.field_value
                if w.field_type == fitz.PDF_WIDGET_TYPE_RADIOBUTTON:
                    if value in (False, "Off", ""):
                        out.setdefault(w.field_name, "Off")
                        continue
                out[w.field_name] = value
    return out


def fill(data, supplied, *, config=None, partial=False):
    with fitz.open(stream=data, filetype="pdf") as doc:
        config = rules(doc) if config is None else config
        vals = values(doc)
        original_values = dict(vals)
        unknown = set(supplied) - set(vals)
        if unknown:
            raise ValueError("Unknown form fields: " + ", ".join(sorted(unknown)))
        vals.update(supplied)
        for name in _ordered_rules(config):
            rule = config[name]
            if rule.get("formula", "").strip():
                value = calculate(rule["formula"], vals)
                vals[name] = f"{value:.10g}"
            # Profile filling is one step in completing a form. Validate the
            # approved entries and calculated results while leaving other fields alone.
            if not partial or name in supplied or rule.get("formula", "").strip():
                validate_value(name, vals.get(name, ""), rule)
        changed = {name for name, value in vals.items() if value != original_values.get(name)}
        if not changed:
            return data
        for page in doc:
            for w in page.widgets() or []:
                if w.field_name not in changed:
                    continue
                if w.field_type == fitz.PDF_WIDGET_TYPE_RADIOBUTTON:
                    # Radio parents own the group value; set all appearances consistently below.
                    continue
                w.field_value = vals[w.field_name]
                w.update()
        for page in doc:
            for w in page.widgets() or []:
                if w.field_type != fitz.PDF_WIDGET_TYPE_RADIOBUTTON or w.field_name not in changed:
                    continue
                value = str(vals.get(w.field_name, "Off"))
                states = radio_options(w)
                if value != "Off" and not any(value in radio_options(s)
                        for p in doc for s in p.widgets() or [] if s.field_name == w.field_name):
                    raise ValueError(f"{w.field_name}: unknown radio option.")
                from pypdf.generic import NameObject
                token = NameObject("/" + (value if value in states else "Off")).write_to_stream
                stream = io.BytesIO()
                token(stream)
                doc.xref_set_key(w.xref, "AS", stream.getvalue().decode("ascii"))
                parent = doc.xref_get_key(w.xref, "Parent")
                if parent[0] == "xref":
                    stream = io.BytesIO()
                    NameObject("/" + value).write_to_stream(stream)
                    doc.xref_set_key(int(parent[1].split()[0]), "V", stream.getvalue().decode("ascii"))
        return doc.tobytes(garbage=3, deflate=True)


def save_rules(data, config):
    _ordered_rules(config)
    with fitz.open(stream=data, filetype="pdf") as doc:
        existing = values(doc)
        previous_rules = rules(doc)
        for name, rule in config.items():
            if name not in existing:
                raise ValueError("Unknown field: " + name)
            if rule.get("formula", "").strip():
                # Validate grammar/references using nonzero sample inputs.
                calculate(rule["formula"], {n: 1 for n in existing})
        doc.xref_set_key(doc.pdf_catalog(), "BMOFormRules", fitz.get_pdf_str(json.dumps(config)))
        for page in doc:
            for w in page.widgets() or []:
                if w.field_name in config:
                    rule = config[w.field_name]
                    w.field_flags = (w.field_flags | 2) if rule.get("required") else (w.field_flags & ~2)
                    if rule.get("formula", "").strip():
                        w.field_flags |= 1
                    elif previous_rules.get(w.field_name, {}).get("formula", "").strip():
                        w.field_flags &= ~1
                    w.update()
        return doc.tobytes(garbage=3, deflate=True)


def detect_fields(doc):
    """Conservative candidates from empty vector boxes and underlines."""
    found = []
    for page in doc:
        existing = [w.rect for w in page.widgets() or []]
        words = page.get_text("words")
        candidates = []
        for drawing in page.get_drawings():
            for item in drawing["items"]:
                if item[0] == "re":
                    r = fitz.Rect(item[1])
                    if 9 <= r.width <= 450 and 9 <= r.height <= 45:
                        candidates.append((r, "checkbox" if r.width <= 24 and r.height <= 24 else "text"))
                elif item[0] == "l":
                    a, b = item[1:3]
                    if abs(a.y-b.y) < .5 and 40 <= abs(a.x-b.x) <= 450:
                        candidates.append((fitz.Rect(min(a.x,b.x), a.y-18, max(a.x,b.x), a.y), "text"))
        for rect, kind in candidates:
            if any(rect.intersects(r) for r in existing) or any(rect.contains(fitz.Rect(w[:4])) for w in words):
                continue
            labels = [w for w in words if w[2] <= rect.x0+2 and abs(w[3]-rect.y1) < 22]
            label = " ".join(w[4] for w in sorted(labels, key=lambda w:w[0]))[-80:].strip(" :")
            found.append({"page": page.number, "rect": tuple(rect), "kind": kind,
                          "name": label or f"Field_{len(found)+1}"})
            existing.append(rect)
    return found


def add_detected(data, candidates):
    from app.state.document_state import DocumentState
    from app.editor.form_designer import add_field
    state = DocumentState()
    state.load_bytes(data)
    try:
        for c in candidates:
            add_field(state, c["page"], fitz.Rect(c["rect"]), c["kind"], c["name"])
        return state.snapshot()
    finally:
        state.close()


def reorder_fields(data, page_index, xrefs):
    with fitz.open(stream=data, filetype="pdf") as doc:
        page = doc[page_index]
        current = [w.xref for w in page.widgets() or []]
        if sorted(xrefs) != sorted(current):
            raise ValueError("Tab order must contain every field on this page exactly once.")
        all_annots = [item[0] for item in page.annot_xrefs()]
        ordered = [x for x in all_annots if x not in current] + list(xrefs)
        doc.xref_set_key(page.xref, "Annots", "[" + " ".join(f"{x} 0 R" for x in ordered) + "]")
        doc.xref_set_key(page.xref, "Tabs", "null")
        return doc.tobytes(garbage=3, deflate=True)


def add_radio_group(data, page_index, name, options, rect):
    """Author a real shared-parent AcroForm radio group, one row per option."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import (DictionaryObject, NameObject, ArrayObject, NumberObject, TextStringObject)
    if len(options) < 2 or len(set(options)) != len(options) or any(not x.strip() for x in options):
        raise ValueError("A radio group needs at least two distinct option labels.")
    with fitz.open(stream=data, filetype="pdf") as doc:
        if name in values(doc):
            raise ValueError("A field with this name already exists.")
        page = doc[page_index]
        r = fitz.Rect(rect)
        row_height = r.height / len(options)
        if row_height < 16 or not (page.rect * page.derotation_matrix).contains(r):
            raise ValueError("Allow at least 16 points of height per radio option within the page.")
        names = []
        for i, option in enumerate(options):
            w = fitz.Widget()
            w.field_type = fitz.PDF_WIDGET_TYPE_CHECKBOX
            w.field_name = f"__bmo_radio_{i}_{name}"
            names.append(w.field_name)
            w.rect = fitz.Rect(r.x0, r.y0+i*row_height, r.x0+12, r.y0+i*row_height+12)
            page.add_widget(w)
            page.insert_text((r.x0+18, r.y0+i*row_height+10), option, fontsize=10)
        writer = PdfWriter(clone_from=PdfReader(io.BytesIO(doc.tobytes())))
    fields = writer._root_object["/AcroForm"]["/Fields"]
    children = [ref for n in names for ref in fields if ref.get_object().get("/T") == n]
    parent = DictionaryObject({NameObject("/FT"): NameObject("/Btn"), NameObject("/T"): TextStringObject(name),
        NameObject("/Ff"): NumberObject(32768), NameObject("/V"): NameObject("/Off"),
        NameObject("/Kids"): ArrayObject(children)})
    parent_ref = writer._add_object(parent)
    for ref, option in zip(children, options):
        child = ref.get_object()
        for key in ("/T", "/FT", "/Ff", "/V"):
            child.pop(key, None)
        child[NameObject("/Parent")] = parent_ref
        ap = child["/AP"]["/N"]
        on = next(k for k in ap if k != "/Off")
        ap[NameObject("/" + option)] = ap.pop(on)
    writer._root_object["/AcroForm"][NameObject("/Fields")] = ArrayObject(
        [ref for ref in fields if ref not in children] + [parent_ref])
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()
