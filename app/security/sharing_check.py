"""Inspect the saved PDF that a recipient would receive."""
from dataclasses import dataclass

import fitz


@dataclass(frozen=True)
class Finding:
    kind: str
    detail: str
    page: int | None = None
    rect: tuple | None = None


def inspect(doc, report, cancelled, *, terms):
    findings = []
    terms = list(dict.fromkeys(" ".join(t.split()).casefold() for t in terms if t.strip()))
    for key in ("author", "creator", "producer", "title", "subject", "keywords", "creationDate", "modDate"):
        value = doc.metadata.get(key)
        if value:
            findings.append(Finding("Document property", f"{key}: {value}"))
    xml = doc.get_xml_metadata()
    if xml:
        findings.append(Finding("XMP metadata", "An embedded metadata record is present."))
    for name in doc.embfile_names():
        findings.append(Finding("Attachment", str(name)))
    for _, label, number in doc.get_toc():
        if any(t in " ".join(label.split()).casefold() for t in terms):
            findings.append(Finding("Term in bookmark", label, number - 1 if 1 <= number <= len(doc) else None))
    image_pages = 0
    for page in doc:
        if report(page.number + 1, len(doc), "Inspecting the saved PDF") or cancelled():
            raise InterruptedError("Check cancelled.")
        number = page.number
        for annotation in page.annots() or []:
            code, kind = annotation.type
            if code == fitz.PDF_ANNOT_REDACT:
                kind, detail = "Unapplied redaction", "The mark is still editable."
            elif code == fitz.PDF_ANNOT_FILE_ATTACHMENT:
                kind, detail = "Attached file", annotation.file_info.get("filename") or "Attached to this page"
            else:
                info = annotation.info
                detail = " · ".join(filter(None, (info.get("title"), info.get("content")))) or kind
                kind = "Annotation"
            findings.append(Finding(kind, detail, number, tuple(annotation.rect)))
        for field in page.widgets() or []:
            value = field.field_value
            if value not in (None, "", False, "Off") or field.is_signed:
                findings.append(Finding("Filled field", field.field_label or field.field_name or "Unnamed field",
                                        number, tuple(field.rect)))
        text = " ".join(page.get_text().split()).casefold()
        if not text:
            image_pages += 1
        for term in terms:
            if term in text:
                locations = page.search_for(term)
                findings.append(Finding("Searchable term", term, number, tuple(locations[0]) if locations else None))
    if terms and xml:
        for term in terms:
            if term in " ".join(xml.split()).casefold():
                findings.append(Finding("Term in XMP metadata", term))
    return findings, image_pages
