"""Document Properties — view file facts and edit standard metadata.

Title / Author / Subject / Keywords / Creator are editable; size, page count,
SHA-256, dates and encryption status are reported read-only. Editing is applied
by the caller via :func:`app.tools.metadata.set_metadata` (undoable).
"""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QLineEdit,
    QVBoxLayout,
)

from app.security import encryption
from app.tools.metadata import EDITABLE_FIELDS
from app.utils.file_utils import human_size

_LABELS = {
    "title": "Title:",
    "author": "Author:",
    "subject": "Subject:",
    "keywords": "Keywords:",
    "creator": "Creator:",
}


class PropertiesDialog(QDialog):
    def __init__(self, state, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Document Properties")
        from app.ui.dialogs.responsive import enable_dialog_resize
        enable_dialog_resize(self)
        self.setMinimumWidth(540)
        lay = QVBoxLayout(self)
        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)

        meta = state.doc.metadata or {}

        # --- Editable authoring fields ---
        self._edits: dict[str, QLineEdit] = {}
        for key in EDITABLE_FIELDS:
            edit = QLineEdit(meta.get(key, "") or "")
            self._edits[key] = edit
            form.addRow(_LABELS[key], edit)

        form.addRow(self._divider())

        # --- Read-only document facts ---
        form.addRow("Producer:", self._ro(meta.get("producer", "")))
        form.addRow("Created:", self._ro(_fmt(meta.get("creationDate", ""))))
        form.addRow("Modified:", self._ro(_fmt(meta.get("modDate", ""))))
        form.addRow("Pages:", self._ro(str(state.page_count)))

        if state.path and state.path.exists():
            form.addRow("File:", self._ro(str(state.path)))
            form.addRow("Size:", self._ro(human_size(state.path.stat().st_size)))
        sha = state.opened_sha256 or state.current_file_hash()
        form.addRow("SHA-256:", self._ro(sha or "(unsaved)"))

        form.addRow("Encrypted:", self._ro("Yes" if state.is_encrypted else "No"))
        if state.is_encrypted or state.was_encrypted:
            perms = encryption.permissions_summary(state.doc)
            allowed = ", ".join(k for k, v in perms.items() if v) or "none"
            form.addRow("Permissions:", self._ro(allowed))

        lay.addLayout(form)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Save")
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        lay.addWidget(buttons)

    def values(self) -> dict[str, str]:
        """The edited metadata fields."""
        return {key: edit.text() for key, edit in self._edits.items()}

    def _ro(self, text: str) -> QLineEdit:
        # A read-only QLineEdit is already selectable by mouse. (Note: QLineEdit
        # has no setTextInteractionFlags — calling it here used to crash the app.)
        edit = QLineEdit(text)
        edit.setReadOnly(True)
        edit.setCursorPosition(0)
        return edit

    def _divider(self) -> QFrame:
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        return line


def _fmt(raw: str) -> str:
    if not raw:
        return ""
    try:
        import datetime
        s = raw[2:16] if raw.startswith("D:") else raw[:14]
        return datetime.datetime.strptime(s, "%Y%m%d%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return raw
