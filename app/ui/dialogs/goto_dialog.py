"""Go-to-page dialog (Ctrl+G)."""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QSpinBox,
    QVBoxLayout,
)


class GoToDialog(QDialog):
    def __init__(self, total: int, current: int, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Go to page")
        self.setMinimumWidth(260)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Page number (1 – {total}):"))
        self.spin = QSpinBox()
        self.spin.setRange(1, max(1, total))
        self.spin.setValue(current + 1)
        self.spin.selectAll()
        lay.addWidget(self.spin)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def page_index(self) -> int:
        return self.spin.value() - 1

    @staticmethod
    def get_page(total: int, current: int, parent=None) -> int | None:
        dlg = GoToDialog(total, current, parent)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            return dlg.page_index()
        return None
