"""Applied redactions must not leave the redacted text elsewhere in the file.

Before this, redacting a term removed it from the page but kept it in the
document title/subject/keywords, bookmarks, comments on other pages and
attachments, where any reader could still find it.
"""
from __future__ import annotations

import fitz
from PyQt6.QtGui import QColor

from app.editor import annotation_tools as annot
from app.security import redaction
from app.state.document_state import DocumentState

SECRET = "ZK-4417-SECRET"


def _occurrences(doc: fitz.Document, needle: str) -> list[str]:
    """Every object, stream or attachment that still contains *needle*."""
    needle = needle.lower()
    found = []
    for xref in range(1, doc.xref_length()):
        try:
            if needle in (doc.xref_object(xref, compressed=False) or "").lower():
                found.append(f"object {xref}")
            if doc.xref_is_stream(xref) and needle.encode() in (doc.xref_stream(xref) or b"").lower():
                found.append(f"stream {xref}")
        except Exception:
            continue
    for name in doc.embfile_names():
        if needle.encode() in doc.embfile_get(name).lower():
            found.append(f"attachment {name}")
    return found


def _document_with_hidden_copies(tmp_path, rotation=0):
    doc = fitz.open()
    first = doc.new_page()
    first.set_rotation(rotation)
    first.insert_text(fitz.Point(72, 100) * first.derotation_matrix,
                      f"Account {SECRET} belongs to the client.", fontsize=12, rotate=rotation)
    second = doc.new_page()
    second.insert_text((72, 100), "Second page keeps its own text.", fontsize=12)
    doc.set_metadata({"title": f"Report {SECRET}", "subject": SECRET,
                      "keywords": f"{SECRET}, audit", "author": "Jane Reviewer"})
    doc.set_xml_metadata(
        '<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:description>'
        f'{SECRET}</dc:description></rdf:Description></rdf:RDF></x:xmpmeta>')
    doc.set_toc([[1, f"Section for {SECRET}", 1], [1, "Unrelated section", 2]])
    annot.add_note(second, fitz.Point(100, 200), f"Reviewer: see {SECRET}", QColor("#F2D544"))
    annot.add_freetext(second, fitz.Rect(72, 400, 400, 440), f"Callout {SECRET}", 11, QColor("black"))
    widget = fitz.Widget()
    widget.field_name = "account"
    widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    widget.rect = fitz.Rect(72, 300, 300, 330)
    widget.field_value = SECRET
    second.add_widget(widget)
    doc.embfile_add("notes.txt", f"attached {SECRET}".encode())
    elem = doc.get_new_xref()
    doc.update_object(elem, f"<< /Type /StructElem /S /Figure /Alt {fitz.get_pdf_str(SECRET)} >>")
    root = doc.get_new_xref()
    doc.update_object(root, f"<< /Type /StructTreeRoot /K {elem} 0 R >>")
    doc.xref_set_key(doc.pdf_catalog(), "StructTreeRoot", f"{root} 0 R")
    path = tmp_path / f"hidden-{rotation}.pdf"
    doc.save(path)
    doc.close()
    return path


def _redact_area_and_save(tmp_path, path):
    state = DocumentState()
    state.open_path(path)
    page = state.doc[0]
    hits = page.search_for(SECRET)
    assert hits, "fixture text not found"
    state.begin_edit()
    for rect in hits:
        annot.add_redaction(page, rect)
    state.mark_modified()
    report: dict[str, int] = {}
    assert redaction.apply_redactions(state, report=report) == len(hits)
    out = tmp_path / ("redacted-" + path.name)
    state.save(out)
    return fitz.open(out), report


def test_redacted_text_is_removed_from_every_hidden_location(tmp_path):
    saved, report = _redact_area_and_save(tmp_path, _document_with_hidden_copies(tmp_path))
    assert _occurrences(saved, SECRET) == []
    assert report["metadata"] and report["bookmarks"] and report["comments"] >= 2
    assert report["form_fields"] == 1 and report["attachments"] == 1
    # Only the redacted text goes; everything around it stays.
    assert saved.metadata["author"] == "Jane Reviewer"
    assert saved.metadata["title"] == f"Report {redaction.REPLACEMENT}"
    assert [t[1] for t in saved.get_toc()] == [f"Section for {redaction.REPLACEMENT}",
                                               "Unrelated section"]
    assert "Second page keeps its own text." in saved[1].get_text()
    assert "belongs to the client" in saved[0].get_text()


def test_rotated_page_marks_also_find_hidden_copies(tmp_path):
    saved, _ = _redact_area_and_save(tmp_path, _document_with_hidden_copies(tmp_path, rotation=90))
    assert _occurrences(saved, SECRET) == []


def test_scrub_matches_whole_words_only():
    doc = fitz.open()
    doc.new_page()
    doc.set_metadata({"title": "Accountant notes", "subject": "Account 7"})
    found = redaction.scrub_hidden_copies(doc, ["Account"])
    assert doc.metadata["title"] == "Accountant notes"
    assert doc.metadata["subject"] == f"{redaction.REPLACEMENT} 7"
    assert found["metadata"] == 1
