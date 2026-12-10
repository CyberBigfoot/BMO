"""Organize pages: every page as a large thumbnail, as in Acrobat and Foxit.

Drag thumbnails to reorder; a blue bar shows where they will land. Select
several with Ctrl or Shift. Drop PDF files from Explorer to insert them there.
The buttons and the right-click menu rotate, delete, duplicate, extract, insert
and replace the selected pages. Every change goes straight into the open
document and can be undone; double-click a page to go to it.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QPushButton, QSlider, QVBoxLayout)

from app.tools.page_manager import format_page_range
from app.ui import icons
from app.viewer.thumbnail_panel import ThumbnailPanel


class OrganizePagesDialog(QDialog):
    def __init__(self, window, state) -> None:
        super().__init__(window)
        self.window, self.state = window, state
        self.setWindowTitle(f"Organize pages — {state.display_name}")
        self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        lay = QVBoxLayout(self)

        # Two rows, so a small window never clips the buttons.
        bar = QHBoxLayout()
        second = QHBoxLayout()
        self.buttons = {}
        for number, (key, label, icon_name, tip) in enumerate((
                ("rotate_ccw", "Rotate left", "rotate_ccw", "Rotate the selected pages 90° counter-clockwise"),
                ("rotate_cw", "Rotate right", "rotate_cw", "Rotate the selected pages 90° clockwise"),
                ("delete", "Delete", "delete", "Delete the selected pages (Delete key)"),
                ("duplicate", "Duplicate", "plus", "Copy the selected pages and put the copies right after them"),
                ("extract", "Extract…", "extract", "Save the selected pages as a new PDF (this file is not changed)"),
                ("insert_pdf", "Insert from PDF…", "merge",
                 "Insert the pages of another PDF after the selected page. "
                 "You can also drop PDF files onto the pages."),
                ("insert_blank", "Insert blank page", "plus", "Add an empty page after the selected page"),
                ("replace", "Replace…", "replace_pages", "Replace the selected pages with pages from another PDF"))):
            button = QPushButton(label)
            icons.themed(button.setIcon, icon_name, 18)
            button.setToolTip(tip)
            button.clicked.connect(lambda _=False, k=key: self.run(k))
            (bar if number < 5 else second).addWidget(button)
            self.buttons[key] = button
        bar.addStretch(1)
        second.addStretch(1)
        second.addWidget(QLabel("Thumbnail size"))
        self.size = QSlider(Qt.Orientation.Horizontal)
        self.size.setRange(90, 320)
        self.size.setSingleStep(20)
        self.size.setPageStep(40)
        self.size.setValue(170)
        self.size.setFixedWidth(140)
        self.size.setAccessibleName("Thumbnail size")
        # Clicks on the track and arrow keys resize too, not only a released drag;
        # the short wait keeps a drag from re-rendering every step.
        self._resize = QTimer(self, singleShot=True, interval=150)
        self._resize.timeout.connect(lambda: self.pages.set_thumb_width(self.size.value()))
        self.size.valueChanged.connect(lambda _v: self._resize.start())
        second.addWidget(self.size)
        lay.addLayout(bar)
        lay.addLayout(second)

        self.pages = ThumbnailPanel(self, thumb_width=170, accept_files=True)
        self.pages.setObjectName("OrganizePages")
        self.pages.setSpacing(14)
        self.pages.set_document(state)
        self.pages.context_action.connect(self._context_action)
        self.pages.pages_reordered.connect(self.window._on_pages_reordered)
        self.pages.files_dropped.connect(self._insert_files)
        self.pages.itemDoubleClicked.connect(self._open_page)
        self.pages.itemSelectionChanged.connect(self._update_buttons)
        state.changed.connect(self._update_buttons)
        lay.addWidget(self.pages, 1)

        footer = QHBoxLayout()
        notes = QVBoxLayout()
        self.selected_label = QLabel("")
        self.selected_label.setWordWrap(True)
        notes.addWidget(self.selected_label)
        self.hint = QLabel("Drag pages to put them in a new order; a blue line shows where they will go. "
                           "Drop PDF files here to insert them. Right-click a page for more. "
                           "Changes apply to the open document; Undo (Ctrl+Z) reverses them.")
        self.hint.setObjectName("Muted")
        self.hint.setWordWrap(True)
        notes.addWidget(self.hint)
        footer.addLayout(notes, 1)
        done = QPushButton("Done")
        done.setObjectName("Primary")
        done.setDefault(True)
        done.clicked.connect(self.accept)
        footer.addWidget(done)
        lay.addLayout(footer)

        QShortcut(QKeySequence(QKeySequence.StandardKey.Delete), self.pages,
                  activated=lambda: self.run("delete"))
        QShortcut(QKeySequence(QKeySequence.StandardKey.Undo), self, activated=self._undo)
        QShortcut(QKeySequence(QKeySequence.StandardKey.Redo), self, activated=self._redo)
        self._update_buttons()
        size = window.size()
        self.resize(int(size.width() * .85), int(size.height() * .85))

    def done(self, result: int) -> None:
        try:
            self.state.changed.disconnect(self._update_buttons)
        except (TypeError, RuntimeError):
            pass
        self.pages.set_document(None)
        super().done(result)

    # ------------------------------------------------------------ actions
    def selection(self) -> list[int]:
        return self.pages.selected_pages()

    def _update_buttons(self) -> None:
        pages = self.selection()
        has = bool(pages)
        count = self.state.page_count if self.state.is_open else 0
        for key, button in self.buttons.items():
            button.setEnabled(has or key in ("insert_pdf", "insert_blank"))
        # A PDF keeps at least one page.
        self.buttons["delete"].setEnabled(has and len(pages) < count)
        if not pages:
            self.selected_label.setText(f"{count} pages · click a page to select it")
        elif len(pages) == 1:
            self.selected_label.setText(f"Page {pages[0] + 1} of {count} selected")
        else:
            self.selected_label.setText(f"{len(pages)} pages selected ({format_page_range(pages)})")

    def run(self, key: str) -> None:
        pages = self.selection()
        if not pages and key not in ("insert_pdf", "insert_blank"):
            return
        if key == "delete" and len(pages) >= self.state.page_count:
            return
        anchor = pages[-1] if pages else self.state.page_count - 1
        if key == "insert_pdf":
            self.window.merge_pdf(page=anchor)
        elif key == "replace":
            self.window.replace_pages(pages)
        elif key == "insert_blank":
            self.window.on_thumb_context("insert_blank", [anchor])
            self.pages.select_pages([anchor + 1], scroll=True)
        else:
            self._context_action(key, pages)

    def _context_action(self, action: str, pages: list[int]) -> None:
        placed = self.window.on_thumb_context(action, pages)
        if placed:
            self.pages.select_pages(placed, scroll=True)    # moved pages stay selected
        elif action.startswith("rotate"):
            self.pages.select_pages(pages)   # rotate again without reselecting

    def _insert_files(self, paths: list, gap: int) -> None:
        before = self.state.page_count
        self.window.insert_pdf_files(paths, gap if gap < before else -1)
        added = self.state.page_count - before
        if added > 0:
            self.pages.select_pages(range(gap, gap + added), scroll=True)

    def _open_page(self, item) -> None:
        self.window.go_to_page(item.data(Qt.ItemDataRole.UserRole))
        self.accept()

    def _undo(self) -> None:
        if self.state.can_undo:
            self.state.undo()

    def _redo(self) -> None:
        if self.state.can_redo:
            self.state.redo()
