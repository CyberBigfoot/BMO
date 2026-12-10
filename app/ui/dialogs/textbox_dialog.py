"""Text box dialog — type the text and choose its font, size, alignment, color.

Used both when inserting a new text box and when editing an existing one
(double-click a text box with the Select tool). All fonts here are PDF base-14
faces, which is the full set FreeText annotations can render portably.
"""
from __future__ import annotations

from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QPlainTextEdit,
    QSpinBox,
    QVBoxLayout,
)

from app.ui.widgets import ColorButton

# Friendly label -> PyMuPDF FreeText font code.
TEXT_FONTS = {
    "Sans (Helvetica)": "helv",
    "Sans Bold": "hebo",
    "Sans Italic": "heit",
    "Serif (Times)": "tiro",
    "Serif Bold": "tibo",
    "Serif Italic": "tiit",
    "Mono (Courier)": "cour",
    "Mono Bold": "cobo",
}
_CODE_TO_LABEL = {code: label for label, code in TEXT_FONTS.items()}
_ALIGN_LABELS = ["Left", "Center", "Right"]   # index == fitz TEXT_ALIGN_* constant


class TextBoxDialog(QDialog):
    def __init__(self, parent=None, *, text: str = "", fontname: str = "helv",
                 fontsize: float = 14, align: int = 0, color=None,
                 editing: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edit text box" if editing else "Text box")
        self.setMinimumWidth(420)
        lay = QVBoxLayout(self)

        lay.addWidget(QLabel("Text"))
        self.text = QPlainTextEdit()
        self.text.setPlainText(text)
        self.text.setMinimumHeight(90)
        lay.addWidget(self.text)

        form = QFormLayout()
        self.font = QComboBox()
        self.font.addItems(TEXT_FONTS.keys())
        self.font.setCurrentText(_CODE_TO_LABEL.get(fontname, "Sans (Helvetica)"))
        form.addRow("Font:", self.font)

        self.size = QSpinBox()
        self.size.setRange(6, 96)
        self.size.setValue(int(round(fontsize)) or 14)
        self.size.setSuffix(" pt")
        form.addRow("Size:", self.size)

        self.align = QComboBox()
        self.align.addItems(_ALIGN_LABELS)
        self.align.setCurrentIndex(align if 0 <= align < len(_ALIGN_LABELS) else 0)
        form.addRow("Placement:", self.align)

        self.color = ColorButton(color or QColor("#1A1F2E"))
        form.addRow("Text color:", self.color)
        lay.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(
            "Save" if editing else "Add")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        self.text.setFocus()

    def values(self) -> dict:
        return {
            "text": self.text.toPlainText(),
            "fontname": TEXT_FONTS.get(self.font.currentText(), "helv"),
            "fontsize": float(self.size.value()),
            "align": self.align.currentIndex(),
            "color": self.color.color(),
        }
