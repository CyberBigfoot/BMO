"""Accessibility/preflight report workflow (app.tools.preflight)."""
from __future__ import annotations

import json

import fitz
from PIL import Image

from app.tools import preflight


def _image_only_pdf(tmp_path):
    image_path = tmp_path / "scan.png"
    Image.new("RGB", (120, 180), "white").save(image_path)
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(page.rect, filename=str(image_path))
    return doc


def test_preflight_reports_metadata_tagging_and_scanned_page(tmp_path):
    document = _image_only_pdf(tmp_path)
    try:
        report = preflight.run_preflight(document)
    finally:
        document.close()

    assert report.page_count == 1
    assert report.metadata["title"] == ""
    assert report.tagging.status == "not_tagged"
    assert report.pages[0].likely_scanned
    assert report.likely_scanned_pages == (1,)
    assert {issue.code for issue in report.issues} >= {
        "missing-title", "untagged-pdf", "likely-scanned-page"
    }


def test_preflight_detects_tagging_and_pdfa_xmp():
    document = fitz.open()
    document.new_page().insert_text((72, 72), "Accessible text")
    document.set_metadata({"title": "Accessible document"})
    catalog = document.pdf_catalog()
    document.xref_set_key(catalog, "MarkInfo", "<< /Marked true >>")
    tree_xref = document.get_new_xref()
    document.update_object(tree_xref, "<< /Type /StructTreeRoot >>")
    document.xref_set_key(catalog, "StructTreeRoot", f"{tree_xref} 0 R")
    document.set_xml_metadata(
        '<x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
        '<rdf:Description xmlns:pdfaid="http://www.aiim.org/pdfa/ns/id/" '
        'pdfaid:part="2" pdfaid:conformance="B" />'
        "</rdf:RDF></x:xmpmeta>"
    )
    try:
        report = preflight.run_preflight(document)
    finally:
        document.close()

    assert report.tagging.status == "tagged"
    assert report.pdfa.detected
    assert report.pdfa.part == "2"
    assert report.pdfa.conformance == "B"
    assert report.pdfa.label == "PDF/A-2B"
    assert not report.likely_scanned_pages
    assert "untagged-pdf" not in {issue.code for issue in report.issues}


def test_preflight_accepts_path_and_returns_json_ready_data(make_pdf):
    path = make_pdf(name="metadata.pdf")
    report = preflight.run_preflight(path)
    payload = report.to_dict()
    assert payload["page_count"] == 3
    assert payload["pages"][0]["has_text"]
    assert json.loads(json.dumps(payload))["warning_count"] == report.warning_count


def test_preflight_accepts_open_document_state(make_state):
    state = make_state()
    report = preflight.run_preflight(state)
    assert report.page_count == state.page_count
    assert all(page.has_text for page in report.pages)
