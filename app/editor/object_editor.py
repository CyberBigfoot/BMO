"""Transactional geometry changes for placed PDF objects."""
import io
import fitz
from app.editor.content_editor import transform_image


def object_at(page, point, *, include_links=False):
    if include_links:
        for link in page.get_links():
            rect = fitz.Rect(link["from"]) * page.derotation_matrix
            if rect.contains(point):
                return {"kind": "link", "page": page.number, "xref": link["xref"], "rect": tuple(rect), "link": link}
    from app.editor.annotation_tools import annot_at
    hit = annot_at(page, point)
    if hit is not None:
        return {"kind": "annotation", "page": page.number, "xref": hit.xref, "rect": tuple(hit.rect), "name": hit.type[1]}
    from app.editor.content_editor import image_at
    try:
        image = image_at(page, point)
    except ValueError:
        return None
    if fitz.Rect(image["bbox"]).get_area() > page.rect.get_area() * .9:
        return None
    return {"kind": "image", "page": page.number, "xref": image["xref"], "rect": image["bbox"], "image": image}


def transform_object(data, obj, target):
    target = fitz.Rect(target)
    if obj["kind"] == "image":
        return transform_image(data, obj["page"], obj["image"], target)
    with fitz.open(stream=data, filetype="pdf") as doc:
        page = doc[obj["page"]]
        if target.is_empty or not (page.rect * page.derotation_matrix).contains(target):
            raise ValueError("The object must stay inside the page.")
        if obj["kind"] == "link":
            link = next((a for a in page.get_links() if a["xref"] == obj["xref"]), None)
            if link is None: raise ValueError("The selected link no longer exists.")
            link["from"] = target
            page.update_link(link)
        else:
            from pypdf.generic import ArrayObject, FloatObject, read_object
            annotation = page.load_annot(obj["xref"])
            original = annotation.rect
            sx, sy = target.width/original.width, target.height/original.height
            transform = fitz.Matrix(sx, 0, 0, sy, target.x0-original.x0*sx, target.y0-original.y0*sy)
            matrix = page.transformation_matrix * transform * ~page.transformation_matrix
            def coordinates(array):
                if any(isinstance(v, ArrayObject) for v in array):
                    return ArrayObject([coordinates(v) for v in array])
                if len(array) % 2: raise ValueError("This annotation has unsupported coordinate data.")
                result = ArrayObject()
                for i in range(0, len(array), 2):
                    p = fitz.Point(float(array[i]), float(array[i+1])) * matrix
                    result.extend([FloatObject(p.x), FloatObject(p.y)])
                return result
            for key in ("QuadPoints", "Vertices", "L", "InkList", "CL"):
                kind, raw = doc.xref_get_key(annotation.xref, key)
                if kind == "null": continue
                if kind != "array": raise ValueError("This annotation uses indirect coordinates. Edit its properties instead.")
                array = coordinates(read_object(io.BytesIO(raw.encode()), None))
                out = io.BytesIO(); array.write_to_stream(out)
                doc.xref_set_key(annotation.xref, key, out.getvalue().decode())
            # Keep the original appearance stream: PDF viewers map it into the
            # new annotation rectangle. This retains stamps, ink and fonts.
            rect = target * ~page.transformation_matrix
            doc.xref_set_key(annotation.xref, "Rect", "[" + " ".join(f"{v:.8f}" for v in rect) + "]")
        return doc.tobytes(garbage=4, deflate=True)


def image_quick_action(data, obj, operation):
    """Rotate/delete one isolated placement without altering a shared resource."""
    import re
    if obj["kind"] != "image" or operation not in ("left", "right", "delete"):
        raise ValueError("Choose an image and a supported action.")
    number = rb"[-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[Ee][-+]?\d+)?"
    pattern = rb"\s*q\s+(" + rb"\s+".join([number]*6) + rb")\s+cm\s+/([^\s/]+)\s+Do\s+Q\s*"
    with fitz.open(stream=data, filetype="pdf") as doc:
        if doc.xref_get_key(doc.pdf_catalog(), "StructTreeRoot")[0] != "null":
            raise ValueError("Quick image changes require an untagged PDF.")
        page = doc[obj["page"]]
        resources = {item[7]: item[0] for item in page.get_images(full=True)}
        for stream in reversed(page.get_contents()):
            match = re.fullmatch(pattern, doc.xref_stream(stream))
            if not match or resources.get(match[2].decode("ascii")) != obj["xref"]:
                continue
            matrix = fitz.Matrix(*map(float, match[1].split()))
            original = fitz.Rect(0, 0, 1, 1) * matrix * page.transformation_matrix
            if max(abs(a-b) for a,b in zip(original, obj["rect"])) > .1:
                continue
            if operation == "delete":
                doc.update_stream(stream, b"")
            else:
                center = (original.tl + original.br)/2
                rotation = (fitz.Matrix(1,0,0,1,-center.x,-center.y) *
                            fitz.Matrix(-90 if operation == "left" else 90) *
                            fitz.Matrix(1,0,0,1,center.x,center.y))
                target = original * rotation
                if not (page.rect * page.derotation_matrix).contains(target):
                    raise ValueError("Move the image farther from the page edge before rotating it.")
                matrix = matrix * page.transformation_matrix * rotation * ~page.transformation_matrix
                doc.update_stream(stream, b"q\n" + " ".join(f"{v:.8g}" for v in matrix).encode() + b" cm\n/" + match[2] + b" Do\nQ\n")
            return doc.tobytes(garbage=4, deflate=True)
    raise ValueError("This image is part of compound page content. Use Edit image to review supported changes.")
