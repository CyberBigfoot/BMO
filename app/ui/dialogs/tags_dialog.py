"""Human review and remediation of PDF tags, reading order and table semantics."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QFormLayout, QTreeWidget,
    QTreeWidgetItem, QComboBox, QLineEdit, QLabel, QPushButton, QDialogButtonBox,
    QInputDialog, QMessageBox, QAbstractItemView)
from app.tools import accessibility as engine
from app.ui import messages


class TagsDialog(QDialog):
    def __init__(self, data, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Tags and reading order")
        self.resize(930,620)
        self.data = data
        root = QVBoxLayout(self)
        note = QLabel("Review automatic tags for meaning and reading order. Add image descriptions and table headers, then run PDF/UA validation. Tags alone do not establish conformance.")
        note.setWordWrap(True)
        root.addWidget(note)
        row = QHBoxLayout()
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Structure", "Page"])
        self.tree.setAccessibleName("PDF structure and reading order")
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.currentItemChanged.connect(self._selected)
        row.addWidget(self.tree,2)
        form = QFormLayout()
        self.role = QComboBox()
        self.role.addItems(engine.ROLES)
        self.title, self.alt, self.actual = QLineEdit(),QLineEdit(),QLineEdit()
        self.scope = QComboBox()
        self.scope.addItems(["", "Row", "Column", "Both"])
        for label,control in (("Role",self.role),("Label",self.title),("Alternate text",self.alt),
                              ("Actual text",self.actual),("Table header scope",self.scope)):
            control.setAccessibleName(label)
            form.addRow(label,control)
        save = QPushButton("Save tag properties")
        save.clicked.connect(self._save_tag)
        form.addRow(save)
        row.addLayout(form,1)
        root.addLayout(row,1)
        actions = QHBoxLayout()
        for title,callback in (("Add basic tags",self._add), ("Move up",lambda:self._move(-1)),
                               ("Move down",lambda:self._move(1)), ("Group selected tags",self._group)):
            button = QPushButton(title)
            button.clicked.connect(callback)
            actions.addWidget(button)
        root.addLayout(actions)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Apply).clicked.connect(self._apply)
        buttons.rejected.connect(self.reject)
        root.addWidget(buttons)
        self._refresh()

        from app.ui.dialogs.responsive import fit_dialog
        fit_dialog(self)

    def _refresh(self):
        self.tree.clear()
        nodes = {}
        for record in engine.inspect(self.data):
            path = record["path"]
            item = QTreeWidgetItem([f"{record['role']}  {record['title']}",str(record["page"] or "")])
            item.setData(0,Qt.ItemDataRole.UserRole,record)
            parent = nodes.get(path[:-1])
            if parent:
                parent.addChild(item)
            else:
                self.tree.addTopLevelItem(item)
            nodes[path] = item
        self.tree.expandToDepth(2)
        self.tree.resizeColumnToContents(0)

    def _selected(self,item,previous=None):
        if item is None:
            return
        record = item.data(0,Qt.ItemDataRole.UserRole)
        if self.role.findText(record["role"]) < 0:
            self.role.addItem(record["role"])
        self.role.setCurrentText(record["role"])
        self.title.setText(record["title"])
        self.alt.setText(record["alt"])
        self.actual.setText(record["actual"])
        self.scope.setCurrentText(record["scope"])

    def _save_tag(self):
        item = self.tree.currentItem()
        if not item:
            return True
        record = item.data(0,Qt.ItemDataRole.UserRole)
        try:
            self.data = engine.update_tag(self.data,record["path"],role=self.role.currentText(),
                title=self.title.text(),alt=self.alt.text(),actual=self.actual.text(),scope=self.scope.currentText())
            self._refresh()
            return True
        except Exception as exc:
            messages.report(self, "Tag properties", "", exc)
            return False

    def _apply(self):
        if self._save_tag():
            self.accept()

    def _add(self):
        language,ok = QInputDialog.getText(
            self,"Document language",
            "Language of the text, as a code screen readers understand\n"
            "(for example en-US for American English, fr-FR for French):",text="en-US")
        if not ok or not language.strip():
            return
        try:
            self.data = engine.add_basic_tags(self.data,language=language.strip())
            self._refresh()
        except Exception as exc:
            messages.report(self, "Basic tagging", "", exc)

    def _move(self,delta):
        item = self.tree.currentItem()
        if item:
            try:
                self.data = engine.move_tag(self.data,item.data(0,Qt.ItemDataRole.UserRole)["path"],delta)
                self._refresh()
            except Exception as exc:
                messages.report(self, "Reading order", "", exc)

    def _group(self):
        paths = [item.data(0,Qt.ItemDataRole.UserRole)["path"] for item in self.tree.selectedItems()]
        if not paths:
            return
        roles = {"Section (Sect)": "Sect", "Table (Table)": "Table", "Table row (TR)": "TR",
                 "List (L)": "L", "List item (LI)": "LI"}
        role,ok = QInputDialog.getItem(self,"Group tags","What do the selected tags make up together?",
                                       list(roles),0,False)
        role = roles.get(role, role)
        if ok:
            try:
                self.data = engine.group_tags(self.data,paths,role)
                self._refresh()
            except Exception as exc:
                messages.report(self, "Group tags", "", exc)
