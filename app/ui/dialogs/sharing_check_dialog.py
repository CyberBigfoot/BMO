"""Inspect a saved copy in its own read-only preview."""
from functools import partial
from pathlib import Path

import fitz
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QSplitter,
                             QVBoxLayout)
from app.security import sharing_check
from app.ui.dialogs.password_dialog import PasswordDialog
from app.ui.dialogs.responsive import fit_dialog
from app.ui.dialogs.workflow_common import button, finish_buttons, run_work
from app.ui.pdf_preview import PdfPagePreview
from app.ui import messages


class SharingSource(QDialog):
    def __init__(self, parent, path, terms):
        super().__init__(parent)
        self.setWindowTitle("Check before sharing")
        self.resize(620, 300)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Choose the saved PDF you plan to send."))
        row = QHBoxLayout()
        layout.addLayout(row)
        self.path = QLineEdit(str(path) if path else "")
        self.path.setAccessibleName("Saved PDF to inspect")
        row.addWidget(self.path, 1)
        button(row, "Browse…", self.browse)
        layout.addWidget(QLabel("Text to check for, one phrase per line"))
        self.terms = QPlainTextEdit()
        self.terms.setPlainText("\n".join(dict.fromkeys(terms)))
        self.terms.setPlaceholderText("Optional names, numbers or text removed from the original")
        layout.addWidget(self.terms)
        confirm = finish_buttons(self, layout, "Inspect saved PDF")
        self.path.textChanged.connect(lambda s: confirm.setEnabled(bool(s.strip())))
        confirm.setEnabled(bool(path))
        fit_dialog(self)

    def browse(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose PDF to inspect", self.path.text(), "PDF documents (*.pdf)")
        if path:
            self.path.setText(path)


class SharingReport(QDialog):
    def __init__(self, parent, name, data, findings, image_pages):
        super().__init__(parent)
        self.setWindowTitle(f"Sharing check — {name}")
        self.resize(980, 650)
        layout = QVBoxLayout(self)
        note = QLabel(f"{len(findings)} item(s) to review in the saved PDF’s current revision. "
                      f"{image_pages} page(s) have no searchable text. Inspect images and attachment contents separately.")
        note.setWordWrap(True)
        layout.addWidget(note)
        split = QSplitter()
        layout.addWidget(split, 1)
        listing = QListWidget()
        listing.setWordWrap(True)
        listing.setAccessibleName("Sharing check findings")
        preview = PdfPagePreview()
        preview.setAccessibleName("Saved PDF preview")
        split.addWidget(listing)
        split.addWidget(preview)
        split.setStretchFactor(1, 1)
        for finding in findings:
            location = "Document" if finding.page is None else f"p. {finding.page+1}"
            item = QListWidgetItem(f"{location} · {finding.kind}\n{finding.detail[:300]}")
            item.setToolTip(finding.detail)
            listing.addItem(item)

        def show(row):
            finding = findings[row] if row >= 0 else None
            page = finding.page if finding and finding.page is not None else 0
            preview.set_pdf(data, page, [finding.rect] if finding and finding.rect else ())

        listing.currentRowChanged.connect(show)
        if findings:
            listing.setCurrentRow(0)
        else:
            show(-1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        fit_dialog(self)


def check_before_sharing(window):
    state = window.current_state()
    initial = state.path if state else None
    terms = list(state.sharing_terms) if state else []
    if state and state.is_open:
        from app.security.redaction import redacted_terms
        terms.extend(redacted_terms(state.doc))
    source = SharingSource(window, initial, terms)
    try:
        while source.exec():
            path = Path(source.path.text().strip())
            try:
                # The report and its preview use precisely the same saved bytes.
                data = path.read_bytes()
                with fitz.open(stream=data, filetype="pdf") as doc:
                    password = state.password if state and path == initial else None
                    retry = False
                    while doc.needs_pass or not doc.permissions & fitz.PDF_PERM_COPY:
                        access = doc.authenticate(password or "")
                        if access & 4 or (access and doc.permissions & fitz.PDF_PERM_COPY):
                            break
                        password = PasswordDialog.get_password(path.name, retry, window)
                        if password is None:
                            return
                        retry = True
                    if doc.metadata.get("encryption"):
                        data = doc.tobytes(encryption=fitz.PDF_ENCRYPT_NONE)
            except Exception as exc:
                messages.report(window, "Open saved PDF", "", exc)
                continue
            terms = source.terms.toPlainText().splitlines()
            result = run_work(window, "Check before sharing", partial(sharing_check.inspect, terms=terms), source=data)
            if result is not None:
                report = SharingReport(window, path.name, data, *result)
                try:
                    report.exec()
                finally:
                    report.deleteLater()
                return
    finally:
        source.deleteLater()
