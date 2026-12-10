"""Portable CSV, Markdown, and PDF review-summary exports."""
from __future__ import annotations

import csv

from app.tools import review_export


_ROWS = [
    {
        "page": 0,
        "type": "Note",
        "author": "Ada",
        "date": "2026-07-09",
        "status": "Open",
        "subject": "Copy review",
        "note": "Fix | this\nline",
    },
    {"page": 10, "annotation_type": "Highlight", "status": "Resolved"},
]


def test_export_review_csv_is_spreadsheet_friendly(tmp_path):
    target = review_export.export_review_csv(_ROWS, tmp_path / "review.csv")

    with target.open(newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))

    assert rows[0] == {
        "Page": "1", "Type": "Note", "Author": "Ada", "Date": "2026-07-09",
        "Status": "Open", "Subject": "Copy review", "Note": "Fix | this\nline",
    }
    assert rows[1]["Page"] == "11"
    assert rows[1]["Type"] == "Highlight"


def test_review_markdown_escapes_table_content():
    report = review_export.review_markdown(_ROWS, "contract.pdf")

    assert report.startswith("# Review summary — contract.pdf")
    assert "| 1 | Note | Ada" in report
    assert "Fix \\| this<br>line" in report


def test_export_review_pdf_writes_a_pdf(tmp_path):
    target = review_export.export_review_pdf(_ROWS, tmp_path / "review.pdf", "contract.pdf")

    assert target.read_bytes().startswith(b"%PDF")
