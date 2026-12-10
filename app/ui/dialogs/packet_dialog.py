"""Choose packet sources, review individual pages, and save the finished PDF."""
import json
from functools import partial
from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFileDialog, QFormLayout,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QSplitter, QVBoxLayout)
from app.tools import merge_files, packet
from app.ui.dialogs.merge_files_dialog import _FileList
from app.ui.dialogs.responsive import fit_dialog
from app.ui.dialogs.workflow_common import button, finish_buttons, run_work, write_file
from app.ui.pdf_preview import PdfPagePreview
from app.utils.file_utils import human_size, unique_path
from app.ui import messages

ROLE = Qt.ItemDataRole.UserRole


def is_source_path(target, paths):
    for value in paths:
        source = Path(value)
        if target.resolve() == source.resolve() or (source.exists() and target.exists() and target.samefile(source)):
            return True
    return False


def move_selected(listing, delta):
    rows = sorted(listing.row(item) for item in listing.selectedItems())
    if not rows or rows[0] + delta < 0 or rows[-1] + delta >= listing.count():
        return
    for row in rows if delta < 0 else reversed(rows):
        item = listing.takeItem(row)
        listing.insertItem(row + delta, item)
        item.setSelected(True)
    listing.setCurrentItem(item, listing.selectionModel().SelectionFlag.NoUpdate)


class PacketSources(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Build a Packet")
        self.resize(710, 500)
        layout = QVBoxLayout(self)
        form = QFormLayout()
        self.title = QLineEdit("Document packet")
        form.addRow("Packet title", self.title)
        layout.addLayout(form)
        layout.addWidget(QLabel("Drop PDFs, Word documents and pictures in submission order."))
        self.files = _FileList()
        self.files.files_dropped.connect(self.add_paths)
        layout.addWidget(self.files, 1)
        row = QHBoxLayout()
        layout.addLayout(row)
        button(row, "Add files…", self.browse)
        button(row, "Remove", self.remove)
        button(row, "Move up", lambda: move_selected(self.files, -1))
        button(row, "Move down", lambda: move_selected(self.files, 1))
        self.recognize = QCheckBox("Make scanned pages searchable (English OCR)")
        layout.addWidget(self.recognize)
        row = QHBoxLayout()
        layout.addLayout(row)
        button(row, "Load template…", self.load_template)
        button(row, "Save template…", self.save_template)
        self.next = finish_buttons(self, layout, "Review pages")
        self.next.setEnabled(False)
        self.files.model().rowsInserted.connect(self.update_buttons)
        self.files.model().rowsRemoved.connect(self.update_buttons)
        self.files.model().modelReset.connect(self.update_buttons)
        fit_dialog(self)

    def update_buttons(self, *_):
        self.next.setEnabled(self.files.count() > 0)

    def paths(self):
        return [self.files.item(i).data(ROLE) for i in range(self.files.count())]

    def add_paths(self, paths):
        seen = {Path(p) for p in self.paths()}
        unsupported = []
        for value in paths:
            path = Path(value).absolute()
            if not merge_files.is_supported(path):
                unsupported.append(path.name)
            elif path not in seen:
                item = QListWidgetItem(path.name)
                item.setToolTip(str(path))
                item.setData(ROLE, str(path))
                self.files.addItem(item)
                seen.add(path)
        if unsupported:
            QMessageBox.information(self, "Unsupported files", "\n".join(unsupported))

    def browse(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Add packet files", "", merge_files.FILE_FILTER)
        self.add_paths(paths)

    def remove(self):
        for item in self.files.selectedItems():
            self.files.takeItem(self.files.row(item))

    def save_template(self):
        if not self.paths():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Save packet template", "Packet.json", "Packet templates (*.json)")
        if path:
            try:
                if is_source_path(Path(path), self.paths()):
                    raise ValueError("Choose a template filename separate from your source files.")
                data = {"format": "BMO packet 1", "title": self.title.text(), "files": self.paths(),
                        "ocr": self.recognize.isChecked()}
                write_file(path, json.dumps(data, indent=2, ensure_ascii=False).encode("utf-8"))
            except (OSError, ValueError) as exc:
                messages.report(self, "Save template", "", exc)

    def load_template(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load packet template", "", "Packet templates (*.json)")
        if not path:
            return
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
            if (not isinstance(data, dict) or data.get("format") != "BMO packet 1"
                    or not isinstance(data.get("files"), list) or not data["files"]
                    or not all(isinstance(p, str) and Path(p).is_absolute() and merge_files.is_supported(p)
                               for p in data["files"]) or not isinstance(data.get("title"), str)
                    or type(data.get("ocr")) is not bool):
                raise ValueError("Choose a BMO packet template.")
        except (OSError, ValueError) as exc:
            messages.report(self, "Load template", "", exc)
            return
        self.files.clear()
        self.title.setText(data["title"])
        self.recognize.setChecked(data["ocr"])
        self.add_paths(data["files"])


class PageReview(QDialog):
    def __init__(self, parent, prepared):
        super().__init__(parent)
        self.setWindowTitle("Review packet pages")
        self.resize(940, 620)
        layout = QVBoxLayout(self)
        note = QLabel("Drag pages into order and uncheck any pages to leave out. " + "\n".join(prepared.notes))
        note.setWordWrap(True)
        layout.addWidget(note)
        split = QSplitter()
        layout.addWidget(split)
        self.pages = QListWidget()
        self.pages.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.pages.setAccessibleName("Packet pages in output order")
        self.preview = PdfPagePreview()
        split.addWidget(self.pages)
        split.addWidget(self.preview)
        split.setStretchFactor(1, 1)
        for index, page in enumerate(prepared.pages):
            text = f"{prepared.names[page.source]} · p. {page.number + 1}"
            item = QListWidgetItem(text + (f"\n{page.warning}" if page.warning else ""))
            item.setData(ROLE, index)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked)
            self.pages.addItem(item)
        self.pages.currentItemChanged.connect(lambda item, _: self.preview.set_pdf(
            prepared.data, item.data(ROLE)) if item is not None else None)
        self.pages.setCurrentRow(0)
        row = QHBoxLayout()
        layout.addLayout(row)
        button(row, "Move up", lambda: move_selected(self.pages, -1))
        button(row, "Move down", lambda: move_selected(self.pages, 1))
        confirm = finish_buttons(self, layout, "Build PDF")
        self.pages.itemChanged.connect(lambda _: confirm.setEnabled(bool(self.order())))
        fit_dialog(self)

    def order(self):
        items = (self.pages.item(i) for i in range(self.pages.count()))
        return [item.data(ROLE) for item in items if item.checkState() == Qt.CheckState.Checked]


def build_packet(window):
    sources = PacketSources(window)
    try:
        while sources.exec():
            paths = sources.paths()
            prepared = run_work(window, "Prepare packet", partial(packet.prepare, paths=paths,
                                recognize=sources.recognize.isChecked()))
            if prepared is None:
                continue
            review = PageReview(window, prepared)
            try:
                if not review.exec():
                    continue
                order = review.order()
            finally:
                review.deleteLater()
            data = run_work(window, "Build packet", partial(packet.assemble,
                            pages=prepared.pages, names=prepared.names, order=order,
                            title=sources.title.text().strip()), source=prepared.data)
            if data is None:
                continue
            default = unique_path(Path(paths[0]).parent / "Packet.pdf")
            while True:
                target, _ = QFileDialog.getSaveFileName(window, f"Save packet ({human_size(len(data))})",
                                                        str(default), "PDF documents (*.pdf)")
                if not target:
                    break
                dest = Path(target)
                try:
                    if is_source_path(dest, paths):
                        raise ValueError("Choose a different name to keep the source files.")
                    write_file(dest, data)
                except (OSError, ValueError) as exc:
                    messages.report(window, "Save packet", "", exc)
                    continue
                window.open_path(dest)
                return
    finally:
        sources.deleteLater()
