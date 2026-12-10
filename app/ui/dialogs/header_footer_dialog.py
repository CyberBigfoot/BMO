"""Add Header/Footer dialog with six slots and fill-in values.

Page numbers, the date and the file name are added with buttons, as in
Acrobat's Insert Page Number / Insert Date, rather than by typing {page}.
"""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QObject
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from app.tools._util import FONT_MAP
from app.ui.widgets import ColorButton

#: (button label, value written into the text, what it becomes on page 3 of 12)
FILL_INS = (("Page number", "{page}", "3"), ("Total pages", "{total}", "12"),
            ("Date", "{date}", "today's date"), ("File name", "{filename}", "the file name"))


class _FocusTracker(QObject):
    def __init__(self, dialog) -> None:
        super().__init__(dialog)
        self.dialog = dialog

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.FocusIn:
            self.dialog.last_field = obj
        return False


class HeaderFooterDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add header & footer")
        self.setMinimumWidth(560)
        lay = QVBoxLayout(self)

        hint = QLabel("Type text in any box. Click a box, then a button below to add a value "
                      "that changes on each page. Leave a box empty to skip it.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        tracker = _FocusTracker(self)
        self.fields: dict[str, QLineEdit] = {}
        for title, prefix in (("Header (top of each page)", "header"),
                              ("Footer (bottom of each page)", "footer")):
            box = QGroupBox(title)
            grid = QGridLayout(box)
            for col, side in enumerate(("left", "center", "right")):
                grid.addWidget(QLabel(side.capitalize()), 0, col)
                edit = QLineEdit()
                edit.installEventFilter(tracker)
                self.fields[f"{prefix}_{side}"] = edit
                grid.addWidget(edit, 1, col)
            lay.addWidget(box)
        self.fields["footer_center"].setText("Page {page} of {total}")
        self.last_field = self.fields["footer_center"]

        insert_row = QHBoxLayout()
        insert_row.addWidget(QLabel("Add:"))
        for label, token, example in FILL_INS:
            button = QPushButton(label)
            button.setToolTip(f"Adds {token} to the box you clicked last; "
                              f"it shows as {example} on the page.")
            button.clicked.connect(lambda _=False, t=token: self._insert(t))
            insert_row.addWidget(button)
        insert_row.addStretch(1)
        lay.addLayout(insert_row)

        form = QFormLayout()
        self.font = QComboBox()
        self.font.addItems(FONT_MAP.keys())
        form.addRow("Font:", self.font)
        self.size = QSpinBox()
        self.size.setRange(6, 48)
        self.size.setValue(10)
        self.size.setSuffix(" pt")
        form.addRow("Font size:", self.size)
        self.color = ColorButton("#1A1F2E")
        form.addRow("Color:", self.color)
        self.margin = QSpinBox()
        self.margin.setRange(8, 144)
        self.margin.setValue(36)
        self.margin.setSuffix(" pt")
        self.margin.setToolTip("Measured in points: 72 points is one inch (2.54 cm).")
        form.addRow("Distance from page edge:", self.margin)
        lay.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Apply")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _insert(self, token: str) -> None:
        field = self.last_field
        field.insert(token)
        field.setFocus()

    def values(self) -> dict:
        return {
            "segments": {k: e.text() for k, e in self.fields.items()},
            "font": self.font.currentText(),
            "fontsize": self.size.value(),
            "color": self.color.color(),
            "margin": self.margin.value(),
        }
