"""PDF structure-tree editing. Tagging does not itself certify PDF/UA compliance."""
from __future__ import annotations
import io
from pypdf import PdfReader, PdfWriter
from pypdf.generic import (DictionaryObject as Dict, NameObject as Name, ArrayObject as Array,
    NumberObject as Num, TextStringObject as Text, BooleanObject, ContentStream)

ROLES = ("Document", "Part", "Art", "Sect", "Div", "BlockQuote", "Caption", "TOC", "TOCI", "Index", "NonStruct", "Private", "H", "P", "H1", "H2", "H3", "H4", "H5", "H6", "Span", "Figure",
         "Table", "TR", "TH", "TD", "L", "LI", "Lbl", "LBody", "Link", "Form", "Annot", "Note", "Reference", "BibEntry", "Code", "Quote", "THead", "TBody", "TFoot", "Ruby", "RB", "RT", "RP", "Warichu", "WT", "WP", "Formula")


def _kids(node):
    value = node.get("/K", [])
    value = value.get_object() if hasattr(value, "get_object") else value
    return list(value) if isinstance(value, (list, Array)) else [value]


def _resolve(root, path):
    node = root
    for index in path:
        node = _kids(node)[index].get_object()
    return node


def _write(writer):
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def inspect(data):
    reader = PdfReader(io.BytesIO(data))
    root = reader.trailer["/Root"].get("/StructTreeRoot")
    if not root:
        return []
    page_ids = {p.indirect_reference.idnum: i+1 for i,p in enumerate(reader.pages)}
    records, visited = [], set()
    def walk(node, path):
        if len(records) > 10000:
            raise ValueError("Structure tree exceeds the editor's 10,000-element limit.")
        for index, child in enumerate(_kids(node)):
            value = child.get_object() if hasattr(child,"get_object") else child
            if not isinstance(value, Dict) or value.get("/Type") != "/StructElem":
                continue
            identity = id(value)
            if identity in visited:
                continue
            visited.add(identity)
            pg = value.get("/Pg")
            attrs = value.get("/A", {})
            attrs = attrs.get_object() if hasattr(attrs,"get_object") else attrs
            records.append({"path": path+(index,), "role": str(value.get("/S", "/P"))[1:],
                "title": str(value.get("/T", "")), "alt": str(value.get("/Alt", "")),
                "actual": str(value.get("/ActualText", "")), "page": page_ids.get(getattr(pg,"idnum",None)),
                "scope": str(attrs.get("/Scope", ""))[1:] if isinstance(attrs,Dict) else ""})
            walk(value,path+(index,))
    walk(root.get_object(),())
    return records


def update_tag(data, path, *, role, title="", alt="", actual="", scope=""):
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
    node = _resolve(writer._root_object["/StructTreeRoot"], path)
    if (role not in ROLES and role != str(node.get("/S", ""))[1:]) or scope not in ("", "Row", "Column", "Both"):
        raise ValueError("Choose a supported structure role and table-header scope.")
    node[Name("/S")] = Name("/"+role)
    for key, value in (("/T",title),("/Alt",alt),("/ActualText",actual)):
        if value:
            node[Name(key)] = Text(value)
        else:
            node.pop(key,None)
    old = node.get("/A")
    attrs = old.get_object() if hasattr(old,"get_object") else old
    if not scope:
        for attr in attrs if isinstance(attrs, Array) else [attrs]:
            attr = attr.get_object() if hasattr(attr,"get_object") else attr
            if isinstance(attr, Dict) and attr.get("/O") == "/Table":
                attr.pop("/Scope", None)
    if scope:
        if role != "TH":
            raise ValueError("Header scope applies to TH table-header cells.")
        new = Dict({Name("/O"):Name("/Table"),Name("/Scope"):Name("/"+scope)})
        if isinstance(attrs, Array):
            attrs[:] = [a for a in attrs if a.get_object().get("/O") != "/Table"]+[new]
        elif isinstance(attrs, Dict) and attrs.get("/O") != "/Table":
            node[Name("/A")] = Array([attrs,new])
        else:
            node[Name("/A")] = new
    return _write(writer)


def move_tag(data, path, delta):
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
    parent = _resolve(writer._root_object["/StructTreeRoot"], path[:-1])
    children = _kids(parent)
    index = path[-1]
    target = index+delta
    if not 0 <= target < len(children):
        return data
    children[index],children[target] = children[target],children[index]
    parent[Name("/K")] = Array(children)
    return _write(writer)


def group_tags(data, paths, role):
    if role not in ("Sect","Table","TR","L","LI") or not paths:
        raise ValueError("Select sibling tags and a container role.")
    parent_path = paths[0][:-1]
    if any(path[:-1] != parent_path for path in paths):
        raise ValueError("Grouped tags must have the same parent.")
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
    parent = _resolve(writer._root_object["/StructTreeRoot"],parent_path)
    children = _kids(parent)
    indices = sorted({path[-1] for path in paths})
    group = Dict({Name("/Type"):Name("/StructElem"),Name("/S"):Name("/"+role),
                  Name("/P"):parent.indirect_reference,Name("/K"):Array([children[i] for i in indices])})
    ref = writer._add_object(group)
    for index in indices:
        children[index].get_object()[Name("/P")] = ref
    remaining = [child for index,child in enumerate(children) if index not in indices]
    remaining.insert(indices[0],ref)
    parent[Name("/K")] = Array(remaining)
    return _write(writer)


def add_basic_tags(data, *, language="en-US", title=""):
    """Tag text objects and images for subsequent human structure remediation."""
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(data)))
    if writer._root_object.get("/StructTreeRoot"):
        raise ValueError("This PDF already has a structure tree. Edit its existing tags.")
    root = Dict({Name("/Type"):Name("/StructTreeRoot")})
    root_ref = writer._add_object(root)
    document = Dict({Name("/Type"):Name("/StructElem"),Name("/S"):Name("/Document"),Name("/P"):root_ref})
    document_ref = writer._add_object(document)
    root[Name("/K")] = Array([document_ref])
    sections, parent_nums = Array(), Array()
    annotation_parent = len(writer.pages)
    for page_number,page in enumerate(writer.pages):
        section = Dict({Name("/Type"):Name("/StructElem"),Name("/S"):Name("/Sect"),
                        Name("/P"):document_ref,Name("/Pg"):page.indirect_reference})
        section_ref = writer._add_object(section)
        sections.append(section_ref)
        children, parents, operations = Array(), Array(), []
        stream = page.get_contents()
        source_ops = stream.operations if stream is not None else []
        if any(op in (b"BDC", b"BMC", b"EMC") for _,op in source_ops):
            raise ValueError(f"Page {page_number+1} already has marked content. Automatic tagging requires an unmarked source.")
        in_text = False
        mcid = 0
        def element(role, identifier):
            node = Dict({Name("/Type"):Name("/StructElem"),Name("/S"):Name("/"+role),
                         Name("/P"):section_ref,Name("/Pg"):page.indirect_reference,Name("/K"):Num(identifier),
                         Name("/T"):Text(f"{role} {identifier+1}")})
            ref = writer._add_object(node)
            children.append(ref)
            parents.append(ref)
        for operands,op in source_ops:
            if op == b"BT":
                if in_text:
                    raise ValueError("Malformed nested text objects cannot be tagged safely.")
                in_text = True
                element("P", mcid)
                operations.append(([Name("/P"),Dict({Name("/MCID"):Num(mcid)})],b"BDC"))
                mcid += 1
            if in_text:
                operations.append((operands,op))
                if op == b"ET":
                    operations.append(([],b"EMC"))
                    in_text = False
            elif op in (b"Do", b"INLINE IMAGE"):
                if op == b"Do":
                    resources = page.get("/Resources", {}).get_object()
                    obj = resources.get("/XObject", {}).get_object().get(operands[0])
                    if obj and obj.get_object().get("/Subtype") == "/Form":
                        raise ValueError(f"Page {page_number+1} contains nested form content. It needs a structure-aware authoring tool before automatic tagging.")
                element("Figure",mcid)
                operations.extend([([Name("/Figure"),Dict({Name("/MCID"):Num(mcid)})],b"BDC"),
                                   (operands,op),([],b"EMC")])
                mcid += 1
            else:
                operations.extend([([Name("/Artifact")],b"BMC"),(operands,op),([],b"EMC")])
        if in_text:
            raise ValueError("Unclosed text object cannot be tagged safely.")
        new_stream = ContentStream(None,writer)
        new_stream.operations = operations
        page[Name("/Contents")] = writer._add_object(new_stream)
        page[Name("/StructParents")] = Num(page_number)
        page[Name("/Tabs")] = Name("/S")
        for annotation in page.get("/Annots", []):
            obj = annotation.get_object()
            role = "Form" if obj.get("/Subtype") == "/Widget" else "Link" if obj.get("/Subtype") == "/Link" else "Annot"
            tag = Dict({Name("/Type"):Name("/StructElem"),Name("/S"):Name("/"+role),Name("/P"):section_ref,
                Name("/Pg"):page.indirect_reference,Name("/K"):Dict({Name("/Type"):Name("/OBJR"),Name("/Obj"):annotation,Name("/Pg"):page.indirect_reference})})
            ref = writer._add_object(tag)
            children.append(ref)
            obj[Name("/StructParent")] = Num(annotation_parent)
            parent_nums.extend([Num(annotation_parent),ref])
            annotation_parent += 1
        section[Name("/K")] = children
        parent_nums.extend([Num(page_number),parents])
    # Number trees require ascending keys.
    pairs = sorted(zip(parent_nums[::2],parent_nums[1::2]),key=lambda p:int(p[0]))
    root[Name("/ParentTree")] = writer._add_object(Dict({Name("/Nums"):Array([v for pair in pairs for v in pair])}))
    root[Name("/ParentTreeNextKey")] = Num(annotation_parent)
    document[Name("/K")] = sections
    writer._root_object[Name("/StructTreeRoot")] = root_ref
    writer._root_object[Name("/MarkInfo")] = Dict({Name("/Marked"):BooleanObject(True)})
    writer._root_object[Name("/Lang")] = Text(language)
    if title:
        writer.add_metadata({"/Title":title})
    return _write(writer)
