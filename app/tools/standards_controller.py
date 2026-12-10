"""Accessibility remediation and verified archival workflows."""
from functools import partial
from PyQt6.QtCore import QObject, Qt
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QLabel, QTextBrowser,
    QDialogButtonBox, QPushButton, QFileDialog, QInputDialog, QMessageBox)
from app.state.document_state import DocumentState
from app.state.document_job import apply_document_bytes
from app.ui.dialogs.pdf_preview_dialog import PdfPreviewDialog
from app.tools import standards
from app.ui import messages


class StandardsController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window

    def tags(self):
        state = self.window.current_state()
        if not state or not state.is_open:
            return
        revision, original = state.revision, state.snapshot()
        try:
            from app.ui.dialogs.tags_dialog import TagsDialog
            dialog = TagsDialog(original, self.window)
            if dialog.exec() and dialog.data != original:
                if not apply_document_bytes(state, revision, dialog.data):
                    raise ValueError("The document changed. Reopen the tag editor.")
        except Exception as exc:
            messages.report(self.window, "Tags and reading order", "", exc)

    def validate(self):
        state = self.window.current_state()
        if not state or not state.is_open:
            return
        label, ok = QInputDialog.getItem(self.window, "Validate PDF standards",
                                         "Which standard should this file be checked against?",
                                         list(standards.PROFILES), 1, False)
        if not ok:
            return
        data = state.export_bytes()
        def done(revision, result):
            if not result.ok:
                if not result.cancelled:
                    messages.report(self.window, "Standards validation", "", result.message)
                return
            report = result.payload
            dialog = QDialog(self.window)
            dialog.setWindowTitle("veraPDF validation report")
            dialog.resize(750, 560)
            layout = QVBoxLayout(dialog)
            status = "PASS" if report["compliant"] else "FAIL"
            note = QLabel(f"{label}: {status}\nResult applies to the version submitted for validation. "
                          "PDF/UA also requires human review of meaning and usability.")
            note.setWordWrap(True)
            note.setTextFormat(Qt.TextFormat.PlainText)
            layout.addWidget(note)
            findings = QTextBrowser()
            findings.setPlainText("\n\n".join(report["failures"]) or "No machine-verifiable failures reported.")
            layout.addWidget(findings, 1)
            save = QPushButton("Save full XML report")
            def export():
                path, _ = QFileDialog.getSaveFileName(dialog, "Save validation report", "validation.xml", "XML (*.xml)")
                if path:
                    try:
                        from pathlib import Path
                        Path(path).write_text(report["xml"], encoding="utf-8")
                    except OSError as exc:
                        messages.report(dialog, "Save report", "", exc)
            save.clicked.connect(export)
            layout.addWidget(save)
            buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
            buttons.rejected.connect(dialog.reject)
            layout.addWidget(buttons)
            dialog.exec()
        self.window._run_job("Validate PDF standards", partial(standards.validation_work,
            data=data, profile=standards.PROFILES[label]), state=state, source=None, on_done=done)

    def archive(self):
        state = self.window.current_state()
        if not state or not state.is_open:
            return
        answer = QMessageBox.question(self.window, "Create image PDF/A-2b copy",
            "Create a separate archival copy made of page images?\n\n"
            "Appearance is retained, including visible comments. Searchable text, interactive forms, "
            "links, attachments, tags, encryption and digital signatures are not retained. "
            "The copy must pass veraPDF before it is offered for saving.",
            QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel)
        if answer != QMessageBox.StandardButton.Ok:
            return
        dpi, ok = QInputDialog.getInt(
            self.window, "Archival resolution",
            "Sharpness for pages that must be stored as pictures, in dots per inch.\n"
            "200 suits most documents; use 300 for small print.", 200, 100, 400)
        if not ok:
            return
        original = state.snapshot()
        def done(revision, result):
            if not result.ok:
                if not result.cancelled:
                    messages.report(self.window, "Create archival copy", "", result.message)
                return
            preview = PdfPreviewDialog(original, result.payload, "Review verified PDF/A-2b copy",
                "This image-only copy passed veraPDF PDF/A-2b validation. Apply opens it in a new unsaved tab.", self.window)
            if preview.exec():
                output = DocumentState()
                output.load_bytes(result.payload)
                self.window._add_tab(output)
        self.window._run_job("Create verified archival copy", partial(standards.raster_pdfa, dpi=dpi),
                             state=state, on_done=done)
