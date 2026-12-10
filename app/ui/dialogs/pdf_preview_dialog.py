"""Bounded page previews for reviewing a complete document transformation."""
import fitz
from PyQt6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QSpinBox, QDialogButtonBox
from app.ui.pdf_preview import PdfPagePreview


class PdfPreviewDialog(QDialog):
    def __init__(self, original, output, title, description, parent=None):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(950, 680)
        self._documents = (original, output)
        root = QVBoxLayout(self)
        note = QLabel(description)
        note.setWordWrap(True)
        root.addWidget(note)
        self.page = QSpinBox()
        with fitz.open(stream=output, filetype="pdf") as doc:
            self.page.setRange(1, len(doc))
        self.page.setPrefix("Page ")
        self.page.setAccessibleName("Preview page")
        self.page.valueChanged.connect(self._render)
        root.addWidget(self.page)
        row = QHBoxLayout()
        self.images = []
        for title in ("Original", "Result"):
            column = QVBoxLayout()
            column.addWidget(QLabel(title))
            image = PdfPagePreview()
            image.setAccessibleName(title + " PDF preview")
            column.addWidget(image, 1)
            row.addLayout(column, 1)
            self.images.append(image)
        root.addLayout(row, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._render()

        from app.ui.dialogs.responsive import fit_dialog
        fit_dialog(self)

    def _render(self, *args):
        for data, label in zip(self._documents, self.images):
            with fitz.open(stream=data, filetype="pdf") as doc:
                page_index = min(len(doc)-1, self.page.value()-1)
            label.set_pdf(data, page_index)
