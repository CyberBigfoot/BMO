"""Export pages as images: format, sharpness and which pages, on one screen.

Replaces three separate prompts ("Format: png", "Resolution (DPI)") and makes
the page choice visible; before, a selected thumbnail quietly limited the
export to that page.
"""
from __future__ import annotations

from PyQt6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QDialogButtonBox, QFormLayout,
                             QLabel, QRadioButton, QVBoxLayout, QWidget)

from app.tools.page_manager import format_page_range

FORMATS = (("PNG picture (sharp, best for text)", "png"),
           ("JPEG picture (smaller, best for photos)", "jpg"),
           ("TIFF picture (for archives and print shops)", "tiff"),
           ("SVG drawing (scales to any size)", "svg"))
SHARPNESS = (("Screen (96 dpi)", 96), ("Standard (150 dpi)", 150),
             ("Print (300 dpi)", 300), ("Very sharp (600 dpi, large files)", 600))


class ExportImagesDialog(QDialog):
    def __init__(self, page_count: int, current: int, selected: list[int], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Export pages as images")
        self.page_count, self.current = page_count, current
        self.selected = sorted(set(selected))
        lay = QVBoxLayout(self)
        intro = QLabel("Each page becomes its own picture file in the folder you choose next.")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        form = QFormLayout()
        self.format = QComboBox()
        for label, _code in FORMATS:
            self.format.addItem(label)
        form.addRow("Save as:", self.format)
        self.sharpness = QComboBox()
        for label, _dpi in SHARPNESS:
            self.sharpness.addItem(label)
        self.sharpness.setCurrentIndex(1)
        form.addRow("Sharpness:", self.sharpness)
        self.format.currentIndexChanged.connect(
            lambda _i: self.sharpness.setEnabled(self.values()[0] != "svg"))
        lay.addLayout(form)

        pages_box = QWidget()
        pages_lay = QVBoxLayout(pages_box)
        pages_lay.setContentsMargins(0, 0, 0, 0)
        pages_lay.addWidget(QLabel("Pages:"))
        self.group = QButtonGroup(self)
        self.all = QRadioButton(f"All {page_count} pages")
        self.this = QRadioButton(f"Only the current page ({current + 1})")
        options = [self.all, self.this]
        self.chosen = None
        if len(self.selected) > 1:
            self.chosen = QRadioButton(f"The selected pages ({format_page_range(self.selected)})")
            options.append(self.chosen)
        for button in options:
            self.group.addButton(button)
            pages_lay.addWidget(button)
        (self.chosen or self.all).setChecked(True)
        lay.addWidget(pages_box)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Choose folder…")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def values(self) -> tuple[str, int, list[int]]:
        """(format code, dpi, 0-based pages)."""
        fmt = FORMATS[self.format.currentIndex()][1]
        dpi = SHARPNESS[self.sharpness.currentIndex()][1]
        if self.this.isChecked():
            pages = [self.current]
        elif self.chosen is not None and self.chosen.isChecked():
            pages = list(self.selected)
        else:
            pages = list(range(self.page_count))
        return fmt, dpi, pages
