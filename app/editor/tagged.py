"""Keep accessibility tags attached to text that is edited.

Tagged PDFs (nearly everything exported from Word, Google Docs or InDesign) link
structure elements to numbered pieces of page content. When a paragraph is
replaced, its new text gets a number of its own and joins the same element, so
screen readers still find it in the right place.
"""
from __future__ import annotations

import re

import fitz

_TOKEN = re.compile(r"\d+\s+\d+\s+R|<<|>>|\[|\]|/[^\s/<>\[\]()]+|null|-?\d+(?:\.\d+)?|\((?:\\.|[^\\)])*\)|<[0-9A-Fa-f\s]*>")


def is_tagged(doc: fitz.Document) -> bool:
    return doc.xref_get_key(doc.pdf_catalog(), "StructTreeRoot")[0] != "null"


def array_items(array: str) -> list[str]:
    """Top-level entries of a PDF array, as source text."""
    out, depth, start = [], 0, 0
    inner = array.strip()[1:-1]
    for match in _TOKEN.finditer(inner):
        token = match.group()
        if token in ("<<", "["):
            if depth == 0:
                start = match.start()
            depth += 1
        elif token in (">>", "]"):
            depth -= 1
            if depth == 0:
                out.append(inner[start:match.end()])
        elif depth == 0:
            out.append(token)
    return out


def shown_by_mark(doc: fitz.Document, page: fitz.Page) -> dict[int, int]:
    """How many string bytes each marked-content number shows."""
    from pypdf.generic import ContentStream, DecodedStreamObject
    source = DecodedStreamObject()
    source.set_data(page.read_contents())
    counts: dict[int, int] = {}
    stack: list[int | None] = []
    named = _named_properties(doc, page)
    for operands, operator in ContentStream(source, None).operations:
        if operator in (b"BDC", b"BMC"):
            mark = None
            if operator == b"BDC" and len(operands) == 2:
                props = operands[1]
                if hasattr(props, "get"):
                    mark = props.get("/MCID")
                else:
                    mark = named.get(str(props))
            stack.append(int(mark) if mark is not None else (stack[-1] if stack else None))
            if stack[-1] is not None:
                counts.setdefault(stack[-1], 0)
        elif operator == b"EMC":
            if stack:
                stack.pop()
        elif operator in (b"Tj", b"'", b'"', b"TJ") and stack and stack[-1] is not None and operands:
            text = operands[-1]
            parts = text if isinstance(text, list) else [text]
            counts[stack[-1]] += sum(len(getattr(p, "original_bytes", p)) for p in parts
                                     if isinstance(p, (str, bytes)))
    return counts


def _named_properties(doc, page) -> dict[str, int]:
    out = {}
    kind, value = doc.xref_get_key(page.xref, "Resources/Properties")
    if kind == "xref":
        xref = int(value.split()[0])
        names = doc.xref_get_keys(xref)
        lookup = lambda name: doc.xref_get_key(xref, f"{name}/MCID")
    elif kind == "dict":
        names = re.findall(r"/([^\s/<>\[\]()]+)\s+(?:\d+\s+\d+\s+R|<<)", value)
        lookup = lambda name: doc.xref_get_key(page.xref, f"Resources/Properties/{name}/MCID")
    else:
        return out
    for name in names:
        kind, value = lookup(name)
        if kind == "int":
            out["/" + name] = int(value)
    return out


def _parent_entry(doc, page):
    """(array holder xref, key, items) of the page's entry in the parent tree."""
    kind, value = doc.xref_get_key(page.xref, "StructParents")
    if kind != "int":
        return None
    number = int(value)
    kind, value = doc.xref_get_key(doc.pdf_catalog(), "StructTreeRoot")
    if kind != "xref":
        return None
    root = int(value.split()[0])
    kind, value = doc.xref_get_key(root, "ParentTree")
    nodes = [(int(value.split()[0]), "")] if kind == "xref" else [(root, "ParentTree/")]
    seen = set()
    while nodes:
        xref, prefix = nodes.pop()
        if (xref, prefix) in seen:
            continue
        seen.add((xref, prefix))
        kind, nums = doc.xref_get_key(xref, prefix + "Nums")
        if kind == "xref":
            holder = int(nums.split()[0])
            nums = doc.xref_object(holder, compressed=True)
            kind = "array"
        if kind == "array":
            entries = array_items(nums)
            for key, item in zip(entries[::2], entries[1::2]):
                if key.lstrip("-").isdecimal() and int(key) == number and item.endswith("R"):
                    holder = int(item.split()[0])
                    return holder, array_items(doc.xref_object(holder, compressed=True))
        kind, kids = doc.xref_get_key(xref, prefix + "Kids")
        if kind == "array":
            nodes += [(int(kid.split()[0]), "") for kid in array_items(kids) if kid.endswith("R")]
    return None


def attach(doc: fitz.Document, page: fitz.Page, old: int, taken) -> int | None:
    """Give new content a number and add it beside *old* in the same element."""
    entry = _parent_entry(doc, page)
    if entry is None:
        return None
    holder, parents = entry
    if old >= len(parents) or not parents[old].endswith("R"):
        return None
    element = int(parents[old].split()[0])
    new = max([len(parents) - 1, *taken]) + 1
    kind, value = doc.xref_get_key(element, "K")
    if kind == "xref":
        target = int(value.split()[0])
        kids = doc.xref_object(target, compressed=True).strip()
        if not kids.startswith("["):
            kids = f"[{value}]"
            target = None
    else:
        target, kids = None, value if kind == "array" else f"[{value}]"
    items = array_items(kids)
    out, placed = [], False
    for item in items:
        out.append(item)
        if not placed and item == str(old):
            out.append(str(new))
            placed = True
        elif not placed and item.startswith("<<") and re.search(rf"/MCID\s+{old}\b", item):
            out.append(f"<</Type/MCR/Pg {page.xref} 0 R/MCID {new}>>")
            placed = True
    if not placed:
        out.append(f"<</Type/MCR/Pg {page.xref} 0 R/MCID {new}>>")
    merged = "[" + " ".join(out) + "]"
    if target is not None:
        doc.update_object(target, merged)
    else:
        doc.xref_set_key(element, "K", merged)
    # Replacement text recorded for the old wording would override the new.
    for key in ("ActualText", "Alt", "E"):
        if doc.xref_get_key(element, key)[0] == "string":
            doc.xref_set_key(element, key, "null")
    parents += ["null"] * (new - len(parents)) + [f"{element} 0 R"]
    doc.update_object(holder, "[" + " ".join(parents) + "]")
    return new


def drop_empty_actual_text(page: fitz.Page) -> None:
    """Remove ActualText left on marked content whose text was deleted."""
    doc = page.parent
    pattern = re.compile(rb"/[^\s/<>\[\]()]+\s*<<(?:[^<>]|<[0-9A-Fa-f\s]*>|<<[^<>]*>>)*?/ActualText\s*(?:\((?:\\.|[^\\)])*\)|<[0-9A-Fa-f\s]*>)"
                         rb"(?:[^<>]|<[0-9A-Fa-f\s]*>)*?>>\s*BDC((?:(?!\bBDC\b|\bBMC\b|\bEMC\b).)*?)EMC", re.S)
    for xref in page.get_contents():
        data = doc.xref_stream(xref)
        if b"/ActualText" not in data:
            continue

        def clean(match):
            if re.search(rb"(?:Tj|TJ|'|\")\s", match.group(1)):
                return match.group(0)
            return re.sub(rb"/ActualText\s*(?:\((?:\\.|[^\\)])*\)|<[0-9A-Fa-f\s]*>)", b"", match.group(0))

        cleaned = pattern.sub(clean, data)
        if cleaned != data:
            doc.update_stream(xref, cleaned)
