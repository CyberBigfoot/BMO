"""Search selected folders locally and navigate to a page in the normal viewer."""
from functools import partial
from pathlib import Path

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import (QCheckBox, QDialog, QDialogButtonBox, QFileDialog, QHBoxLayout, QLabel,
                             QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout)
from app.state.settings import get_settings
from app.tools import pdf_folders
from app.ui.dialogs.responsive import fit_dialog
from app.ui.dialogs.workflow_common import button, run_work


class FolderSearch(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Search my PDF folders")
        self.resize(800, 600)
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Folders to search, including subfolders"))
        self.folders = QListWidget()
        self.folders.setMaximumHeight(100)
        self.folders.addItems([p for p in get_settings().get("pdf_search_folders", [])
                               if isinstance(p, str)])
        layout.addWidget(self.folders)
        row = QHBoxLayout()
        layout.addLayout(row)
        button(row, "Add folder…", self.add_folder)
        button(row, "Remove folder", self.remove_folder)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Word or exact phrase")
        self.query.setAccessibleName("Search phrase")
        row = QHBoxLayout()
        layout.addLayout(row)
        row.addWidget(self.query, 1)
        self.search_button = button(row, "Search", self.search)
        self.search_button.setDefault(True)
        self.ocr = QCheckBox("Read scanned pages using local English OCR")
        self.ocr.setChecked(True)
        layout.addWidget(self.ocr)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.results = QListWidget()
        self.results.setWordWrap(True)
        self.results.setAccessibleName("Matching PDF pages")
        layout.addWidget(self.results, 1)
        self.skipped = QListWidget()
        self.skipped.setAccessibleName("Skipped files and folders")
        self.skipped.setMaximumHeight(78)
        self.skipped.hide()
        layout.addWidget(self.skipped)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        self.open_page = buttons.addButton("Open selected page", QDialogButtonBox.ButtonRole.ActionRole)
        self.open_page.clicked.connect(self.accept)
        self.open_page.setEnabled(False)
        self.open_page.setAutoDefault(False)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)
        self.results.itemActivated.connect(lambda _: self.accept())
        self.results.currentRowChanged.connect(lambda row: self.open_page.setEnabled(row >= 0))
        self.query.textChanged.connect(self.reset_results)
        self.ocr.toggled.connect(self.reset_results)
        self.reset_results()
        fit_dialog(self)
        self.query.setFocus()

    def paths(self):
        return [self.folders.item(i).text() for i in range(self.folders.count())]

    def folders_changed(self):
        get_settings().set("pdf_search_folders", self.paths())
        self.reset_results()

    def add_folder(self):
        path = QFileDialog.getExistingDirectory(self, "Choose a PDF folder")
        if path and Path(path) not in {Path(p) for p in self.paths()}:
            self.folders.addItem(path)
            self.folders_changed()

    def remove_folder(self):
        if self.folders.currentRow() >= 0:
            self.folders.takeItem(self.folders.currentRow())
            self.folders_changed()

    def reset_results(self, *_):
        self.results.clear()
        self.skipped.hide()
        self.summary.clear()
        self.search_button.setEnabled(bool(self.paths() and self.query.text().strip()))

    def search(self):
        self.reset_results()
        if not self.search_button.isEnabled():
            return
        result = run_work(self, "Search my PDF folders", partial(pdf_folders.search,
                          folders=self.paths(), query=self.query.text(), recognize=self.ocr.isChecked()))
        if result is None:
            return
        hits, total, scanned, skipped, errors = result
        self.summary.setText(f"{total} matching page(s) across {scanned} PDF(s) checked. {skipped} skipped."
                             + (f" Showing the first {len(hits)} matches." if total > len(hits) else ""))
        self.skipped.clear()
        self.skipped.addItems(errors)
        self.skipped.setVisible(bool(errors))
        for path, page, context in hits:
            item = QListWidgetItem(f"{Path(path).name} · p. {page + 1}\n{context}")
            item.setToolTip(path)
            item.setData(Qt.ItemDataRole.UserRole, (path, page))
            self.results.addItem(item)
        if hits:
            self.results.setCurrentRow(0)


def search_folders(window):
    dialog = FolderSearch(window)
    try:
        if dialog.exec() and dialog.results.currentItem():
            path, page = dialog.results.currentItem().data(Qt.ItemDataRole.UserRole)
            if window.open_path(path):
                canvas = window.current_canvas()
                # Opening a recent file schedules view restoration in this same event loop.
                QTimer.singleShot(0, lambda: window.go_to_page(page) if window.current_canvas() is canvas else None)
    finally:
        dialog.deleteLater()
