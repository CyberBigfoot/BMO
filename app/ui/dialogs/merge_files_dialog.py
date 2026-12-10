"""Merge Files — arrange a pile of PDFs, Word files and photos into one PDF.

Reached two ways, and it has to work identically from both:

* Explorer's "Merge into PDF with BMO" right-click verb, which starts BMO with
  nothing open — here the dialog *is* the app (``standalone=True``).
* File ▸ Create PDF ▸ Combine files…, with the main window behind it.

Order is the whole point of the dialog, so the list is drag-reorderable (and
accepts files dropped in from Explorer), and the merge itself runs on a worker
thread so a slow Word conversion can still be cancelled.
"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from app.tools import merge_files
from app.ui import icons
from app.utils.file_utils import human_size, unique_path
from app.ui import messages

_KIND_ICONS = {"pdf": "extract", "word": "convert", "image": "image"}


class _FileList(QListWidget):
    """Reorderable list that also accepts files dropped from Explorer."""

    files_dropped = pyqtSignal(list)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setAlternatingRowColors(True)

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasUrls() and event.source() is not self:
            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dropEvent(self, event) -> None:
        # An internal drag is a reorder; anything else is new files.
        if event.source() is self:
            super().dropEvent(event)
            return
        if event.mimeData().hasUrls():
            paths = [url.toLocalFile() for url in event.mimeData().urls()
                     if url.isLocalFile()]
            if paths:
                self.files_dropped.emit(paths)
            event.acceptProposedAction()
            return
        super().dropEvent(event)


class _MergeWorker(QThread):
    """Runs the merge off the GUI thread; owns every document it opens."""

    progressed = pyqtSignal(int, int, str)
    succeeded = pyqtSignal(object)      # merge_files.MergeResult
    failed = pyqtSignal(str)
    stopped = pyqtSignal()

    def __init__(self, paths, out_path, page_size, bookmarks, parent=None) -> None:
        super().__init__(parent)
        self._paths = list(paths)
        self._out = out_path
        self._page_size = page_size
        self._bookmarks = bookmarks

    def cancel(self) -> None:
        self.requestInterruption()

    def run(self) -> None:   # noqa: D401 - QThread entry point
        def report(done: int, total: int, label: str) -> bool:
            self.progressed.emit(int(done), int(total), label)
            return self.isInterruptionRequested()

        try:
            result = merge_files.merge_to_pdf(
                self._paths, self._out, image_page_size=self._page_size,
                bookmarks=self._bookmarks, progress=report)
        except merge_files.MergeCancelled:
            self.stopped.emit()
        except Exception as exc:    # a worker failure must never kill the app
            self.failed.emit(str(exc) or exc.__class__.__name__)
        else:
            self.succeeded.emit(result)


class MergeFilesDialog(QDialog):
    """Pick the order, pick a destination, merge.

    On success :attr:`result_path` holds the new PDF and :attr:`open_when_done`
    says whether the caller should open it.
    """

    def __init__(self, paths=None, parent=None, *, standalone: bool = False) -> None:
        super().__init__(parent)
        self.setWindowTitle("Combine files")
        from app.ui.dialogs.responsive import enable_dialog_resize
        enable_dialog_resize(self)
        self._worker: _MergeWorker | None = None
        self.result_path: Path | None = None

        lay = QVBoxLayout(self)
        lay.setSpacing(12)

        header = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(icons.pixmap("merge", 32, "accent"))
        header.addWidget(logo)
        title = QLabel("Combine files into one PDF")
        title.setObjectName("TitleText")
        header.addWidget(title)
        header.addStretch(1)
        lay.addLayout(header)

        hint = QLabel(
            "PDFs, Word documents and pictures are combined top to bottom. "
            "Drag to reorder, or drop more files in.")
        hint.setWordWrap(True)
        lay.addWidget(hint)

        # Reorder buttons sit beside the list they act on; the rest of the
        # file commands go underneath. Five buttons in one row overflowed the
        # dialog and clipped the last one.
        files_row = QHBoxLayout()
        self.files = _FileList()
        self.files.files_dropped.connect(self._add_paths)
        files_row.addWidget(self.files, 1)
        reorder = QVBoxLayout()
        self._add_button(reorder, "Move up", lambda: self._move(-1))
        self._add_button(reorder, "Move down", lambda: self._move(1))
        reorder.addStretch(1)
        files_row.addLayout(reorder)
        lay.addLayout(files_row, 1)

        row = QHBoxLayout()
        self._add_button(row, "Add files…", self._browse_files)
        self._add_button(row, "Remove", self._remove_selected)
        self._add_button(row, "Sort by name", self._sort_by_name)
        row.addStretch(1)
        lay.addLayout(row)

        self.summary = QLabel()
        self.summary.setWordWrap(True)
        lay.addWidget(self.summary)

        out_row = QHBoxLayout()
        out_row.addWidget(QLabel("Save as:"))
        self.out_path = QLineEdit()
        self.out_path.setPlaceholderText("Where the combined PDF goes…")
        out_row.addWidget(self.out_path, 1)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse_output)
        out_row.addWidget(browse)
        lay.addLayout(out_row)

        # Two rows, not one: the themed controls are wide enough that a single
        # options row set a ~1000px minimum width on the whole dialog.
        options = QHBoxLayout()
        options.addWidget(QLabel("Picture pages:"))
        self.page_size = QComboBox()
        for label, value in (("Fit each picture", "auto"), ("Letter", "letter"),
                             ("A4", "a4")):
            self.page_size.addItem(label, value)
        options.addWidget(self.page_size)
        options.addStretch(1)
        lay.addLayout(options)

        toggles = QHBoxLayout()
        self.bookmarks = QCheckBox("Bookmark each file")
        self.bookmarks.setChecked(True)
        self.bookmarks.setToolTip(
            "Adds a bookmark per source file so the combined PDF stays "
            "navigable.")
        toggles.addWidget(self.bookmarks)
        # Launched from Explorer there is no window yet, so ticking this starts
        # BMO proper — worth saying, since it's a bigger step than a new tab.
        self.open_after = QCheckBox(
            "Open in BMO when finished" if standalone else "Open when finished")
        self.open_after.setChecked(True)
        toggles.addWidget(self.open_after)
        toggles.addStretch(1)
        lay.addLayout(toggles)

        self.progress = QProgressBar()
        self.progress.setVisible(False)
        lay.addWidget(self.progress)
        self.status = QLabel()
        self.status.setVisible(False)
        lay.addWidget(self.status)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self._on_cancel)
        self.merge_button = QPushButton("Combine")
        self.merge_button.setObjectName("Primary")
        self.merge_button.setDefault(True)
        self.merge_button.clicked.connect(self._on_merge)
        buttons.addWidget(self.cancel_button)
        buttons.addWidget(self.merge_button)
        lay.addLayout(buttons)

        if paths:
            self._add_paths(paths, announce=False)
        self._refresh_summary()
        # Sized from the laid-out contents rather than a fixed minimum: at
        # 150% interface scale a hard-coded width clipped the button row, and
        # an explicit setMinimumSize would override the layout's own minimum.
        floor = self.minimumSizeHint()
        self.resize(max(640, floor.width()), max(580, floor.height()))

    # ------------------------------------------------------------------ state
    @property
    def open_when_done(self) -> bool:
        return self.open_after.isChecked()

    def file_paths(self) -> list[Path]:
        return [Path(self.files.item(i).data(Qt.ItemDataRole.UserRole))
                for i in range(self.files.count())]

    # ------------------------------------------------------------------ files
    def _add_button(self, row, text: str, slot) -> QPushButton:
        button = QPushButton(text)
        button.clicked.connect(slot)
        # A styled QPushButton's minimumSizeHint ignores its own label, so a
        # crowded row happily shrinks it until the text elides ("Sort by n…").
        # Reserving the measured width keeps that from happening at any
        # interface scale, and pushes the dialog wider instead.
        button.setMinimumWidth(
            button.fontMetrics().horizontalAdvance(text) + 34)
        row.addWidget(button)
        return button

    def _browse_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Add files to merge", "", merge_files.FILE_FILTER)
        if paths:
            self._add_paths(paths)

    def _add_paths(self, paths, announce: bool = True) -> None:
        """Append supported files, reporting anything BMO can't merge."""
        existing = {str(p).casefold() for p in self.file_paths()}
        rejected: list[str] = []
        added = 0
        for value in paths:
            path = Path(value)
            if not merge_files.is_supported(path):
                rejected.append(path.name)
                continue
            if str(path).casefold() in existing:
                continue
            existing.add(str(path).casefold())
            self.files.addItem(self._make_item(path))
            added += 1
        if added and not self.out_path.text().strip():
            self.out_path.setText(str(merge_files.suggest_output(self.file_paths())))
        self._refresh_summary()
        if rejected and announce:
            QMessageBox.information(
                self, "Combine files",
                "BMO can combine PDFs, Word documents and pictures. These were "
                "left out:\n\n" + "\n".join(f"• {name}" for name in rejected[:12]))

    def _make_item(self, path: Path) -> QListWidgetItem:
        kind = merge_files.kind_of(path) or "pdf"
        try:
            size = human_size(path.stat().st_size)
        except OSError:
            size = "missing"
        item = QListWidgetItem(f"{path.name}    ·  {merge_files.describe(path)}, {size}")
        item.setIcon(icons.icon(_KIND_ICONS.get(kind, "extract"), 18))
        item.setData(Qt.ItemDataRole.UserRole, str(path))
        item.setToolTip(str(path))
        return item

    def _remove_selected(self) -> None:
        for item in self.files.selectedItems():
            self.files.takeItem(self.files.row(item))
        self._refresh_summary()

    def _move(self, delta: int) -> None:
        rows = sorted(self.files.row(i) for i in self.files.selectedItems())
        if not rows:
            return
        # Walk from the edge the block is moving toward, so a multi-row
        # selection slides as one and never leapfrogs itself.
        for row in (rows if delta < 0 else reversed(rows)):
            target = row + delta
            if target < 0 or target >= self.files.count():
                return
            item = self.files.takeItem(row)
            self.files.insertItem(target, item)
            item.setSelected(True)
        self._refresh_summary()

    def _sort_by_name(self) -> None:
        paths = sorted(self.file_paths(), key=lambda p: p.name.casefold())
        self.files.clear()
        for path in paths:
            self.files.addItem(self._make_item(path))
        self._refresh_summary()

    def _browse_output(self) -> None:
        current = self.out_path.text().strip()
        if not current:
            current = str(merge_files.suggest_output(self.file_paths()))
        path, _ = QFileDialog.getSaveFileName(
            self, "Save combined PDF as", current, "PDF documents (*.pdf)")
        if path:
            self.out_path.setText(path)

    def _refresh_summary(self) -> None:
        count = self.files.count()
        self.summary.setText(
            "No files yet — add some, or drop them in." if not count else
            f"{count} file{'s' if count != 1 else ''} will be combined in this order, top to bottom.")
        self.merge_button.setEnabled(count > 0)

    # ------------------------------------------------------------------ merge
    def _on_merge(self) -> None:
        paths = self.file_paths()
        if not paths:
            return
        target = self.out_path.text().strip()
        if not target:
            QMessageBox.information(self, "Combine files",
                                    "Choose where to save the combined PDF.")
            return
        out = Path(target)
        if out.suffix.lower() != ".pdf":
            out = out.with_suffix(".pdf")
        if any(str(p.resolve()) == str(out.resolve()) for p in paths
               if p.exists()):
            QMessageBox.warning(
                self, "Combine files",
                "That name belongs to one of the files being combined. Pick "
                "another so the original isn't overwritten.")
            return
        if out.exists():
            keep = QMessageBox.question(
                self, "Combine files",
                f"{out.name} already exists. Replace it?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            if keep != QMessageBox.StandardButton.Yes:
                return

        self._set_running(True)
        self._worker = _MergeWorker(paths, out, self.page_size.currentData(),
                                    self.bookmarks.isChecked(), self)
        self._worker.progressed.connect(self._on_progress)
        self._worker.succeeded.connect(self._on_succeeded)
        self._worker.failed.connect(self._on_failed)
        self._worker.stopped.connect(self._on_stopped)
        self._worker.start()

    def _set_running(self, running: bool) -> None:
        self.progress.setVisible(running)
        self.status.setVisible(running)
        self.merge_button.setEnabled(not running)
        self.cancel_button.setText("Stop" if running else "Cancel")
        for widget in (self.files, self.out_path, self.page_size,
                       self.bookmarks, self.open_after):
            widget.setEnabled(not running)

    def _on_progress(self, done: int, total: int, label: str) -> None:
        self.progress.setMaximum(max(total, 1))
        self.progress.setValue(done)
        self.status.setText(label)

    def _on_succeeded(self, result) -> None:
        self._worker = None
        self._set_running(False)
        self.result_path = result.output
        notes: list[str] = []
        if result.skipped:
            notes.append("These files were left out:\n" + "\n".join(
                f"• {s.path.name} — {s.reason}" for s in result.skipped))
        if result.used_builtin_word:
            notes.append(
                "A Word document was converted with BMO's built-in renderer, "
                "so its layout is approximate. Installing Microsoft Word or "
                "LibreOffice gives an exact conversion.")
        if notes:
            QMessageBox.warning(
                self, "Combined, with notes",
                f"Combined {len(result.merged)} file(s) into {result.page_count} "
                f"page(s).\n\n" + "\n\n".join(notes))
        self.accept()

    def _on_failed(self, message: str) -> None:
        self._worker = None
        self._set_running(False)
        messages.report(self, "Combine files", "The files could not be combined.", message, "critical")

    def _on_stopped(self) -> None:
        self._worker = None
        self._set_running(False)
        self.status.setVisible(True)
        self.status.setText("Stopped — nothing was saved.")

    def _on_cancel(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self.status.setText("Stopping…")
            return
        self.reject()

    def reject(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._worker.cancel()
            self._worker.wait(5000)
        super().reject()
