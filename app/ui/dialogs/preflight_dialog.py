"""Accessible, local display for BMO's lightweight PDF preflight report."""
from __future__ import annotations

import html

from PyQt6.QtCore import pyqtSignal
from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
)


class PreflightDialog(QDialog):
    """Present inspection signals without claiming standards conformance."""

    ocr_requested = pyqtSignal()

    def __init__(self, report, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Accessibility & PDF preflight")
        from app.ui.dialogs.responsive import enable_dialog_resize
        enable_dialog_resize(self)
        self.setMinimumSize(640, 480)
        layout = QVBoxLayout(self)

        heading = QLabel(
            f"{report.warning_count} review warning"
            f"{'s' if report.warning_count != 1 else ''} across {report.page_count} page"
            f"{'s' if report.page_count != 1 else ''}"
        )
        heading.setObjectName("TitleSub")
        layout.addWidget(heading)

        self.report_view = QTextBrowser()
        self.report_view.setOpenExternalLinks(False)
        self.report_view.setHtml(_report_html(report))
        layout.addWidget(self.report_view, 1)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        if report.likely_scanned_pages:
            ocr = QPushButton("Run OCR on scanned pages")
            ocr.setObjectName("Primary")
            ocr.clicked.connect(self._request_ocr)
            buttons.addButton(ocr, QDialogButtonBox.ButtonRole.ActionRole)
        layout.addWidget(buttons)

    def _request_ocr(self) -> None:
        self.ocr_requested.emit()
        self.accept()


def _report_html(report) -> str:
    metadata = report.metadata
    title = html.escape(metadata.get("title") or "(missing)")
    author = html.escape(metadata.get("author") or "(not set)")
    tagging = report.tagging.status.replace("_", " ").title()
    pdfa = html.escape(report.pdfa.label or "Not declared")
    lines = [
        "<h3>Document signals</h3>",
        "<table cellspacing='6'>",
        f"<tr><td><b>Title</b></td><td>{title}</td></tr>",
        f"<tr><td><b>Author</b></td><td>{author}</td></tr>",
        f"<tr><td><b>Tagged structure</b></td><td>{html.escape(tagging)}</td></tr>",
        f"<tr><td><b>PDF/A declaration</b></td><td>{pdfa}</td></tr>",
        "</table>",
        "<h3>Review findings</h3>",
    ]
    if not report.issues:
        lines.append("<p>No lightweight preflight warnings were found.</p>")
    else:
        lines.append("<ul>")
        for issue in report.issues:
            page = f" — page {issue.page_number}" if issue.page_number else ""
            lines.append(
                f"<li><b>{html.escape(issue.severity.title())}</b>{html.escape(page)}: "
                f"{html.escape(issue.message)}</li>"
            )
        lines.append("</ul>")
    if report.likely_scanned_pages:
        pages = ", ".join(str(page) for page in report.likely_scanned_pages)
        lines.append(
            f"<p><b>Scanned-page hint:</b> pages {html.escape(pages)} contain images without "
            "extractable text. OCR can make them searchable; verify the results before relying on them.</p>"
        )
    lines.append(
        "<p><i>This local report flags useful accessibility signals. It is not a PDF/UA or PDF/A conformance certificate.</i></p>"
    )
    return "<html><body>" + "\n".join(lines) + "</body></html>"
