"""Scan capture and cleanup commands separated from the window controller."""
from functools import partial
from PyQt6.QtCore import QObject
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QFormLayout, QComboBox, QCheckBox, QSpinBox, QLabel,
                            QDialogButtonBox, QMessageBox, QInputDialog)
from app.state.document_state import DocumentState
from app.state.document_job import apply_document_bytes
from app.ui.dialogs.pdf_preview_dialog import PdfPreviewDialog
from app.ui.dialogs.responsive import fit_dialog
from app.tools import scanner, scan_cleanup
from app.ui import messages


class ScanController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window

    def capture(self):
        def listed(revision, result):
            if not result.ok:
                messages.report(self.window, "Scanner", "", result.message)
                return
            devices = result.payload
            if not devices:
                QMessageBox.information(self.window, "Scanner", "No WIA scanner is connected. Connect a scanner or use Create PDF from images.")
                return
            labels = [f"{i+1}. {d['name']}" for i, d in enumerate(devices)]
            choice, ok = QInputDialog.getItem(self.window, "Scan one page", "Which scanner should BMO use?",
                                             labels, 0, False)
            if not ok:
                return
            device = devices[labels.index(choice)]
            def scanned(rev, result):
                if result.ok:
                    state = DocumentState()
                    state.load_bytes(result.payload)
                    self.window._add_tab(state)
                elif not result.cancelled:
                    messages.report(self.window, "Scanner", "", result.message)
            self.window._run_job("Scan one page", partial(scanner.acquire, device_id=device['id']),
                                 source=None, on_done=scanned)
        self.window._run_job("Find scanners", scanner.list_scanners, source=None, on_done=listed)

    def cleanup(self):
        state = self.window.current_state()
        if not state or not state.is_open:
            return
        dialog = QDialog(self.window)
        dialog.setWindowTitle("Clean scanned pages")
        layout = QVBoxLayout(dialog)
        note = QLabel("Clean image-only pages before running OCR. Pages with searchable text are skipped.")
        note.setWordWrap(True)
        layout.addWidget(note)
        form = QFormLayout()
        mode = QComboBox()
        for label, value in (("Grayscale", "grayscale"), ("Black and white", "black_white"), ("Color", "color")):
            mode.addItem(label, value)
        form.addRow("Output", mode)
        rotation = QComboBox()
        for angle in (0, 90, 180, 270):
            rotation.addItem(f"{angle}° counterclockwise", angle)
        form.addRow("Orientation correction", rotation)
        skew = QCheckBox("Automatically straighten skew up to 5°")
        skew.setChecked(True)
        form.addRow(skew)
        dpi = QSpinBox()
        dpi.setRange(100, 400)
        dpi.setValue(200)
        form.addRow("Resolution (DPI)", dpi)
        layout.addLayout(form)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Prepare preview")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        fit_dialog(dialog)
        if not dialog.exec():
            return
        original = state.snapshot()
        def done(revision, result):
            if not result.ok:
                if not result.cancelled:
                    messages.report(self.window, "Scan cleanup", "", result.message)
                return
            data, count = result.payload
            if not count:
                QMessageBox.information(self.window, "Scan cleanup", "No image-only pages need cleanup.")
                return
            preview = PdfPreviewDialog(original, data, "Review scan cleanup",
                f"{count} scanned page(s) will be replaced with cleaned images. Other pages and document metadata stay in place. Run OCR after applying.", self.window)
            if preview.exec() and not apply_document_bytes(state, revision, data):
                QMessageBox.warning(self.window, "Scan cleanup", "The document changed. Prepare a new preview.")
        self.window._run_job("Prepare scan cleanup", partial(scan_cleanup.clean_document,
            mode=mode.currentData(), deskew=skew.isChecked(), rotation=rotation.currentData(), dpi=dpi.value()),
            state=state, on_done=done)
