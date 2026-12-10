"""Sanitize dialog — choose which risky/active content to strip from the PDF."""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QLabel,
    QVBoxLayout,
)


class SanitizeDialog(QDialog):
    def __init__(self, findings: dict, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Sanitize document")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)

        intro = QLabel(
            "Remove active or hidden content that can be a security or privacy "
            "risk. Your text, annotations, filled-in form values, and the "
            "searchable text layer are kept.")
        intro.setObjectName("Muted")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        scripts = findings.get("javascript", 0) + findings.get("actions", 0)
        ef = findings.get("embedded_files", 0)

        self.scripts = QCheckBox(
            f"Scripts and automatic actions ({scripts} found)")
        self.scripts.setChecked(True)
        self.attachments = QCheckBox(
            f"Attachments ({ef} found)")
        self.attachments.setChecked(True)
        self.metadata = QCheckBox(
            "Document metadata")
        self.metadata.setChecked(True)
        for cb in (self.scripts, self.attachments, self.metadata):
            lay.addWidget(cb)

        note = QLabel("Script removal includes external-file actions, form scripts and XFA. "
                      "Metadata includes author, producer, dates and XMP. Safe website/email links and "
                      "ordinary field values are kept. Save a separate copy to share the sanitized PDF.")
        note.setWordWrap(True)
        note.setObjectName("Muted")
        lay.addWidget(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Sanitize")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def values(self) -> dict:
        return {
            "scripts": self.scripts.isChecked(),
            "attachments": self.attachments.isChecked(),
            "metadata": self.metadata.isChecked(),
        }
