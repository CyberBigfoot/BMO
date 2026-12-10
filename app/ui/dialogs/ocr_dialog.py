"""Recognize text: choose pages and language; the rest has sensible defaults."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.state.settings import get_settings
from app.tools import ocr as ocr_tool
from app.ui.dialogs.responsive import fit_dialog
from app.ui import messages

_QUALITY = (("Fast", 200), ("Standard", ocr_tool.DEFAULT_DPI), ("Small or faint print", 450))


def parse_pages(text: str, total: int) -> list[int]:
    """``1, 3-5`` → [0, 2, 3, 4]. Raises ValueError for anything else."""
    out = []
    for part in text.split(","):
        first, dash, last = part.partition("-")
        start = int(first)
        end = int(last) if dash else start
        if not 1 <= start <= end <= total:
            raise ValueError("outside the document")
        out.extend(range(start - 1, end))
    return list(dict.fromkeys(out))


class OcrDialog(QDialog):
    def __init__(self, parent=None, state=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Recognize text")
        self.setMinimumWidth(420)
        self.state = state
        self._job = None
        total = state.page_count if state is not None and state.is_open else 0
        self.scanned = ocr_tool.scanned_pages(state.doc) if total else []
        lay = QVBoxLayout(self)
        lay.setSpacing(12)
        intro = QLabel("Turns scanned words into text you can search, copy and edit. The pages look the same afterwards.")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        # ---- which pages
        self.group = QButtonGroup(self)
        count = len(self.scanned)
        if count:
            label = (f"The {count} pages with scans or pictures" if count > 1
                     else f"The page with a scan or picture (page {self.scanned[0] + 1})")
        else:
            label = "Pages with scans or pictures (none found)"
        self.scanned_choice = QRadioButton(label)
        self.scanned_choice.setEnabled(bool(count))
        current = state.current_page if total else 0
        self.current_choice = QRadioButton(f"Current page ({current + 1})" if total else "Current page")
        self.all_choice = QRadioButton(f"All {total} pages" if total > 1 else "All pages")
        self.range_choice = QRadioButton("Pages")
        self.range = QLineEdit()
        self.range.setPlaceholderText("For example 1, 3-5")
        self.range.setAccessibleName("Pages to recognize")
        self.range.setEnabled(False)
        for choice in (self.scanned_choice, self.current_choice, self.all_choice, self.range_choice):
            self.group.addButton(choice)
            if choice is self.range_choice:
                row = QHBoxLayout()
                row.addWidget(choice)
                row.addWidget(self.range, 1)
                lay.addLayout(row)
            else:
                lay.addWidget(choice)
        self.range_choice.toggled.connect(self.range.setEnabled)
        self.range_choice.toggled.connect(lambda on: on and self.range.setFocus())
        (self.scanned_choice if count else self.all_choice).setChecked(True)
        single = total <= 1
        for widget in (self.current_choice, self.range_choice, self.range):
            widget.setVisible(not single)
        for widget in (self.scanned_choice, self.all_choice):
            widget.setVisible(not single)
        self.note = QLabel("This document already has text you can select. Recognize it anyway to read words inside pictures.")
        self.note.setObjectName("Muted")
        self.note.setWordWrap(True)
        self.note.setVisible(bool(total) and not count)
        lay.addWidget(self.note)

        # ---- language
        form = QFormLayout()
        language_row = QHBoxLayout()
        self.language = QComboBox()
        self._refresh_languages()
        chosen = self.language.findData(get_settings().get("ocr_language", "eng"))
        if chosen >= 0:
            self.language.setCurrentIndex(chosen)
        install = QPushButton("Add language…")
        install.clicked.connect(self._install_language)
        language_row.addWidget(self.language, 1)
        language_row.addWidget(install)
        form.addRow("Language", language_row)
        lay.addLayout(form)

        # ---- rarely needed
        self.more = QToolButton()
        self.more.setText("More options")
        self.more.setCheckable(True)
        self.more.setAutoRaise(True)
        self.more.setArrowType(Qt.ArrowType.RightArrow)
        self.more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        lay.addWidget(self.more)
        self.details = QWidget()
        details = QFormLayout(self.details)
        details.setContentsMargins(0, 0, 0, 0)
        self.quality = QComboBox()
        for label, dpi in _QUALITY:
            self.quality.addItem(label, dpi)
        self.quality.setCurrentIndex(1)
        details.addRow("Print quality", self.quality)
        self.details.hide()
        lay.addWidget(self.details)
        self.more.toggled.connect(self._show_more)

        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color: #D95757;")
        self.error.hide()
        lay.addWidget(self.error)
        available = ocr_tool.is_available()
        if not available:
            self._fail(ocr_tool.unavailable_message())

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.run_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.run_button.setText("Recognize text")
        self.run_button.setObjectName("Primary")
        self.run_button.setDefault(True)
        self.run_button.setEnabled(available and self.language.count() > 0)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        fit_dialog(self)

    def _show_more(self, on):
        self.details.setVisible(on)
        self.more.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)

    def _fail(self, message):
        self.error.setText(message)
        self.error.show()

    def _accept(self):
        if self.range_choice.isChecked():
            try:
                parse_pages(self.range.text(), self.state.page_count)
            except ValueError:
                self._fail(f"Enter page numbers from 1 to {self.state.page_count}, for example 1, 3-5.")
                self.range.setFocus()
                return
        self.accept()

    def _refresh_languages(self):
        from app.tools.ocr_languages import installed
        present = installed()
        self.language.clear()
        for name, code in ocr_tool.LANGUAGES.items():
            if code in present:
                self.language.addItem(name, code)

    def _install_language(self):
        from app.tools.ocr_languages import installed, install
        from app.state.document_job import DocumentJob
        from app.ui.job_progress import JobProgressDialog
        from functools import partial
        available = [name for name, code in ocr_tool.LANGUAGES.items() if code not in installed()]
        if not available:
            QMessageBox.information(self, "Add language", "Every available language is already installed.")
            return
        name, ok = QInputDialog.getItem(self, "Add language",
                                       "Which language should BMO download for text recognition?",
                                       available, 0, False)
        if not ok:
            return
        code = ocr_tool.LANGUAGES[name]
        self._job = DocumentJob(0, None, None, partial(install, code=code), parent=self)

        def done(rev, result):
            if result.ok:
                self._refresh_languages()
                self.language.setCurrentIndex(self.language.findData(code))
                self.run_button.setEnabled(self.language.count() > 0)
            elif not result.cancelled:
                messages.report(self, "Add language", "", result.message)
        self._job.completed.connect(done)
        JobProgressDialog("Add language", self._job, self)
        self._job.start()

    def done(self, result):
        if self._job and self._job.isRunning():
            self._job.cancel()
            if not self._job.wait(5000):
                return
        super().done(result)

    def pages(self):
        """Chosen page numbers (0-based), or None for every page."""
        if self.state is None or self.all_choice.isChecked():
            return None if self.state is None else list(range(self.state.page_count))
        if self.scanned_choice.isChecked():
            return list(self.scanned)
        if self.current_choice.isChecked():
            return [self.state.current_page]
        return parse_pages(self.range.text(), self.state.page_count)

    def values(self) -> dict:
        return {
            "language": self.language.currentData(),
            "dpi": self.quality.currentData(),
            "skip_text_pages": False,
            "pages": self.pages(),
        }
