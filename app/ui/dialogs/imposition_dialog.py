"""Booklet / N-up dialog — layout, sheet size, margin, with a live summary."""
from __future__ import annotations

import math

from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QLabel,
    QVBoxLayout,
)


class ImpositionDialog(QDialog):
    def __init__(self, parent=None, page_count: int = 0,
                 is_encrypted: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle("Booklet / N-up")
        self.setMinimumWidth(380)
        self._page_count = page_count
        lay = QVBoxLayout(self)

        form = QFormLayout()
        self.layout_combo = QComboBox()
        self.layout_combo.addItem("Booklet (saddle-stitch)", "booklet")
        self.layout_combo.addItem("2 pages per sheet", "2up")
        self.layout_combo.addItem("4 pages per sheet", "4up")
        self.layout_combo.currentIndexChanged.connect(self._update_info)
        form.addRow("Layout:", self.layout_combo)

        self.sheet_combo = QComboBox()
        self.sheet_combo.addItem("Letter", "letter")
        self.sheet_combo.addItem("A4", "a4")
        form.addRow("Sheet size:", self.sheet_combo)

        self.margin = QDoubleSpinBox()
        self.margin.setRange(0.0, 72.0)
        self.margin.setSingleStep(3.0)
        self.margin.setValue(18.0)
        self.margin.setSuffix(" pt")
        form.addRow("Margin:", self.margin)
        lay.addLayout(form)

        self._info = QLabel("")
        self._info.setObjectName("Muted")
        self._info.setWordWrap(True)
        lay.addWidget(self._info)

        if is_encrypted:
            warn = QLabel("Note: the imposed copy is a new, unencrypted "
                          "document intended for printing.")
            warn.setObjectName("Muted")
            warn.setWordWrap(True)
            lay.addWidget(warn)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Create")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self._update_info()

    def _update_info(self) -> None:
        n = self._page_count
        mode = self.layout_combo.currentData()
        if mode == "booklet":
            padded = max(4, (n + 3) // 4 * 4)
            blanks = padded - n
            text = (f"{n} pages → {padded // 2} sides on {padded // 4} sheet(s), "
                    "landscape, two pages per side.")
            if blanks:
                text += f" {blanks} blank cell(s) pad the last sheet."
            text += " Print double-sided (flip on short edge), then fold."
        elif mode == "2up":
            text = (f"{n} pages → {math.ceil(n / 2)} landscape sheet(s), "
                    "two pages side by side.")
        else:
            text = (f"{n} pages → {math.ceil(n / 4)} portrait sheet(s), "
                    "2×2 grid.")
        self._info.setText(text + " The result opens in a new tab.")

    def values(self) -> dict:
        return {
            "mode": self.layout_combo.currentData(),
            "sheet": self.sheet_combo.currentData(),
            "margin": self.margin.value(),
        }
