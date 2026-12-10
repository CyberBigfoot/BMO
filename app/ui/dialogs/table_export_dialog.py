"""Extract Tables dialog — detect tables, preview them, pick export format."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QComboBox,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QProgressDialog,
    QPushButton,
    QRadioButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
)

from app.state.document_state import DocumentState
from app.tools import tables as tables_tool
from app.utils.plain_errors import plain

_PREVIEW_ROWS = 8


class TableExportDialog(QDialog):
    def __init__(self, state: DocumentState, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Extract Tables")
        self.setMinimumSize(560, 420)
        self.state = state
        self._tables: list[tables_tool.TableInfo] = []
        self._job = None
        lay = QVBoxLayout(self)

        scope_row = QHBoxLayout()
        self.current_radio = QRadioButton(f"Current page ({state.current_page + 1})")
        self.all_radio = QRadioButton("All pages")
        self.all_radio.setChecked(True)
        detect_btn = QPushButton("Detect tables")
        detect_btn.clicked.connect(self._detect)
        scope_row.addWidget(self.current_radio)
        scope_row.addWidget(self.all_radio)
        scope_row.addStretch(1)
        scope_row.addWidget(detect_btn)
        lay.addLayout(scope_row)
        self.ocr_scans = QCheckBox("Recover tables from scanned pages with OCR")
        lay.addWidget(self.ocr_scans)

        split = QSplitter(Qt.Orientation.Vertical)
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.itemChanged.connect(self._update_ok)
        self.tree.currentItemChanged.connect(self._show_preview)
        split.addWidget(self.tree)

        self.preview = QTableWidget()
        self.preview.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.preview.horizontalHeader().setVisible(False)
        self.preview.verticalHeader().setVisible(False)
        split.addWidget(self.preview)
        split.setSizes([180, 180])
        lay.addWidget(split, 1)

        fmt_row = QHBoxLayout()
        fmt_row.addWidget(QLabel("Export as:"))
        self.format = QComboBox()
        self.format.addItem("Excel workbook (.xlsx)", "xlsx")
        self.format.addItem("CSV files (one per table)", "csv")
        if not tables_tool.xlsx_available():
            model = self.format.model()
            model.item(0).setEnabled(False)
            self.format.setCurrentIndex(1)
            self.format.setToolTip("Excel export needs the 'openpyxl' package "
                                   "(pip install openpyxl).")
        fmt_row.addWidget(self.format, 1)
        lay.addLayout(fmt_row)

        self._hint = QLabel("Click “Detect tables” to scan the document.")
        self._hint.setObjectName("Muted")
        self._hint.setWordWrap(True)
        lay.addWidget(self._hint)

        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Export")
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(False)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)
        lay.addWidget(self.buttons)
        from app.ui.dialogs.responsive import fit_dialog
        fit_dialog(self)

    # ------------------------------------------------------------ detection
    def _detect(self) -> None:
        if self.current_radio.isChecked():
            indices = [self.state.current_page]
        else:
            indices = list(range(self.state.page_count))
        if self._job and self._job.isRunning():
            return
        from app.state.document_job import DocumentJob
        from app.ui.job_progress import JobProgressDialog
        from functools import partial
        self._job = DocumentJob(self.state.revision, self.state.snapshot(), None,
            partial(tables_tool.detect_work, indices=indices, ocr_scans=self.ocr_scans.isChecked()), parent=self)
        def done(revision, result):
            if result.ok:
                self._tables = result.payload
                self._populate()
            else:
                self._hint.setText("Detection cancelled." if result.cancelled
                                   else plain(result.message, "Export tables"))
        self._job.completed.connect(done)
        JobProgressDialog("Detect tables", self._job, self)
        self._job.start()

    def done(self, result):
        if self._job and self._job.isRunning():
            self._job.cancel()
            if not self._job.wait(5000):
                return
        super().done(result)

    def _populate(self) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        for n, t in enumerate(self._tables):
            item = QTreeWidgetItem(
                [f"Page {t.page_index + 1}  ·  {t.row_count} rows × {t.col_count} cols"])
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(0, Qt.CheckState.Checked)
            item.setData(0, Qt.ItemDataRole.UserRole, n)
            self.tree.addTopLevelItem(item)
        self.tree.blockSignals(False)
        if self._tables:
            self._hint.setText(f"Found {len(self._tables)} table(s). "
                               "Untick any you don't want exported.")
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        else:
            self._hint.setText("No tables found. If the document is scanned, run "
                               "Convert ▸ Recognize text first so there is text to detect.")
            self.preview.clear()
            self.preview.setRowCount(0)
            self.preview.setColumnCount(0)
        self._update_ok()

    # -------------------------------------------------------------- preview
    def _show_preview(self, item: QTreeWidgetItem | None, _prev=None) -> None:
        if item is None:
            return
        t = self._tables[item.data(0, Qt.ItemDataRole.UserRole)]
        rows = t.rows[:_PREVIEW_ROWS]
        self.preview.setRowCount(len(rows))
        self.preview.setColumnCount(t.col_count)
        for r, row in enumerate(rows):
            for c, cell in enumerate(row[:t.col_count]):
                self.preview.setItem(r, c, QTableWidgetItem(cell))
        self.preview.resizeColumnsToContents()

    def _update_ok(self, *_args) -> None:
        self.buttons.button(QDialogButtonBox.StandardButton.Ok).setEnabled(
            bool(self._checked_tables()))

    def _checked_tables(self) -> list[tables_tool.TableInfo]:
        out = []
        for i in range(self.tree.topLevelItemCount()):
            item = self.tree.topLevelItem(i)
            if item.checkState(0) == Qt.CheckState.Checked:
                out.append(self._tables[item.data(0, Qt.ItemDataRole.UserRole)])
        return out

    def values(self) -> dict:
        return {
            "tables": self._checked_tables(),
            "format": self.format.currentData(),
        }
