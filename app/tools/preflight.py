"""Lightweight, local accessibility-oriented PDF preflight.

This is intentionally a signal report rather than a conformance validator:
it identifies metadata, tagging, likely scanned pages, and self-declared PDF/A
metadata without claiming that a document is legally or standards compliant.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
import re
import xml.etree.ElementTree as ET

import fitz


METADATA_FIELDS = (
    "title",
    "author",
    "subject",
    "keywords",
    "creator",
    "producer",
    "creationDate",
    "modDate",
)
PDFA_NAMESPACE = "http://www.aiim.org/pdfa/ns/id/"


@dataclass(frozen=True)
class PreflightIssue:
    """A user-facing signal from the lightweight report."""

    severity: Literal["info", "warning"]
    code: str
    message: str
    page_number: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "message": self.message,
            "page_number": self.page_number,
        }


@dataclass(frozen=True)
class TaggingInfo:
    """Indicators found in the PDF catalog's tagging structures."""

    mark_info_present: bool
    marked: bool | None
    structure_tree_present: bool

    @property
    def status(self) -> Literal["tagged", "partial", "not_tagged"]:
        if self.marked is True and self.structure_tree_present:
            return "tagged"
        if self.mark_info_present or self.structure_tree_present:
            return "partial"
        return "not_tagged"

    def to_dict(self) -> dict[str, Any]:
        return {
            "mark_info_present": self.mark_info_present,
            "marked": self.marked,
            "structure_tree_present": self.structure_tree_present,
            "status": self.status,
        }


@dataclass(frozen=True)
class PdfaIdentification:
    """PDF/A information declared in XMP, if the document exposes it."""

    detected: bool
    part: str | None = None
    conformance: str | None = None

    @property
    def label(self) -> str | None:
        if not self.detected or not self.part:
            return None
        return f"PDF/A-{self.part}{self.conformance or ''}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "detected": self.detected,
            "part": self.part,
            "conformance": self.conformance,
            "label": self.label,
        }


@dataclass(frozen=True)
class PageSignal:
    """Extractable text/image signals for one 1-based PDF page."""

    page_number: int
    text_characters: int
    image_count: int
    has_text: bool
    likely_scanned: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "page_number": self.page_number,
            "text_characters": self.text_characters,
            "image_count": self.image_count,
            "has_text": self.has_text,
            "likely_scanned": self.likely_scanned,
        }


@dataclass(frozen=True)
class PreflightReport:
    """The deterministic result returned by :func:`run_preflight`."""

    page_count: int
    metadata: dict[str, str]
    tagging: TaggingInfo
    pdfa: PdfaIdentification
    pages: tuple[PageSignal, ...]
    issues: tuple[PreflightIssue, ...]

    @property
    def likely_scanned_pages(self) -> tuple[int, ...]:
        return tuple(page.page_number for page in self.pages if page.likely_scanned)

    @property
    def warning_count(self) -> int:
        return sum(issue.severity == "warning" for issue in self.issues)

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-ready form for a dialog, report export, or API."""
        return {
            "page_count": self.page_count,
            "metadata": dict(self.metadata),
            "tagging": self.tagging.to_dict(),
            "pdfa": self.pdfa.to_dict(),
            "pages": [page.to_dict() for page in self.pages],
            "issues": [issue.to_dict() for issue in self.issues],
            "likely_scanned_pages": list(self.likely_scanned_pages),
            "warning_count": self.warning_count,
        }


def _has_catalog_key(doc: fitz.Document, key: str) -> tuple[bool, str, str]:
    try:
        kind, value = doc.xref_get_key(doc.pdf_catalog(), key)
    except Exception:
        return False, "null", ""
    present = kind != "null" and value not in {"", "null"}
    return present, kind, value


def _tagging_info(doc: fitz.Document) -> TaggingInfo:
    mark_info_present, mark_kind, mark_value = _has_catalog_key(doc, "MarkInfo")
    if mark_kind == "xref" and mark_value:
        try:
            mark_value = doc.xref_object(int(mark_value.split()[0]))
        except (IndexError, ValueError, RuntimeError):
            pass

    marked: bool | None = None
    if mark_info_present:
        if re.search(r"/Marked\s+true\b", mark_value, re.IGNORECASE):
            marked = True
        elif re.search(r"/Marked\s+false\b", mark_value, re.IGNORECASE):
            marked = False

    structure_tree_present, _, _ = _has_catalog_key(doc, "StructTreeRoot")
    return TaggingInfo(mark_info_present, marked, structure_tree_present)


def _qname_parts(name: str) -> tuple[str, str]:
    if name.startswith("{") and "}" in name:
        namespace, local = name[1:].split("}", 1)
        return namespace, local
    if ":" in name:
        return name.rsplit(":", 1)
    return "", name


def _pdfa_from_xmp(xmp: str) -> PdfaIdentification:
    part: str | None = None
    conformance: str | None = None
    try:
        root = ET.fromstring(xmp)
        for element in root.iter():
            namespace, local = _qname_parts(element.tag)
            if namespace == PDFA_NAMESPACE and local == "part" and element.text:
                part = element.text.strip() or None
            elif namespace == PDFA_NAMESPACE and local == "conformance" and element.text:
                conformance = element.text.strip() or None
            for name, value in element.attrib.items():
                namespace, local = _qname_parts(name)
                if namespace != PDFA_NAMESPACE:
                    continue
                if local == "part":
                    part = value.strip() or None
                elif local == "conformance":
                    conformance = value.strip() or None
    except ET.ParseError:
        # Some producers emit imperfect XMP. Preserve the useful detection
        # signal when the conventional attributes are still present.
        part_match = re.search(r"pdfaid:part\s*=\s*['\"]([^'\"]+)['\"]", xmp, re.I)
        conf_match = re.search(
            r"pdfaid:conformance\s*=\s*['\"]([^'\"]+)['\"]", xmp, re.I
        )
        part = part_match.group(1).strip() if part_match else None
        conformance = conf_match.group(1).strip() if conf_match else None
    return PdfaIdentification(detected=bool(part), part=part, conformance=conformance)


def _pdfa_info(doc: fitz.Document) -> PdfaIdentification:
    try:
        xmp = doc.get_xml_metadata() or ""
    except Exception:
        xmp = ""
    return _pdfa_from_xmp(xmp)


def _metadata(doc: fitz.Document) -> dict[str, str]:
    try:
        source = doc.metadata or {}
    except Exception:
        source = {}
    return {field: str(source.get(field) or "") for field in METADATA_FIELDS}


def _open_source(source: Any) -> tuple[fitz.Document, bool]:
    """Return ``(document, close_when_done)`` for common local input forms."""
    if isinstance(source, fitz.Document):
        return source, False
    state_document = getattr(source, "doc", None)
    if isinstance(state_document, fitz.Document):
        return state_document, False
    if isinstance(source, (str, Path)):
        return fitz.open(str(source)), True
    if isinstance(source, (bytes, bytearray, memoryview)):
        return fitz.open(stream=bytes(source), filetype="pdf"), True
    raise TypeError("source must be a PDF path, bytes, fitz.Document, or DocumentState")


def run_preflight(source: Any) -> PreflightReport:
    """Inspect a local PDF without changing it.

    ``source`` may be a file path, PDF bytes, a :class:`fitz.Document`, or an
    open ``DocumentState``.  The result calls likely image-only pages *scans*
    as a review hint only; it does not claim compliance with PDF/UA or PDF/A.
    """
    document, should_close = _open_source(source)
    try:
        metadata = _metadata(document)
        tagging = _tagging_info(document)
        pdfa = _pdfa_info(document)
        issues: list[PreflightIssue] = []

        if not metadata["title"].strip():
            issues.append(PreflightIssue(
                "warning", "missing-title", "Document title metadata is missing."
            ))

        if tagging.status == "not_tagged":
            issues.append(PreflightIssue(
                "warning", "untagged-pdf", "No tagged PDF structure was found."
            ))
        elif tagging.status == "partial":
            issues.append(PreflightIssue(
                "warning", "partial-tagging", "Tagged PDF structure appears incomplete."
            ))

        pages: list[PageSignal] = []
        for index in range(document.page_count):
            try:
                page = document[index]
                text = page.get_text("text")
                text_characters = len("".join(text.split()))
                image_count = len(page.get_images(full=True))
            except Exception as exc:
                issues.append(PreflightIssue(
                    "warning", "page-scan-failed",
                    f"Could not inspect page {index + 1}: {exc}", index + 1,
                ))
                pages.append(PageSignal(index + 1, 0, 0, False, False))
                continue

            has_text = text_characters > 0
            likely_scanned = image_count > 0 and not has_text
            pages.append(PageSignal(
                index + 1, text_characters, image_count, has_text, likely_scanned
            ))
            if likely_scanned:
                issues.append(PreflightIssue(
                    "warning", "likely-scanned-page",
                    "Image-only page has no extractable text; consider OCR.", index + 1,
                ))

        return PreflightReport(
            page_count=document.page_count,
            metadata=metadata,
            tagging=tagging,
            pdfa=pdfa,
            pages=tuple(pages),
            issues=tuple(issues),
        )
    finally:
        if should_close:
            document.close()
