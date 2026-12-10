"""Batch processing — choose files, an operation, and where output goes."""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QInputDialog,
    QListWidget,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.tools import ocr as ocr_tool
from app.tools.batch import OPERATIONS
from app.tools import recipes
from app.ui import messages

_PDF_FILTER = "PDF documents (*.pdf)"


class BatchDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Batch Processing")
        self.setMinimumSize(560, 520)
        lay = QVBoxLayout(self)

        # --- Files ---
        lay.addWidget(QLabel("PDF files to process:"))
        self.files = QListWidget()
        lay.addWidget(self.files, 1)
        file_row = QHBoxLayout()
        add_files = QPushButton("Add Files…")
        add_folder = QPushButton("Add Folder…")
        remove = QPushButton("Remove Selected")
        clear = QPushButton("Clear")
        add_files.clicked.connect(self._add_files)
        add_folder.clicked.connect(self._add_folder)
        remove.clicked.connect(self._remove_selected)
        clear.clicked.connect(self.files.clear)
        for b in (add_files, add_folder, remove, clear):
            file_row.addWidget(b)
        lay.addLayout(file_row)

        # --- Operation + per-operation options ---
        form = QFormLayout()
        self.operation = QComboBox()
        for key, label in OPERATIONS.items():
            self.operation.addItem(label, key)
        self.operation.currentIndexChanged.connect(self._on_operation_changed)
        form.addRow("Operation:", self.operation)
        lay.addLayout(form)

        self.options = QStackedWidget()
        self._option_pages: dict[str, QWidget] = {}
        self._build_option_pages()
        lay.addWidget(self.options)

        # Recipes reuse the operation editor above; credentials stay in memory only.
        self._steps = []
        self.steps = QListWidget()
        self.steps.setMaximumHeight(100)
        self.steps.setAccessibleName("Recipe steps in execution order")
        lay.addWidget(self.steps)
        recipe_row = QHBoxLayout()
        for label, callback in (("Add step", self._add_step), ("Remove step", self._remove_step),
                                ("Save recipe", self._save_recipe), ("Load recipe", self._load_recipe)):
            button = QPushButton(label)
            button.clicked.connect(callback)
            recipe_row.addWidget(button)
        lay.addLayout(recipe_row)
        self.resume = QCheckBox("Resume completed files when their hashes match")
        self.resume.setChecked(True)
        self.resume.setToolTip("Encrypted recipes run again to apply the current passwords.")
        lay.addWidget(self.resume)
        review_button = QPushButton("Approve a saved redaction review…")
        review_button.clicked.connect(self._approve_review)
        lay.addWidget(review_button)
        # --- Output folder ---
        out_row = QHBoxLayout()
        self.out_dir = QLineEdit()
        self.out_dir.setPlaceholderText("Output folder…")
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._choose_out)
        out_row.addWidget(QLabel("Save to:"))
        out_row.addWidget(self.out_dir, 1)
        out_row.addWidget(browse)
        lay.addLayout(out_row)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Run")
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self._on_operation_changed()

        from app.ui.dialogs.responsive import fit_dialog
        fit_dialog(self)

    def _approve_review(self):
        try:
            config = self.values()
            pending = recipes.pending_reviews(config["output_dir"], config["steps"])
            if not pending:
                raise ValueError("No pending review files for this recipe and output folder.")
            source, ok = QInputDialog.getItem(
                self, "Approve redaction review",
                "Which file's redactions have you checked and want to approve?",
                list(pending), 0, False)
            if not ok:
                return
            reviewed, _ = QFileDialog.getOpenFileName(self, "Choose the saved, reviewed PDF", config["output_dir"], _PDF_FILTER)
            if not reviewed:
                return
            answer = QMessageBox.question(self, "Confirm redaction review", "Have you checked every page, applied the necessary redactions, and saved the reviewed result? Remaining recipe steps will use this saved copy.", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer == QMessageBox.StandardButton.Yes:
                recipes.approve_review(config["output_dir"], config["steps"], source, reviewed)
                QMessageBox.information(self, "Review approved", "Run this recipe again to continue after the review step.")
        except Exception as exc:
            messages.report(self, "Redaction review", "", exc)

    def _refresh_steps(self):
        self.steps.clear()
        for i, step in enumerate(self._steps):
            self.steps.addItem(f"{i+1}. {OPERATIONS[step['operation']]}")

    def _add_step(self):
        config = self.values()
        self._steps.append({"operation": config["operation"], "options": config["options"]})
        self._refresh_steps()

    def _remove_step(self):
        row = self.steps.currentRow()
        if row >= 0:
            self._steps.pop(row)
            self._refresh_steps()

    def _save_recipe(self):
        from app.tools.recipes import public_steps, validate
        from app.state.settings import get_settings
        try:
            validate(self._steps)
        except ValueError as exc:
            messages.report(self, "Recipe", "", exc, "information")
            return
        name, ok = QInputDialog.getText(self, "Save recipe",
                                       "Name these steps so you can run them again (passwords are never saved):")
        if ok and name.strip():
            existing = get_settings().get("batch_recipes", [])
            existing = [r for r in existing if r.get("name") != name.strip()]
            existing.append({"name": name.strip(), "steps": public_steps(self._steps)})
            get_settings().set("batch_recipes", existing[-50:])

    def _load_recipe(self):
        from app.state.settings import get_settings
        from copy import deepcopy
        existing = get_settings().get("batch_recipes", [])
        if not existing:
            QMessageBox.information(self, "Recipe", "No saved recipes yet.")
            return
        name, ok = QInputDialog.getItem(self, "Load recipe", "Which saved steps do you want to use?",
                                       [r["name"] for r in existing], 0, False)
        if ok:
            self._steps = deepcopy(next(r["steps"] for r in existing if r["name"] == name))
            self._refresh_steps()
            if any(s["operation"] == "encrypt" for s in self._steps):
                self.operation.setCurrentIndex(self.operation.findData("encrypt"))

    # ------------------------------------------------------------- option pages
    def _build_option_pages(self) -> None:
        # compress / extract_text: no options
        for key in ("compress", "extract_text", "redact_review"):
            page = QWidget()
            QVBoxLayout(page).addWidget(QLabel("No options for this operation."))
            self._register_page(key, page)

        # watermark
        page = QWidget()
        f = QFormLayout(page)
        self.wm_text = QLineEdit("DRAFT")
        f.addRow("Watermark text:", self.wm_text)
        self._register_page("watermark", page)

        # encrypt
        page = QWidget()
        f = QFormLayout(page)
        self.enc_user = QLineEdit()
        self.enc_user.setEchoMode(QLineEdit.EchoMode.Password)
        self.enc_owner = QLineEdit()
        self.enc_owner.setEchoMode(QLineEdit.EchoMode.Password)
        f.addRow("User password:", self.enc_user)
        f.addRow("Owner password:", self.enc_owner)
        self._register_page("encrypt", page)

        # bates
        page = QWidget()
        f = QFormLayout(page)
        self.bates_prefix = QLineEdit("BMO")
        self.bates_start = QSpinBox()
        self.bates_start.setRange(0, 9_999_999)
        self.bates_start.setValue(1)
        f.addRow("Prefix:", self.bates_prefix)
        f.addRow("Start number:", self.bates_start)
        self._register_page("bates", page)

        # ocr
        page = QWidget()
        f = QFormLayout(page)
        self.ocr_lang = QComboBox()
        for name, code in ocr_tool.LANGUAGES.items():
            self.ocr_lang.addItem(name, code)
        self.ocr_skip = QCheckBox("Skip pages that already have text")
        self.ocr_skip.setChecked(True)
        f.addRow("Language:", self.ocr_lang)
        f.addRow("", self.ocr_skip)
        if not ocr_tool.is_available():
            warn = QLabel("Tesseract not found — OCR will fail until it's installed.")
            warn.setWordWrap(True)
            warn.setStyleSheet("color:#c0392b;")
            f.addRow(warn)
        self._register_page("ocr", page)

    def _register_page(self, key: str, page: QWidget) -> None:
        self._option_pages[key] = page
        self.options.addWidget(page)

    def _on_operation_changed(self) -> None:
        key = self.operation.currentData()
        self.options.setCurrentWidget(self._option_pages[key])

    # ------------------------------------------------------------------ files
    def _add_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add PDF files", "", _PDF_FILTER)
        self._add_paths(paths)

    def _add_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Add folder of PDFs")
        if folder:
            self._add_paths(sorted(str(p) for p in Path(folder).glob("*.pdf")))

    def _add_paths(self, paths) -> None:
        existing = {self.files.item(i).text() for i in range(self.files.count())}
        for p in paths:
            if p and p not in existing:
                self.files.addItem(p)
                existing.add(p)

    def _remove_selected(self) -> None:
        for item in self.files.selectedItems():
            self.files.takeItem(self.files.row(item))

    def _choose_out(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Output folder")
        if folder:
            self.out_dir.setText(folder)

    # ------------------------------------------------------------------ result
    def _file_list(self) -> list[str]:
        return [self.files.item(i).text() for i in range(self.files.count())]

    def _on_accept(self) -> None:
        if not self._file_list():
            QMessageBox.information(self, "Batch Processing", "Add at least one PDF file.")
            return
        if not self.out_dir.text().strip():
            QMessageBox.information(self, "Batch Processing", "Choose an output folder.")
            return
        from app.tools.recipes import validate
        config = self.values()
        try:
            validate(config["steps"])
        except ValueError as exc:
            messages.report(self, "Recipe", "", exc, "information")
            return
        if any(s["operation"] == "encrypt" for s in config["steps"]) and not (
                self.enc_user.text() or self.enc_owner.text()):
            QMessageBox.information(
                self, "Batch Processing", "Set at least one password to encrypt.")
            return
        self.accept()

    def values(self) -> dict:
        op = self.operation.currentData()
        options: dict = {}
        if op == "watermark":
            options = {"text": self.wm_text.text(), "position": "tile"}
        elif op == "encrypt":
            options = {"user_pw": self.enc_user.text(), "owner_pw": self.enc_owner.text()}
        elif op == "bates":
            options = {"prefix": self.bates_prefix.text(), "start": self.bates_start.value()}
        elif op == "ocr":
            options = {
                "language": self.ocr_lang.currentData(),
                "skip_text_pages": self.ocr_skip.isChecked(),
            }
        from copy import deepcopy
        steps = deepcopy(self._steps) or [{"operation": op, "options": options}]
        for step in steps:
            if step["operation"] == "encrypt":
                step["options"].update(user_pw=self.enc_user.text(), owner_pw=self.enc_owner.text())
        return {
            "steps": steps,
            "resume": self.resume.isChecked(),
            "files": self._file_list(),
            "operation": op,
            "options": options,
            "output_dir": self.out_dir.text().strip(),
        }
