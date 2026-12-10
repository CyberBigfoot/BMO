"""Collapsible left sidebar with tabbed navigation panels.

Tabs: Pages · Bookmarks (the PDF outline) · Comments · Page marks (private
sidecar) · Layers · Attachments.
The thumbnails and outline panels live in :mod:`app.viewer`; the lighter panels
are defined here. All panels are re-pointed at the active document when the user
switches tabs.
"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from app.editor import annotation_tools as annot
from app.ui import icons
from app.ui.review_panel import ReviewPanel
from app.utils import sidecar
from app.viewer.outline_panel import OutlinePanel
from app.viewer.thumbnail_panel import ThumbnailPanel
from app.ui import messages


class AnnotationsPanel(QListWidget):
    annot_activated = pyqtSignal(int, object)   # page, fitz.Rect

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None
        self.itemClicked.connect(self._on_click)

    def set_document(self, state) -> None:
        if self.state is not None:
            try:
                self.state.changed.disconnect(self.rebuild)
            except Exception:
                pass
        self.state = state
        if state is not None:
            state.changed.connect(self.rebuild)
        self.rebuild()

    def rebuild(self) -> None:
        self.clear()
        if not self.state or not self.state.is_open:
            return
        for a in annot.list_annotations(self.state.doc):
            text = f"p{a['page'] + 1}  ·  {a['type']}"
            if a["content"]:
                text += f"  ·  {a['content'][:40]}"
            item = QListWidgetItem(icons.icon("comment", 16, "muted"), text)
            item.setData(Qt.ItemDataRole.UserRole, (a["page"], a["rect"]))
            self.addItem(item)
        if self.count() == 0:
            self.addItem(QListWidgetItem("No annotations yet"))

    def _on_click(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if data:
            self.annot_activated.emit(data[0], data[1])


class BookmarksPanel(QWidget):
    """Private page marks kept in BMO's sidecar file, not in the PDF.

    Shown as **Page marks** so they are never mistaken for the PDF's own
    bookmarks (the outline), which other PDF apps and recipients see.
    """
    navigate = pyqtSignal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None
        self._current_page = lambda: 0
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        note = QLabel("Saved on this computer only, not in the PDF. "
                      "For bookmarks others will see, use Bookmarks.")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        self.list = QListWidget()
        self.list.itemClicked.connect(self._on_click)
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        add = QPushButton(" Mark this page")
        icons.themed(add.setIcon, "note", 16)
        add.setToolTip("Add a private page mark. It is not saved in the PDF.")
        add.clicked.connect(self.add_current)
        rm = QPushButton("")
        icons.themed(rm.setIcon, "delete", 16, "danger")
        rm.setToolTip("Remove the selected page mark")
        rm.clicked.connect(self.remove_selected)
        row.addWidget(add, 1)
        row.addWidget(rm)
        lay.addLayout(row)

    def set_context(self, state, current_page_getter) -> None:
        self.state = state
        self._current_page = current_page_getter
        self.rebuild()

    def rebuild(self) -> None:
        self.list.clear()
        if not self.state or not self.state.path:
            return
        for bm in sidecar.get_bookmarks(self.state.path):
            item = QListWidgetItem(icons.icon("note", 14, "accent"),
                                   f"p{bm['page'] + 1}  ·  {bm.get('label', '')}")
            item.setData(Qt.ItemDataRole.UserRole, bm["page"])
            self.list.addItem(item)

    def add_current(self) -> None:
        if not self.state or not self.state.path:
            QMessageBox.information(self, "Page marks", "Save the document first to keep page marks.")
            return
        page = self._current_page()
        label, ok = QInputDialog.getText(self, "Mark this page",
                                         "Name this mark so you can find the page again:",
                                         text=f"Page {page + 1}")
        if not ok:
            return
        bookmarks = sidecar.get_bookmarks(self.state.path)
        bookmarks.append({"page": page, "label": label})
        sidecar.set_bookmarks(self.state.path, bookmarks)
        self.rebuild()

    def remove_selected(self) -> None:
        item = self.list.currentItem()
        if not item or not self.state or not self.state.path:
            return
        page = item.data(Qt.ItemDataRole.UserRole)
        bookmarks = [b for b in sidecar.get_bookmarks(self.state.path) if b["page"] != page]
        sidecar.set_bookmarks(self.state.path, bookmarks)
        self.rebuild()

    def _on_click(self, item: QListWidgetItem) -> None:
        page = item.data(Qt.ItemDataRole.UserRole)
        if page is not None:
            self.navigate.emit(int(page))


class LayersPanel(QWidget):
    """Optional-content layer controls backed by the PDF's own UI config."""

    #: Whether the open PDF has layers; the rail dims Layers when it has none,
    #: as Acrobat shows the panel only for files with layers.
    available = pyqtSignal(bool)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None
        self.has_layers = False
        self._rebuilding = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.filter = QLineEdit()
        self.filter.setObjectName("SearchBar")
        self.filter.setPlaceholderText("Filter layers…")
        self.filter.textChanged.connect(self.rebuild)
        lay.addWidget(self.filter)
        self.list = QListWidget()
        self.list.itemChanged.connect(self._set_visibility)
        lay.addWidget(self.list, 1)

    def set_document(self, state) -> None:
        if self.state is not None:
            try:
                self.state.changed.disconnect(self.rebuild)
            except Exception:
                pass
        self.state = state
        if state is not None:
            state.changed.connect(self.rebuild)
        self.rebuild()

    def rebuild(self) -> None:
        self._rebuilding = True
        self.list.blockSignals(True)
        self.list.clear()
        if not self.state or not self.state.is_open:
            self.list.blockSignals(False)
            self._rebuilding = False
            self._set_available(False)
            return
        try:
            configs = self.state.doc.layer_ui_configs() or []
            ocgs = self.state.doc.get_ocgs() or {}
        except Exception:
            configs, ocgs = [], {}
        self._set_available(bool(configs or ocgs))
        query = self.filter.text().strip().casefold()
        if configs:
            for config in configs:
                text = str(config.get("text", "(layer)"))
                if query and query not in text.casefold():
                    continue
                depth = int(config.get("depth", 0) or 0)
                item = QListWidgetItem(icons.icon("layers", 16, "muted"),
                                       "  " * depth + text)
                item.setData(Qt.ItemDataRole.UserRole, int(config.get("number", -1)))
                item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Checked if config.get("on")
                                   else Qt.CheckState.Unchecked)
                if config.get("locked"):
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                    item.setToolTip("Locked by the document")
                self.list.addItem(item)
        elif ocgs:
            # Some PDFs contain OCGs without a user-editable configuration.
            for info in ocgs.values():
                text = str(info.get("name", "(layer)"))
                if not query or query in text.casefold():
                    self.list.addItem(QListWidgetItem(icons.icon("layers", 16, "muted"), text))
        else:
            self.list.addItem(QListWidgetItem("No optional-content layers"))
        self.list.blockSignals(False)
        self._rebuilding = False

    def _set_available(self, has_layers: bool) -> None:
        self.has_layers = has_layers
        self.available.emit(has_layers)

    def _set_visibility(self, item: QListWidgetItem) -> None:
        if self._rebuilding or not self.state or not self.state.is_open:
            return
        number = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(number, int) or number < 0:
            return
        try:
            self.state.begin_edit()
            # MuPDF action 2 forces off; 3 forces on.
            self.state.doc.set_layer_ui_config(
                number, 3 if item.checkState() == Qt.CheckState.Checked else 2)
            self.state.mark_modified()
        except Exception:
            self.rebuild()


class AttachmentsPanel(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        save = QPushButton(" Save selected…")
        icons.themed(save.setIcon, "save", 16)
        save.clicked.connect(self.save_selected)
        lay.addWidget(save)

    def set_document(self, state) -> None:
        self.state = state
        self.rebuild()

    def rebuild(self) -> None:
        self.list.clear()
        if not self.state or not self.state.is_open:
            return
        try:
            names = self.state.doc.embfile_names()
        except Exception:
            names = []
        if not names:
            self.list.addItem(QListWidgetItem("No attachments"))
            return
        for name in names:
            item = QListWidgetItem(icons.icon("attach", 16, "muted"), name)
            item.setData(Qt.ItemDataRole.UserRole, name)
            self.list.addItem(item)

    def save_selected(self) -> None:
        item = self.list.currentItem()
        if not item or not self.state:
            return
        name = item.data(Qt.ItemDataRole.UserRole)
        if not name:
            return
        target, _ = QFileDialog.getSaveFileName(self, "Save attachment", name)
        if not target:
            return
        try:
            data = self.state.doc.embfile_get(name)
            Path(target).write_bytes(data)
        except Exception as exc:
            messages.report(self, "Attachments", "Couldn't save the attachment.", exc)


#: Sidebar panels in order. "Bookmarks" is the PDF's outline, as Acrobat and
#: Foxit name it; "Page marks" are BMO's private, this-computer-only marks.
PANEL_NAMES = ("Pages", "Bookmarks", "Comments", "Page marks", "Layers", "Attachments")


class Sidebar(QFrame):
    navigate = pyqtSignal(int)
    pages_reordered = pyqtSignal(list)
    thumb_context = pyqtSignal(str, list)
    annot_activated = pyqtSignal(int, object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Sidebar")
        self.setMinimumWidth(150)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 16, 10, 6)
        self.heading = QLabel("Pages")
        self.heading.setObjectName("SidebarHeading")
        lay.addWidget(self.heading)
        self.page_count = QLabel("")
        self.page_count.setObjectName("Muted")
        lay.addWidget(self.page_count)
        self.tabs = QTabWidget()
        self.tabs.setObjectName("SidebarTabs")
        self.tabs.setTabPosition(QTabWidget.TabPosition.North)

        self.thumbnails = ThumbnailPanel()
        self.outline = OutlinePanel()
        self.annotations = ReviewPanel()
        self.bookmarks = BookmarksPanel()
        self.layers = LayersPanel()
        self.attachments = AttachmentsPanel()

        for panel, icon_name in (
            (self.thumbnails, "thumbnails"), (self.outline, "outline"),
            (self.annotations, "comment"), (self.bookmarks, "note"),
            (self.layers, "layers"), (self.attachments, "attach"),
        ):
            i = self.tabs.addTab(panel, "")
            icons.themed(lambda ic, idx=i: self.tabs.setTabIcon(idx, ic), icon_name, 16)
        for i, tip in enumerate(PANEL_NAMES):
            self.tabs.setTabToolTip(i, tip)
        lay.addWidget(self.tabs)
        self.tabs.tabBar().hide()
        self.tabs.currentChanged.connect(self._panel_changed)

        # Forward signals.
        self.thumbnails.page_activated.connect(self.navigate)
        self.thumbnails.pages_reordered.connect(self.pages_reordered)
        self.thumbnails.context_action.connect(self.thumb_context)
        self.outline.navigate.connect(self.navigate)
        self.bookmarks.navigate.connect(self.navigate)
        self.annotations.navigate_requested.connect(
            lambda page, rect: self.annot_activated.emit(page, rect))
        self.layers.available.connect(self._layers_available)

    def _layers_available(self, has_layers: bool) -> None:
        # Leave an empty Layers panel for Pages when the new PDF has none.
        if not has_layers and self.tabs.currentWidget() is self.layers:
            self.tabs.setCurrentIndex(0)

    def set_document(self, state, current_page_getter, review_metadata=None) -> None:
        self.page_count.setText(f"{state.page_count} pages" if state and state.is_open else "")
        self.thumbnails.set_document(state)
        self.outline.set_context(state, current_page_getter)
        entries = annot.list_annotations(state.doc) if state and state.is_open else []
        self.annotations.set_annotations(entries, review_metadata or {})
        self.bookmarks.set_context(state, current_page_getter)
        self.layers.set_document(state)
        self.attachments.set_document(state)

    def _panel_changed(self, index):
        self.heading.setText(PANEL_NAMES[index])
        self.page_count.setVisible(index == 0)
