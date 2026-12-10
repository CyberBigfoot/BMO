"""Dialog for signing with a PKCS#12 (.pfx/.p12) digital ID, including the
option to mint a new self-signed identity for users without a CA-issued one."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

from app.security import digital_signatures as ds
from app.state.settings import get_settings
from app.ui import messages


class CertSignDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Sign with certificate")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)

        intro = QLabel(
            "Apply a cryptographic signature that Adobe Reader and others "
            "verify in their signature panel. Prior signatures stay valid.")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        form = QFormLayout()
        self.pfx = QLineEdit(str(get_settings().get("last_pfx_path", "") or ""))
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        row = QHBoxLayout()
        row.addWidget(self.pfx, 1)
        row.addWidget(browse)
        form.addRow("Digital ID (.pfx):", row)

        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.EchoMode.Password)
        form.addRow("Password:", self.password)

        self.reason = QLineEdit()
        self.reason.setPlaceholderText("e.g. I approve this document")
        form.addRow("Reason (optional):", self.reason)

        self.location = QLineEdit()
        form.addRow("Location (optional):", self.location)
        lay.addLayout(form)

        create = QPushButton("Create a new self-signed ID…")
        create.clicked.connect(self._create_id)
        lay.addWidget(create)

        note = QLabel(
            "A self-signed ID proves the document hasn't changed since signing; "
            "readers mark it trusted once your certificate is added to their "
            "trust list (use Export Certificate to share it).")
        note.setWordWrap(True)
        note.setStyleSheet("color: #8A93A6; font-size: 11px;")
        lay.addWidget(note)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Sign")
        buttons.accepted.connect(self._validate_accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _browse(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose digital ID", "", "Digital ID (*.pfx *.p12);;All files (*.*)")
        if path:
            self.pfx.setText(path)

    def _create_id(self) -> None:
        name, ok = QInputDialog.getText(self, "New digital ID",
                                        "Your name, as it should appear in signatures:")
        if not ok or not name.strip():
            return
        password, ok = QInputDialog.getText(
            self, "New digital ID",
            "Choose a password for this ID. You'll type it each time you sign:",
            QLineEdit.EchoMode.Password)
        if not ok or not password:
            return
        target, _ = QFileDialog.getSaveFileName(
            self, "Save digital ID", f"{name.strip()}.pfx", "Digital ID (*.pfx)")
        if not target:
            return
        try:
            ds.create_self_signed_pfx(target, name.strip(), password)
        except Exception as exc:
            messages.report(self, "Digital ID", "Couldn't create the digital ID.", exc, "critical")
            return
        self.pfx.setText(target)
        self.password.setText(password)
        QMessageBox.information(
            self, "BMO",
            "Digital ID created. Keep the .pfx file and password safe — "
            "they are your signing identity.")

    def _validate_accept(self) -> None:
        if not Path(self.pfx.text().strip()).is_file():
            QMessageBox.warning(self, "Digital ID", "Choose a .pfx/.p12 digital ID file.")
            return
        get_settings().set("last_pfx_path", self.pfx.text().strip())
        self.accept()

    def values(self) -> dict:
        return {
            "pfx": self.pfx.text().strip(),
            "password": self.password.text(),
            "reason": self.reason.text().strip(),
            "location": self.location.text().strip(),
        }
