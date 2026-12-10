"""Edit local contact details and approve each proposed PDF field change."""
import json

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QComboBox, QDialog, QFormLayout, QHeaderView, QLabel, QLineEdit,
                             QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout)

from app.editor import fill_profile, form_automation
from app.security import local_vault, permissions
from app.state.document_job import apply_document_bytes
from app.ui.dialogs.responsive import fit_dialog
from app.ui.dialogs.workflow_common import finish_buttons, write_file
from app.ui import messages


class ProfileDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Fill from my profile")
        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)
        self.slot = QComboBox()
        self.slot.addItems(fill_profile.PROFILES)
        form.addRow("Profile", self.slot)
        self.inputs = {}
        self.drafts = {}
        for key in fill_profile.FIELDS:
            control = QLineEdit()
            form.addRow(key, control)
            self.inputs[key] = control
        self.active = None
        note = QLabel("Contact details are encrypted in your BMO profile on this computer.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.confirm = finish_buttons(self, layout, "Save profile and review fields")
        self.slot.currentTextChanged.connect(self.switch)
        self.switch(self.slot.currentText())
        fit_dialog(self)

    def values(self):
        return {k: edit.text().strip() for k, edit in self.inputs.items() if edit.text().strip()}

    def switch(self, name):
        if self.active and self.confirm.isEnabled():
            self.drafts[self.active] = self.values()
        if name not in self.drafts:
            try:
                self.drafts[name] = fill_profile.load(name)
            except Exception as exc:
                messages.report(self, "Read profile", "", exc)
        readable = name in self.drafts
        self.confirm.setEnabled(readable)
        self.active = name
        for key, control in self.inputs.items():
            control.setEnabled(readable)
            control.setText(self.drafts.get(name, {}).get(key, ""))

    def accept(self):
        profile = self.values()
        try:
            path = fill_profile.profile_path(self.active)
            if not profile:
                if path.exists() and QMessageBox.question(self, "Clear profile", "Remove all saved details for this profile?") == QMessageBox.StandardButton.Yes:
                    path.unlink()
                    self.reject()
                else:
                    QMessageBox.information(self, "Profile", "Enter at least one value to fill a form.")
                return
            write_file(path, local_vault.protect(json.dumps(profile, ensure_ascii=False).encode("utf-8")))
        except Exception as exc:
            messages.report(self, "Save profile", "", exc)
            return
        super().accept()


class FieldReview(QDialog):
    def __init__(self, parent, fields, profile):
        super().__init__(parent)
        self.setWindowTitle("Review profile matches")
        self.resize(780, 480)
        layout = QVBoxLayout(self)
        note = QLabel("Check the fields to fill. Existing values and uncertain matches need your approval.")
        note.setWordWrap(True)
        layout.addWidget(note)
        self.table = QTableWidget(len(fields), 3)
        self.table.setHorizontalHeaderLabels(["PDF field", "Current value", "Profile value"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.table)
        self.rows = []
        for row, (name, (page, label, value)) in enumerate(fields.items()):
            key, exact = fill_profile.suggest(name, label, profile)
            item = QTableWidgetItem(f"p. {page + 1} · {label}")
            item.setToolTip(name)
            item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if exact and not value else Qt.CheckState.Unchecked)
            self.table.setItem(row, 0, item)
            current = QTableWidgetItem(value)
            current.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(row, 1, current)
            choice = QComboBox()
            choice.setAccessibleName(f"Profile value for {label}")
            choice.addItem("Choose a value", None)
            for field, text in profile.items():
                choice.addItem(f"{field} · {text}", text)
                if key == field:
                    choice.setCurrentIndex(choice.count()-1)
            choice.activated.connect(lambda idx, cell=item: cell.setCheckState(
                Qt.CheckState.Checked if idx else Qt.CheckState.Unchecked))
            self.table.setCellWidget(row, 2, choice)
            self.rows.append((name, item, choice))
        finish_buttons(self, layout, "Apply selected fields")
        fit_dialog(self)

    def values(self):
        return {name: choice.currentData() for name, item, choice in self.rows
                if item.checkState() == Qt.CheckState.Checked and choice.currentData() is not None}


def fill_from_profile(window):
    state = window.current_state()
    if not window._require(state) or not window._permitted(state, permissions.FORM) or not window.editing.finish():
        return
    revision = state.revision
    try:
        fields = fill_profile.fields(state.doc)
        candidates = {}
        if not fields and not state.doc.is_form_pdf and state.allows(permissions.MODIFY):
            for c in form_automation.detect_fields(state.doc):
                if c["kind"] != "text":
                    continue
                base = name = c["name"]
                counter = 1
                while name in candidates:
                    counter += 1
                    name = f"{base}_{counter}"
                candidates[name] = dict(c, name=name)
                fields[name] = (c["page"], base, "")
        if not fields:
            QMessageBox.information(window, "Fill from my profile", "No editable text fields were found. Use Forms & Sign to add fields to this PDF.")
            return
        editor = ProfileDialog(window)
        try:
            if not editor.exec():
                return
            profile = editor.values()
        finally:
            editor.deleteLater()
        review = FieldReview(window, fields, profile)
        try:
            if not review.exec():
                return
            values = review.values()
        finally:
            review.deleteLater()
        if not values:
            return
        if not state.is_open or state.revision != revision:
            raise ValueError("The document changed. Reopen Fill from my profile.")
        data = state.snapshot()
        if candidates:
            data = form_automation.add_detected(data, [candidates[name] for name in values])
        result = form_automation.fill(data, values, partial=True)
        if not apply_document_bytes(state, revision, result):
            raise ValueError("The document changed. Review the fields again.")
        window.status.showMessage(f"Filled {len(values)} field(s) from your profile.", 6000)
    except Exception as exc:
        messages.report(window, "Fill from my profile", "", exc)
