"""Bates Numbering dialog."""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QSpinBox,
    QVBoxLayout,
)

from app.tools._util import FONT_MAP
from app.ui.widgets import ColorButton

_POSITIONS = [
    ("Bottom right", "bottom_right"),
    ("Bottom center", "bottom_center"),
    ("Bottom left", "bottom_left"),
    ("Top right", "top_right"),
    ("Top center", "top_center"),
    ("Top left", "top_left"),
]


class BatesDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Bates Numbering")
        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)
        form = QFormLayout()

        self.prefix = QLineEdit("BMO")
        form.addRow("Prefix:", self.prefix)
        self.suffix = QLineEdit("")
        form.addRow("Suffix:", self.suffix)
        self.start = QSpinBox()
        self.start.setRange(0, 9_999_999)
        self.start.setValue(1)
        form.addRow("Start number:", self.start)
        self.digits = QSpinBox()
        self.digits.setRange(1, 12)
        self.digits.setValue(6)
        form.addRow("Digits:", self.digits)
        self.position = QComboBox()
        for label, key in _POSITIONS:
            self.position.addItem(label, key)
        form.addRow("Position:", self.position)
        self.font = QComboBox()
        self.font.addItems(FONT_MAP.keys())
        form.addRow("Font:", self.font)
        self.size = QSpinBox()
        self.size.setRange(6, 24)
        self.size.setValue(9)
        form.addRow("Font size:", self.size)
        self.color = ColorButton("#1A1F2E")
        form.addRow("Color:", self.color)
        lay.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Apply")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def values(self) -> dict:
        return {
            "prefix": self.prefix.text(),
            "suffix": self.suffix.text(),
            "start": self.start.value(),
            "digits": self.digits.value(),
            "position": self.position.currentData(),
            "font": self.font.currentText(),
            "fontsize": self.size.value(),
            "color": self.color.color(),
        }
