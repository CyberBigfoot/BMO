"""Replace pages: which pages of this PDF, and where they come from in the other."""
from __future__ import annotations

from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QLabel, QLineEdit,
                             QSpinBox, QVBoxLayout)

from app.tools.page_manager import format_page_range


def parse_range(text: str, total: int) -> list[int]:
    """"1-3, 5" -> [0, 1, 2, 4]; raises ValueError outside 1..*total*."""
    out: list[int] = []
    for part in text.split(","):
        first, dash, last = part.partition("-")
        start = int(first)
        end = int(last) if dash else start
        if not 1 <= start <= end <= total:
            raise ValueError
        out.extend(range(start - 1, end))
    return sorted(set(out))


class ReplacePagesDialog(QDialog):
    def __init__(self, page_count: int, source_count: int, selected: list[int],
                 source_name: str, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Replace pages")
        self.page_count, self.source_count = page_count, source_count
        lay = QVBoxLayout(self)
        intro = QLabel(f"Pages from {source_name} ({source_count} page"
                       f"{'s' if source_count != 1 else ''}) take the place of pages in this PDF. "
                       "Each keeps its position.")
        intro.setWordWrap(True)
        lay.addWidget(intro)
        form = QFormLayout()
        self.targets = QLineEdit(format_page_range(selected))
        self.targets.setPlaceholderText("e.g. 2-4, 7")
        self.targets.setToolTip(f"Pages of this PDF to replace, from 1 to {page_count}.")
        form.addRow("Replace pages:", self.targets)
        self.start = QSpinBox()
        self.start.setRange(1, max(1, source_count))
        self.start.setToolTip("The first page of the other PDF to use; the next pages follow in order.")
        form.addRow(f"With pages of {source_name} starting at:", self.start)
        lay.addLayout(form)
        self.error = QLabel()
        self.error.setObjectName("Muted")
        self.error.setWordWrap(True)
        lay.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Replace")
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def values(self) -> tuple[list[int], int]:
        """(0-based pages of this PDF, 0-based first page of the other PDF)."""
        try:
            targets = parse_range(self.targets.text(), self.page_count)
        except ValueError:
            raise ValueError(f"Enter pages from 1 to {self.page_count}, using commas or "
                             "ascending ranges.") from None
        start = self.start.value() - 1
        if start + len(targets) > self.source_count:
            raise ValueError(f"The other PDF has only {self.source_count - start} page(s) from "
                             f"page {start + 1}; {len(targets)} are needed.")
        return targets, start

    def _accept(self) -> None:
        try:
            self.values()
        except ValueError as exc:
            self.error.setText(str(exc))
            return
        self.accept()
