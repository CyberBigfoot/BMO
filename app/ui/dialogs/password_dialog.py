"""Password prompt used when opening an encrypted document."""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)


class PasswordDialog(QDialog):
    def __init__(self, filename: str, retry: bool = False, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Password required")
        self.setMinimumWidth(360)
        lay = QVBoxLayout(self)
        msg = "Incorrect password — try again:" if retry else \
              f"“{filename}” is protected. Enter the password to open it:"
        lay.addWidget(QLabel(msg))
        self.input = QLineEdit()
        self.input.setEchoMode(QLineEdit.EchoMode.Password)
        self.input.returnPressed.connect(self.accept)
        lay.addWidget(self.input)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.input.setFocus()

    @staticmethod
    def get_password(filename: str, retry: bool = False, parent=None) -> str | None:
        dlg = PasswordDialog(filename, retry, parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.input.text()
        return None
