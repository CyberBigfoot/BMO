"""Manage embedded file attachments — list, add, extract, delete."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
)

_NAME_ROLE = Qt.ItemDataRole.UserRole

from app.tools import attachments as att_tool
from app.utils.file_utils import human_size
from app.ui import messages


class AttachmentsDialog(QDialog):
    def __init__(self, state, parent=None) -> None:
        super().__init__(parent)
        self.state = state
        self.setWindowTitle("Attachments")
        from app.ui.dialogs.responsive import enable_dialog_resize
        enable_dialog_resize(self)
        self.setMinimumSize(460, 320)
        lay = QVBoxLayout(self)

        self.list = QListWidget()
        self.list.itemSelectionChanged.connect(self._sync_buttons)
        lay.addWidget(self.list)

        row = QHBoxLayout()
        self.add_btn = QPushButton("Add…")
        self.extract_btn = QPushButton("Extract…")
        self.delete_btn = QPushButton("Delete")
        close_btn = QPushButton("Close")
        self.add_btn.clicked.connect(self._add)
        self.extract_btn.clicked.connect(self._extract)
        self.delete_btn.clicked.connect(self._delete)
        close_btn.clicked.connect(self.accept)
        row.addWidget(self.add_btn)
        row.addWidget(self.extract_btn)
        row.addWidget(self.delete_btn)
        row.addStretch(1)
        row.addWidget(close_btn)
        lay.addLayout(row)

        self._reload()

    # ------------------------------------------------------------------ helpers
    def _reload(self) -> None:
        self.list.clear()
        for entry in att_tool.list_attachments(self.state):
            label = f"{entry['filename']}  ·  {human_size(entry['size'])}"
            if entry["desc"]:
                label += f"  —  {entry['desc']}"
            item = QListWidgetItem(label)
            item.setData(_NAME_ROLE, entry["name"])
            self.list.addItem(item)
        if self.list.count() == 0:
            placeholder = QListWidgetItem("(no attachments)")
            placeholder.setFlags(placeholder.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.list.addItem(placeholder)
        self._sync_buttons()

    def _selected_name(self) -> str | None:
        item = self.list.currentItem()
        if item is None:
            return None
        return item.data(_NAME_ROLE)

    def _sync_buttons(self) -> None:
        has = self._selected_name() is not None
        self.extract_btn.setEnabled(has)
        self.delete_btn.setEnabled(has)

    # ------------------------------------------------------------------ actions
    def _add(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Attach file")
        if not path:
            return
        try:
            att_tool.add_attachment(self.state, path)
        except Exception as exc:
            messages.report(self, "Attachments", "Couldn't attach the file.", exc, "critical")
            return
        self._reload()

    def _extract(self) -> None:
        name = self._selected_name()
        if not name:
            return
        target, _ = QFileDialog.getSaveFileName(self, "Save attachment as", name)
        if not target:
            return
        try:
            att_tool.extract_attachment(self.state, name, target)
        except Exception as exc:
            messages.report(self, "Attachments", "Couldn't save the attached file.", exc, "critical")

    def _delete(self) -> None:
        name = self._selected_name()
        if not name:
            return
        if QMessageBox.question(
                self, "BMO", f"Remove attachment “{name}” from the document?"
        ) != QMessageBox.StandardButton.Yes:
            return
        try:
            att_tool.delete_attachment(self.state, name)
        except Exception as exc:
            messages.report(self, "Attachments", "Couldn't delete the attachment.", exc, "critical")
            return
        self._reload()
