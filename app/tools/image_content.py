"""Remove image paint operators without introducing transparent dummy images."""
import fitz
from pypdf.generic import ContentStream, DecodedStreamObject


def strip_images(doc, *, transparent_only=False, xrefs=None):
    owners = {}
    for page in doc:
        for item in page.get_images(full=True):
            xref, smask, width, height = item[:4]
            if xrefs is not None and xref not in xrefs:
                continue
            if transparent_only:
                # Repair the 1x1 transparent replacements made by delete_image
                # in older BMO OCR output; leave every actual scan untouched.
                if (width, height) != (1, 1) or not smask:
                    continue
                mask = fitz.Pixmap(doc, smask)
                if any(mask.samples):
                    continue
            owner = item[-1] or page.xref
            entry = owners.setdefault(owner, {"names":set(), "streams":set()})
            entry["names"].add('/'+item[7])
            entry["streams"].update([owner] if item[-1] else page.get_contents())
    for owner, entry in owners.items():
        for xref in entry["streams"]:
            source = DecodedStreamObject(); source.set_data(doc.xref_stream(xref))
            content = ContentStream(source, None)
            content.operations = [(args, op) for args, op in content.operations
                                  if not (op == b'Do' and args and str(args[0]) in entry["names"])]
            doc.update_stream(xref, content.get_data())
        # Detach resources so garbage collection also drops their image bytes.
        resource_owner, prefix = owner, "Resources"
        kind, value = doc.xref_get_key(owner, prefix)
        if kind == "xref":
            resource_owner, prefix = int(value.split()[0]), ""
        key = f"{prefix}/XObject".lstrip('/')
        kind, value = doc.xref_get_key(resource_owner, key)
        if kind == "xref":
            resource_owner, key = int(value.split()[0]), ""
        for name in entry["names"]:
            doc.xref_set_key(resource_owner, (key+name).lstrip('/'), "null")
