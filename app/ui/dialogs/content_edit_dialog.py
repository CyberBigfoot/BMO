"""Existing content editor with an exact PDF preview before applying."""
from pathlib import Path
import fitz
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QPlainTextEdit,
    QDoubleSpinBox, QComboBox, QLabel, QPushButton, QDialogButtonBox, QFileDialog,
    QScrollArea, QMessageBox, QWidget)
from app.editor import content_editor as engine
from app.ui.pdf_preview import PdfPagePreview
from app.ui import messages


class ContentEditDialog(QDialog):
    def __init__(self, data, page_index, content, kind, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit existing text" if kind == "text" else "Edit existing image")
        if kind == "text" and content.invisible:
            self.setWindowTitle("Correct invisible OCR text")
        self.resize(940, 650)
        self.data, self.page_index, self.content, self.kind = data, page_index, content, kind
        self.output = None
        self.replacement = None
        root = QVBoxLayout(self)
        row = QHBoxLayout()
        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        self.geometry_inputs = []
        rect = fitz.Rect(content.rect if kind == "text" else content["bbox"])
        if kind == "text":
            if content.rotation in (90, 270): rect.x1 += 1.0
            else: rect.y1 += 1.0
        for label, value in zip(("Left (pt)", "Top (pt)", "Width (pt)", "Height (pt)"),
                                (rect.x0, rect.y0, rect.width, rect.height)):
            spin = QDoubleSpinBox()
            spin.setRange(0, 20000)
            spin.setDecimals(2)
            spin.setValue(value)
            spin.setAccessibleName(label)
            spin.valueChanged.connect(self._invalidate)
            self.geometry_inputs.append(spin)
            form.addRow(label, spin)
        if kind == "text":
            self.text = QPlainTextEdit(content.text)
            self.text.setMinimumWidth(180)
            self.text.setAccessibleName("Paragraph text")
            self.text.textChanged.connect(self._invalidate)
            form.addRow("Text", self.text)
            self.font_input = QComboBox()
            self.font_input.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            self.font_input.setMinimumContentsLength(12)
            self.font_input.setToolTip("Preserve original fonts and styles, or choose one font for the paragraph.")
            for label, key in (("Original styles", "original"), ("Helvetica", "helv"),
                               ("Times Roman", "tiro"), ("Courier", "cour")):
                self.font_input.addItem(label, key)
            self.font_input.currentIndexChanged.connect(self._invalidate)
            form.addRow("Font", self.font_input)
            self.font_size = QDoubleSpinBox()
            self.font_size.setRange(1, 300)
            self.font_size.setValue(content.size)
            self.font_size.valueChanged.connect(self._invalidate)
            form.addRow("Base font size", self.font_size)
            self.spacing = QDoubleSpinBox()
            self.spacing.setRange(.8, 3)
            self.spacing.setSingleStep(.05)
            self.spacing.setValue(1.15)
            self.spacing.valueChanged.connect(self._invalidate)
            form.addRow("Line spacing", self.spacing)
        else:
            choose = QPushButton("Choose replacement image…")
            choose.clicked.connect(self._choose_image)
            form.addRow(choose)
            self.rotation = QComboBox()
            for angle in (0, 90, 180, 270):
                self.rotation.addItem(f"{angle}°", angle)
            self.rotation.currentIndexChanged.connect(self._invalidate)
            form.addRow("Rotation", self.rotation)
        preview = QPushButton("Preview changes")
        preview.clicked.connect(self._preview)
        form.addRow(preview)
        note = QLabel("Preview before applying. Unchanged text keeps its fonts, colors and emphasis; new text inherits the adjacent style. Text reflows within the box. Changes can be undone." if kind == "text" else "Preview before applying. Changes can be undone.")
        note.setWordWrap(True)
        form.addRow(note)
        controls = QWidget()
        controls.setLayout(form)
        controls_scroll = QScrollArea()
        controls_scroll.setWidgetResizable(True)
        controls_scroll.setWidget(controls)
        controls_scroll.setMinimumWidth(280)
        row.addWidget(controls_scroll, 1)
        self.preview = PdfPagePreview()
        self.preview.setAccessibleName("Edited page preview")
        row.addWidget(self.preview, 2)
        root.addLayout(row, 1)
        self.buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        root.addWidget(self.buttons)
        self._invalidate()
        self._render(data)

        from app.ui.dialogs.responsive import fit_dialog
        fit_dialog(self)

    def _invalidate(self, *args):
        self.output = None
        if hasattr(self, "buttons"):
            self.buttons.button(QDialogButtonBox.StandardButton.Apply).setEnabled(False)

    def _choose_image(self):
        path, _ = QFileDialog.getOpenFileName(self, "Replacement image", "", "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp)")
        if path:
            try:
                self.replacement = Path(path).read_bytes()
                self._invalidate()
            except OSError as exc:
                messages.report(self, "Image", "", exc)

    def _preview(self):
        x, y, width, height = [v.value() for v in self.geometry_inputs]
        rect = (x, y, x+width, y+height)
        try:
            if self.kind == "text":
                data = engine.replace_text(self.data, self.page_index, self.content,
                    self.text.toPlainText(), rect, self.font_input.currentData(), self.font_size.value(), self.spacing.value())
            elif self.replacement is None and self.rotation.currentData() == 0:
                data = engine.transform_image(self.data, self.page_index, self.content, rect)
            else:
                data = engine.replace_image(self.data, self.page_index, self.content["xref"], rect,
                                            self.replacement, self.rotation.currentData())
            self._render(data)
            self.output = data
            self.buttons.button(QDialogButtonBox.StandardButton.Apply).setEnabled(True)
        except Exception as exc:
            self._invalidate()
            messages.report(self, "Cannot apply this edit", "", exc)

    def _render(self, data):
        self.preview.set_pdf(data, self.page_index)
