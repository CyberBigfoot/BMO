"""Portable exports for BMO's local Review List.

The functions in this module deliberately accept plain mapping-like records.
That keeps reporting separate from both the Qt review panel and whatever local
sidecar strategy a caller chooses for personal review metadata.
"""
from __future__ import annotations

import csv
import html
from pathlib import Path
from typing import Any, Iterable, Mapping


REVIEW_COLUMNS = ("page", "type", "author", "date", "status", "subject", "note")
REVIEW_HEADERS = ("Page", "Type", "Author", "Date", "Status", "Subject", "Note")


def review_record(record: Mapping[str, Any] | Any) -> dict[str, str]:
    """Return a normalized, portable review-list record.

    ``record`` may be a mapping or a small value object such as
    :class:`app.ui.review_panel.ReviewItem`.  ``page`` is accepted as either
    BMO's zero-based page index or a display label (``"Page 2"``); exports
    always show human-facing one-based page numbers when an integer is given.
    """
    def value(name: str, default: Any = "") -> Any:
        if isinstance(record, Mapping):
            return record.get(name, default)
        return getattr(record, name, default)

    page = value("page", "")
    if isinstance(page, int):
        page_text = str(page + 1)
    else:
        page_text = str(page or "")
    return {
        "page": page_text,
        "type": str(value("annotation_type", value("type", "")) or ""),
        "author": str(value("author", "") or ""),
        "date": str(value("date", "") or ""),
        "status": str(value("status", "Open") or "Open"),
        "subject": str(value("subject", "") or ""),
        "note": str(value("note", value("content", "")) or ""),
    }


def normalize_review_records(records: Iterable[Mapping[str, Any] | Any]) -> list[dict[str, str]]:
    """Normalize *records* once for callers that need multiple export formats."""
    return [review_record(record) for record in records]


def export_review_csv(records: Iterable[Mapping[str, Any] | Any], target: str | Path) -> Path:
    """Write a UTF-8-with-BOM CSV that opens correctly in spreadsheet apps."""
    target = Path(target)
    with target.open("w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=REVIEW_COLUMNS)
        writer.writerow(dict(zip(REVIEW_COLUMNS, REVIEW_HEADERS)))
        writer.writerows(normalize_review_records(records))
    return target


def review_markdown(records: Iterable[Mapping[str, Any] | Any], document_name: str = "") -> str:
    """Build a compact Markdown summary for an email or project record."""
    rows = normalize_review_records(records)
    title = document_name or "Document"
    lines = [f"# Review summary — {title}", f"{len(rows)} markup(s)", ""]
    if not rows:
        return "\n".join(lines + ["_No markups._", ""])

    lines.append("| " + " | ".join(REVIEW_HEADERS) + " |")
    lines.append("| " + " | ".join("---" for _ in REVIEW_HEADERS) + " |")
    for row in rows:
        values = [_markdown_cell(row[column]) for column in REVIEW_COLUMNS]
        lines.append("| " + " | ".join(values) + " |")
    return "\n".join(lines) + "\n"


def export_review_markdown(
    records: Iterable[Mapping[str, Any] | Any], target: str | Path, document_name: str = ""
) -> Path:
    """Write :func:`review_markdown` to *target* as UTF-8 text."""
    target = Path(target)
    target.write_text(review_markdown(records, document_name), encoding="utf-8")
    return target


def export_review_pdf(
    records: Iterable[Mapping[str, Any] | Any], target: str | Path, document_name: str = ""
) -> Path:
    """Create a printable, landscape PDF review report.

    ReportLab is an existing BMO runtime dependency.  Importing it lazily keeps
    CSV and Markdown exports usable in lean/headless environments.
    """
    try:
        from reportlab.lib import colors
        from reportlab.lib.enums import TA_LEFT
        from reportlab.lib.pagesizes import letter, landscape
        from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
        from reportlab.lib.units import inch
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle
    except ImportError as exc:  # pragma: no cover - BMO pins ReportLab at runtime.
        raise RuntimeError("PDF review export requires the ReportLab package.") from exc

    target = Path(target)
    rows = normalize_review_records(records)
    document = SimpleDocTemplate(
        str(target), pagesize=landscape(letter),
        leftMargin=0.45 * inch, rightMargin=0.45 * inch,
        topMargin=0.45 * inch, bottomMargin=0.45 * inch,
        title=f"Review summary — {document_name or 'Document'}",
    )
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReviewTitle", parent=styles["Title"], fontName="Helvetica-Bold",
        fontSize=16, leading=20, textColor=colors.HexColor("#1A2436"), spaceAfter=4,
    )
    subtitle_style = ParagraphStyle(
        "ReviewSubtitle", parent=styles["Normal"], fontName="Helvetica",
        fontSize=9, leading=12, textColor=colors.HexColor("#5A6580"), spaceAfter=10,
    )
    cell_style = ParagraphStyle(
        "ReviewCell", parent=styles["BodyText"], fontName="Helvetica",
        fontSize=7.5, leading=9.5, alignment=TA_LEFT,
    )
    header_style = ParagraphStyle(
        "ReviewHeader", parent=cell_style, fontName="Helvetica-Bold", textColor=colors.white,
    )

    story = [
        Paragraph(f"Review summary — {html.escape(document_name or 'Document')}", title_style),
        Paragraph(f"{len(rows)} markup(s)", subtitle_style),
    ]
    table_rows = [[Paragraph(header, header_style) for header in REVIEW_HEADERS]]
    for row in rows:
        table_rows.append([
            Paragraph(_pdf_cell(row[column]), cell_style) for column in REVIEW_COLUMNS
        ])
    if not rows:
        table_rows.append([Paragraph("No markups.", cell_style)] + ["" for _ in REVIEW_COLUMNS[1:]])

    table = Table(
        table_rows,
        colWidths=[0.38 * inch, 0.76 * inch, 0.92 * inch, 0.9 * inch,
                   0.83 * inch, 1.28 * inch, 4.03 * inch],
        repeatRows=1,
        hAlign="LEFT",
    )
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1A2436")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#BCC8D8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F6FA")]),
    ]))
    story.extend([Spacer(1, 2), table])
    document.build(story)
    return target


def _markdown_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\r\n", "<br>").replace("\n", "<br>")


def _pdf_cell(value: str) -> str:
    return html.escape(value).replace("\r\n", "<br/>").replace("\n", "<br/>") or "—"
