"""Encrypt Document dialog — user/owner passwords + permission flags (AES-256)."""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGroupBox,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
)

from app.security.encryption import password_problem

_PERMISSIONS = [
    ("print", "Allow printing"),
    ("print_hq", "Allow high-resolution printing"),
    ("copy", "Allow copying text/images"),
    ("modify", "Allow editing content"),
    ("annotate", "Allow annotations"),
    ("form", "Allow form filling"),
    ("assemble", "Allow page assembly"),
    ("accessibility", "Allow screen-reader access"),
]


class EncryptDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add password")
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)

        form = QFormLayout()
        self.user_pw = QLineEdit()
        self.user_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.user_pw.setPlaceholderText("Needed to open the file (optional)")
        self.owner_pw = QLineEdit()
        self.owner_pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.owner_pw.setPlaceholderText("Protects the settings below")
        form.addRow("Password to open:", self.user_pw)
        form.addRow("Permissions password:", self.owner_pw)
        lay.addLayout(form)

        show = QCheckBox("Show passwords")
        show.toggled.connect(self._toggle_echo)
        lay.addWidget(show)

        box = QGroupBox("What people can do without the permissions password")
        box_lay = QVBoxLayout(box)
        self.checks: dict[str, QCheckBox] = {}
        for key, label in _PERMISSIONS:
            cb = QCheckBox(label)
            cb.setChecked(True)
            self.checks[key] = cb
            box_lay.addWidget(cb)
        lay.addWidget(box)

        note = QLabel("Leave “Password to open” blank to let anyone open the file while the "
                      "permissions password still limits printing, copying and editing. "
                      "The file is protected with AES-256 encryption.")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Add password")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _toggle_echo(self, show: bool) -> None:
        mode = QLineEdit.EchoMode.Normal if show else QLineEdit.EchoMode.Password
        self.user_pw.setEchoMode(mode)
        self.owner_pw.setEchoMode(mode)

    def accept(self) -> None:
        # Check here so a rejected combination keeps the dialog and its entries.
        v = self.values()
        problem = password_problem(v["user_pw"], v["owner_pw"], v["permissions"])
        if problem:
            QMessageBox.warning(self, "Add password", problem)
            return
        super().accept()

    def values(self) -> dict:
        return {
            "user_pw": self.user_pw.text(),
            "owner_pw": self.owner_pw.text(),
            "permissions": {k: cb.isChecked() for k, cb in self.checks.items()},
        }
