"""Fill/design workflows with validation, detection previews and tab ordering."""
import fitz
from PyQt6.QtCore import QObject, Qt
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QScrollArea,
    QWidget, QLineEdit, QComboBox, QCheckBox, QLabel, QPushButton, QDialogButtonBox,
    QTableWidget, QTableWidgetItem, QListWidget, QListWidgetItem, QMessageBox, QSplitter)
from app.editor import form_automation as engine
from app.ui import messages
from app.utils.plain_errors import plain


class FormsController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window

    def _commit(self, state, revision, data):
        if state.revision != revision:
            raise ValueError("The document changed while this dialog was open. Reopen the form tool.")
        state.begin_edit()
        state.swap_doc_bytes(data)
        state.mark_modified()

    def _dialog(self, title):
        state = self.window.current_state()
        if not state or not state.is_open:
            return None, None, None
        dialog = QDialog(self.window)
        dialog.setWindowTitle(title)
        dialog.resize(740, 560)
        return state, dialog, QVBoxLayout(dialog)

    def fill(self):
        state, dialog, layout = self._dialog("Fill form")
        if not state:
            return
        fillable = any(w.field_type not in (fitz.PDF_WIDGET_TYPE_SIGNATURE, fitz.PDF_WIDGET_TYPE_BUTTON)
                       for page in state.doc for w in page.widgets() or [])
        if not fillable:
            self._fill_flat_document(dialog, layout)
            return
        revision, data = state.revision, state.snapshot()
        config = engine.rules(state.doc)
        intro = QLabel("Complete the fields below, then choose Apply to update the PDF. Required fields are marked *.")
        intro.setWordWrap(True)
        layout.addWidget(intro)
        body = QWidget()
        form = QFormLayout(body)
        controls = {}
        for page in state.doc:
            for w in page.widgets() or []:
                if w.field_name in controls or w.field_type in (fitz.PDF_WIDGET_TYPE_SIGNATURE, fitz.PDF_WIDGET_TYPE_BUTTON):
                    continue
                name, value = w.field_name, w.field_value
                if w.field_type == fitz.PDF_WIDGET_TYPE_CHECKBOX:
                    control = QCheckBox()
                    control.setChecked(value not in (None, False, "", "Off"))
                elif w.field_type in (fitz.PDF_WIDGET_TYPE_RADIOBUTTON, fitz.PDF_WIDGET_TYPE_COMBOBOX, fitz.PDF_WIDGET_TYPE_LISTBOX):
                    control = QComboBox()
                    if w.field_type == fitz.PDF_WIDGET_TYPE_RADIOBUTTON:
                        opts = [s for p in state.doc for wid in p.widgets() or [] if wid.field_name == name
                                for s in engine.radio_options(wid) if s != "Off"]
                        control.addItem("Choose…", "Off")
                    else:
                        opts = list(w.choice_values or [])
                    for option in dict.fromkeys(opts):
                        control.addItem(str(option), str(option))
                    control.setCurrentIndex(max(0, control.findData(engine.values(state.doc).get(name))))
                else:
                    control = QLineEdit(str(value or ""))
                    control.setReadOnly(bool(w.field_flags & 1) or bool(config.get(name, {}).get("formula")))
                control.setAccessibleName(name)
                controls[name] = control
                rule = config.get(name, {})
                suffix = " *" if rule.get("required") or w.field_flags & fitz.PDF_FIELD_IS_REQUIRED else ""
                if rule.get("formula"):
                    suffix += " (calculated on apply)"
                form.addRow(f"{name}{suffix}", control)
        scroll = QScrollArea()
        scroll.setWidget(body)
        scroll.setWidgetResizable(True)
        layout.addWidget(scroll, 1)
        error = QLabel()
        error.setWordWrap(True)
        layout.addWidget(error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        def apply():
            vals = {name: c.isChecked() if isinstance(c, QCheckBox) else c.currentData()
                    if isinstance(c, QComboBox) else c.text() for name, c in controls.items()}
            try:
                self._commit(state, revision, engine.fill(data, vals))
                dialog.accept()
            except Exception as exc:
                error.setText(plain(exc, "Forms"))
        buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(apply)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        from app.ui.dialogs.responsive import fit_dialog
        fit_dialog(dialog)
        dialog.exec()

    def _fill_flat_document(self, dialog, layout):
        """Flat and scanned forms still have an actionable fill workflow."""
        title = QLabel("This PDF has no fillable fields")
        title.setStyleSheet("font-size:18px; font-weight:600;")
        title.setWordWrap(True)
        layout.addWidget(title)
        note = QLabel("You can type onto a flat or scanned form, or add interactive fields that other people can fill in.")
        note.setWordWrap(True)
        layout.addWidget(note)
        action = []
        for label, key, explanation in (
            ("Type on this form", "type", "Draw a text box over an answer area, then enter your text."),
            ("Detect existing boxes and lines", "detect", "Review suggested fields before adding them. Scanned forms need manually placed fields."),
            ("Add a fillable text field", "field", "Draw a field where an answer belongs. It will appear in Fill form."),
        ):
            button = QPushButton(label)
            button.setAccessibleName(label)
            def choose(_=False, key=key):
                action.append(key)
                dialog.accept()
            button.clicked.connect(choose)
            layout.addWidget(button)
            hint = QLabel(explanation)
            hint.setWordWrap(True)
            layout.addWidget(hint)
        layout.addStretch()
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        from app.ui.dialogs.responsive import fit_dialog
        fit_dialog(dialog)
        dialog.exec()
        if not action:
            return
        if action[0] == "type":
            from app.viewer.pdf_canvas import Tool
            self.window.set_tool(Tool.TEXTBOX)
            self.window.status.showMessage("Draw a box over an answer area, then type your text.", 10000)
        elif action[0] == "detect":
            self.detect()
        else:
            self.window.start_add_field("text")

    def configure(self):
        state, dialog, layout = self._dialog("Form rules and calculations")
        if not state:
            return
        revision, data = state.revision, state.snapshot()
        config = engine.rules(state.doc)
        names = list(engine.values(state.doc))
        table = QTableWidget(len(names), 4)
        table.setHorizontalHeaderLabels(["Field", "Value type", "Required", "Calculation"])
        for row, name in enumerate(names):
            item = QTableWidgetItem(name)
            item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            table.setItem(row, 0, item)
            kind = QComboBox()
            for label, key in (("Any text", "text"), ("Number", "number"), ("Date YYYY-MM-DD", "date")):
                kind.addItem(label, key)
            kind.setCurrentIndex(max(0, kind.findData(config.get(name, {}).get("kind", "text"))))
            table.setCellWidget(row, 1, kind)
            required = QCheckBox()
            required.setChecked(config.get(name, {}).get("required", False))
            table.setCellWidget(row, 2, required)
            table.setItem(row, 3, QTableWidgetItem(config.get(name, {}).get("formula", "")))
        table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(table, 1)
        note = QLabel('Example: round(field("Quantity") * field("Unit price"), 2). '
                      'Use +, −, *, /, min, max and round. BMO validates and recalculates when filling or importing form data.')
        note.setWordWrap(True)
        layout.addWidget(note)
        error = QLabel()
        layout.addWidget(error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        def save():
            result = {name: {"kind": table.cellWidget(row, 1).currentData(),
                             "required": table.cellWidget(row, 2).isChecked(),
                             "formula": table.item(row, 3).text().strip()} for row, name in enumerate(names)}
            try:
                self._commit(state, revision, engine.save_rules(data, result))
                dialog.accept()
            except Exception as exc:
                error.setText(plain(exc, "Forms"))
        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        from app.ui.dialogs.responsive import fit_dialog
        fit_dialog(dialog)
        dialog.exec()

    def detect(self):
        state, dialog, layout = self._dialog("Detect form fields — review candidates")
        if not state:
            return
        revision, data = state.revision, state.snapshot()
        candidates = engine.detect_fields(state.doc)
        dialog.resize(1100, 780)
        row = QSplitter(Qt.Orientation.Horizontal)
        row.setChildrenCollapsible(False)
        listing = QListWidget()
        listing.setAccessibleName("Detected field candidates")
        listing.setMinimumWidth(190)
        listing.setWordWrap(True)
        from app.ui.pdf_preview import PdfPagePreview
        preview = PdfPagePreview()
        preview.setAccessibleName("Detected field preview")
        row.addWidget(listing)
        row.addWidget(preview)
        row.setStretchFactor(1, 1)
        row.setSizes([280, 780])
        layout.addWidget(row, 1)
        for candidate in candidates:
            item = QListWidgetItem(f"Page {candidate['page']+1}: {candidate['name']} ({candidate['kind']})")
            item.setToolTip(item.text())
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            listing.addItem(item)
        def show(index):
            if not 0 <= index < len(candidates):
                return
            c = candidates[index]
            preview.set_pdf(data, c["page"], (c["rect"],))
            if preview.mode != "page":
                rect = fitz.Rect(c["rect"]) * state.doc[c["page"]].rotation_matrix
                preview.center_on_pdf_rect(rect)
        listing.currentRowChanged.connect(show)
        listing.setCurrentRow(0)
        if not candidates:
            preview.set_pdf(data, state.current_page)
        note = QLabel(f"{len(candidates)} candidate(s). Uncheck any boxes that are not form fields. Scans need manual field design.")
        note.setWordWrap(True)
        layout.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        def apply():
            selected = [c for i, c in enumerate(candidates) if listing.item(i).checkState() == Qt.CheckState.Checked]
            try:
                if selected:
                    self._commit(state, revision, engine.add_detected(data, selected))
                dialog.accept()
            except Exception as exc:
                messages.report(dialog, "Field detection", "", exc)
        buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(apply)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        from app.ui.dialogs.responsive import fit_dialog
        fit_dialog(dialog)
        dialog.exec()

    def tab_order(self):
        state, dialog, layout = self._dialog("Tab order — current page")
        if not state:
            return
        revision, data, page_index = state.revision, state.snapshot(), state.current_page
        listing = QListWidget()
        listing.setAccessibleName("Field tab order")
        for w in state.doc[page_index].widgets() or []:
            item = QListWidgetItem(w.field_name)
            item.setData(Qt.ItemDataRole.UserRole, w.xref)
            listing.addItem(item)
        layout.addWidget(listing)
        row = QHBoxLayout()
        for label, delta in (("Move up", -1), ("Move down", 1)):
            button = QPushButton(label)
            def move(_=False, delta=delta):
                index = listing.currentRow()
                if 0 <= index+delta < listing.count():
                    item = listing.takeItem(index)
                    listing.insertItem(index+delta, item)
                    listing.setCurrentRow(index+delta)
            button.clicked.connect(move)
            row.addWidget(button)
        layout.addLayout(row)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        def save():
            try:
                self._commit(state, revision, engine.reorder_fields(data, page_index,
                    [listing.item(i).data(Qt.ItemDataRole.UserRole) for i in range(listing.count())]))
                dialog.accept()
            except Exception as exc:
                messages.report(dialog, "Tab order", "", exc)
        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        from app.ui.dialogs.responsive import fit_dialog
        fit_dialog(dialog)
        dialog.exec()
