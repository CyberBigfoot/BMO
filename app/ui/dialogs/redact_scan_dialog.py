"""Find sensitive data by pattern, then review every hit before marking it.

Two steps on purpose. Redaction is irreversible once applied, and a scan that
went straight to marking would have the user approving a number rather than the
content — so the second dialog shows each hit with its page and surrounding
context, and nothing is marked until they say so.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from app.security import redaction_patterns as rp
from app.ui.dialogs.responsive import fit_dialog


def coverage_note(result: rp.ScanResult) -> str:
    pages = result.pages_without_text
    if not pages:
        return ""
    numbers = ", ".join(str(page + 1) for page in pages[:12])
    if len(pages) > 12:
        numbers += f" and {len(pages) - 12} more"
    subject = "Page" if len(pages) == 1 else "Pages"
    return (f"{subject} {numbers} had no searchable text. For scanned text, run "
            "Convert → Recognize text (OCR), then run Find sensitive again.")


class RedactPatternDialog(QDialog):
    """Step 1 — pick which patterns to look for."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Find sensitive data")
        self.setMinimumWidth(460)

        lay = QVBoxLayout(self)
        intro = QLabel("Scan the document for these patterns. You'll review "
                       "every match before anything is marked.")
        intro.setWordWrap(True)
        lay.addWidget(intro)

        self._boxes: dict[str, QCheckBox] = {}
        for key, preset in rp.PRESETS.items():
            box = QCheckBox(f"{preset.label}  —  {preset.description}")
            box.setChecked(preset.enabled_by_default)
            self._boxes[key] = box
            lay.addWidget(box)

        lay.addSpacing(8)
        lay.addWidget(QLabel("Custom pattern (regular expression, optional):"))
        self.custom = QLineEdit()
        self.custom.setPlaceholderText(r"e.g.  ACCT-\d{6}")
        lay.addWidget(self.custom)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Scan")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        fit_dialog(self)

    def values(self) -> dict:
        expression = self.custom.text().strip()
        return {
            "keys": [k for k, b in self._boxes.items() if b.isChecked()],
            "custom": [expression] if expression else [],
        }


class RedactFindingsDialog(QDialog):
    """Step 2 — approve or reject each hit before it is marked."""

    _COLUMNS = ("", "Page", "Pattern", "Match", "Context")

    def __init__(self, result: rp.ScanResult, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Review matches")
        self.resize(880, 520)
        self._findings = result.locatable

        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(
            f"Found {len(self._findings)} match(es). Untick anything that "
            "should be left alone — only ticked rows will be marked."))

        self.table = QTableWidget(len(self._findings), len(self._COLUMNS))
        self.table.setHorizontalHeaderLabels(self._COLUMNS)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)

        for row, finding in enumerate(self._findings):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            check.setCheckState(Qt.CheckState.Checked)
            self.table.setItem(row, 0, check)
            self.table.setItem(row, 1, QTableWidgetItem(str(finding.page + 1)))
            self.table.setItem(row, 2, QTableWidgetItem(finding.preset_label))
            self.table.setItem(row, 3, QTableWidgetItem(finding.text))
            self.table.setItem(row, 4, QTableWidgetItem(finding.match.snippet))
        self.table.resizeColumnsToContents()
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        lay.addWidget(self.table, 1)

        if result.pages_without_text:
            coverage = QLabel(coverage_note(result))
            coverage.setWordWrap(True)
            lay.addWidget(coverage)

        # Matches that exist in the text but have no rectangle to cover. These
        # would otherwise vanish, leaving the user certain they were redacted.
        if result.warnings:
            warning = QLabel(
                f"⚠ {len(result.warnings)} match(es) could not be located on the "
                "page — usually text split across lines. They cannot be marked "
                "automatically; review them by hand:\n"
                + "\n".join(f"    • page {f.page + 1}: {f.text}"
                            for f in result.warnings[:8]))
            warning.setWordWrap(True)
            warning.setObjectName("Muted")
            lay.addWidget(warning)

        row = QHBoxLayout()
        all_btn = QPushButton("Select all")
        all_btn.clicked.connect(lambda: self._set_all(Qt.CheckState.Checked))
        none_btn = QPushButton("Select none")
        none_btn.clicked.connect(lambda: self._set_all(Qt.CheckState.Unchecked))
        row.addWidget(all_btn)
        row.addWidget(none_btn)
        row.addStretch(1)
        lay.addLayout(row)

        self.also_sanitize = QCheckBox(
            "Also remove document metadata and attachments when applying")
        self.also_sanitize.setChecked(True)
        self.also_sanitize.setToolTip(
            "Redacted text often survives in metadata, embedded files or the "
            "document title — the most common way it leaks back out.")
        lay.addWidget(self.also_sanitize)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        ok.setText("Mark selected")
        ok.setEnabled(bool(self._findings))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)
        fit_dialog(self)

    def _set_all(self, state: Qt.CheckState) -> None:
        for row in range(self.table.rowCount()):
            self.table.item(row, 0).setCheckState(state)

    def approved(self) -> list:
        return [f for row, f in enumerate(self._findings)
                if self.table.item(row, 0).checkState() == Qt.CheckState.Checked]

    def sanitize_too(self) -> bool:
        return self.also_sanitize.isChecked()
