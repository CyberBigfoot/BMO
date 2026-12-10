"""Table-of-contents / outline tree — now editable.

Shows the document's embedded outline (``doc.get_toc``) for navigation, and
lets the user edit it in place: add/rename/delete entries, retarget pages,
reorder by drag or context menu, and change nesting. Every edit is written
back with :func:`app.tools.outline.set_entries`, so it is a single undoable
operation and the tree refreshes through the existing ``state.changed`` hook.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QHBoxLayout,
    QInputDialog,
    QMenu,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app.state.document_state import DocumentState
from app.tools import outline as outline_tool
from app.ui import icons


class _OutlineTree(QTreeWidget):
    """Tree that reports drops so the panel can persist the new order."""

    dropped = pyqtSignal()

    def dropEvent(self, event) -> None:
        super().dropEvent(event)
        self.dropped.emit()


class OutlinePanel(QWidget):
    navigate = pyqtSignal(int)   # 0-based page

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state: DocumentState | None = None
        self._current_page = lambda: 0
        self._rebuilding = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        self.tree = _OutlineTree()
        self.tree.setHeaderHidden(True)
        self.tree.setIndentation(14)
        self.tree.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.tree.setDefaultDropAction(Qt.DropAction.MoveAction)
        # F2 renames; double-click keeps its navigate/expand behavior.
        self.tree.setEditTriggers(QAbstractItemView.EditTrigger.EditKeyPressed)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_menu)
        self.tree.itemClicked.connect(self._on_clicked)
        self.tree.itemChanged.connect(self._on_item_changed)
        self.tree.dropped.connect(self._commit)
        lay.addWidget(self.tree, 1)

        row = QHBoxLayout()
        # Acrobat and Foxit call the PDF outline "Bookmarks"; so does BMO.
        add = QPushButton(" Add bookmark")
        icons.themed(add.setIcon, "outline", 16)
        add.setToolTip("Add a bookmark for the current page. Bookmarks are saved in the PDF.")
        add.clicked.connect(self._add_after_selected)
        rm = QPushButton("")
        icons.themed(rm.setIcon, "delete", 16, "danger")
        rm.setToolTip("Delete the selected bookmark (and the bookmarks inside it)")
        rm.clicked.connect(self._delete_selected)
        row.addWidget(add, 1)
        row.addWidget(rm)
        lay.addLayout(row)

    # ------------------------------------------------------------- document
    def set_context(self, state: DocumentState | None, current_page_getter) -> None:
        if self.state is not None:
            try:
                self.state.changed.disconnect(self.rebuild)
            except Exception:
                pass
        self.state = state
        if current_page_getter is not None:
            self._current_page = current_page_getter
        if state is not None:
            state.changed.connect(self.rebuild)
        self.rebuild()

    def rebuild(self) -> None:
        self._rebuilding = True
        self.tree.blockSignals(True)
        try:
            self.tree.clear()
            if not self.state or not self.state.is_open:
                return
            toc = outline_tool.get_entries(self.state)
            if not toc:
                placeholder = QTreeWidgetItem(
                    ["No bookmarks — right-click or use “Add bookmark”"])
                placeholder.setForeground(0, Qt.GlobalColor.gray)
                placeholder.setData(0, Qt.ItemDataRole.UserRole, None)
                placeholder.setFlags(Qt.ItemFlag.ItemIsEnabled)
                self.tree.addTopLevelItem(placeholder)
                return
            stack: list[tuple[int, QTreeWidgetItem]] = []
            for level, title, page in toc:
                node = self._make_item(title.strip() or "(untitled)",
                                       max(0, page - 1))
                while stack and stack[-1][0] >= level:
                    stack.pop()
                if stack:
                    stack[-1][1].addChild(node)
                else:
                    self.tree.addTopLevelItem(node)
                stack.append((level, node))
            self.tree.expandToDepth(1)
        finally:
            self.tree.blockSignals(False)
            self._rebuilding = False

    @staticmethod
    def _make_item(title: str, page0: int) -> QTreeWidgetItem:
        node = QTreeWidgetItem([title])
        node.setData(0, Qt.ItemDataRole.UserRole, page0)
        node.setFlags(node.flags() | Qt.ItemFlag.ItemIsEditable
                      | Qt.ItemFlag.ItemIsDragEnabled | Qt.ItemFlag.ItemIsDropEnabled)
        node.setToolTip(0, f"Page {page0 + 1} — double-click to go, F2 to rename")
        return node

    # ----------------------------------------------------------- navigation
    def _on_clicked(self, item: QTreeWidgetItem, _column: int) -> None:
        page = item.data(0, Qt.ItemDataRole.UserRole)
        if page is not None:
            self.navigate.emit(int(page))

    # -------------------------------------------------------------- editing
    def _commit(self) -> None:
        """Flatten the tree and write it back as the document outline."""
        if not self.state or not self.state.is_open:
            return
        toc: list = []

        def walk(item: QTreeWidgetItem, level: int) -> None:
            page = item.data(0, Qt.ItemDataRole.UserRole)
            if page is None:      # the "No outline" placeholder
                return
            toc.append([level, item.text(0), int(page) + 1])
            for i in range(item.childCount()):
                walk(item.child(i), level + 1)

        for i in range(self.tree.topLevelItemCount()):
            walk(self.tree.topLevelItem(i), 1)
        outline_tool.set_entries(self.state, toc)

    def _on_item_changed(self, _item: QTreeWidgetItem, _column: int) -> None:
        if not self._rebuilding:
            self._commit()

    def _selected(self) -> QTreeWidgetItem | None:
        item = self.tree.currentItem()
        if item is not None and item.data(0, Qt.ItemDataRole.UserRole) is None:
            return None
        return item

    def _add_after_selected(self) -> None:
        if not self.state or not self.state.is_open:
            return
        page = self._current_page()
        new = self._make_item(f"Page {page + 1}", page)
        sel = self._selected()
        self.tree.blockSignals(True)
        if sel is None:
            if (self.tree.topLevelItemCount() == 1
                    and self.tree.topLevelItem(0).data(0, Qt.ItemDataRole.UserRole) is None):
                self.tree.takeTopLevelItem(0)   # replace the placeholder
            self.tree.addTopLevelItem(new)
        else:
            parent = sel.parent()
            if parent is None:
                idx = self.tree.indexOfTopLevelItem(sel)
                self.tree.insertTopLevelItem(idx + 1, new)
            else:
                parent.insertChild(parent.indexOfChild(sel) + 1, new)
        self.tree.blockSignals(False)
        self._commit()

    def _add_child(self, sel: QTreeWidgetItem) -> None:
        page = self._current_page()
        new = self._make_item(f"Page {page + 1}", page)
        self.tree.blockSignals(True)
        sel.addChild(new)
        sel.setExpanded(True)
        self.tree.blockSignals(False)
        self._commit()

    def _delete_selected(self) -> None:
        sel = self._selected()
        if sel is None:
            return
        parent = sel.parent()
        self.tree.blockSignals(True)
        if parent is None:
            self.tree.takeTopLevelItem(self.tree.indexOfTopLevelItem(sel))
        else:
            parent.removeChild(sel)
        self.tree.blockSignals(False)
        self._commit()

    def _set_target_page(self, sel: QTreeWidgetItem) -> None:
        total = self.state.page_count
        current = int(sel.data(0, Qt.ItemDataRole.UserRole)) + 1
        page, ok = QInputDialog.getInt(self, "Set target page",
                                       f"Which page should this bookmark open? (1\u2013{total})",
                                       current, 1, total)
        if ok:
            sel.setData(0, Qt.ItemDataRole.UserRole, page - 1)
            self._commit()

    def _move(self, sel: QTreeWidgetItem, delta: int) -> None:
        parent = sel.parent()
        self.tree.blockSignals(True)
        if parent is None:
            idx = self.tree.indexOfTopLevelItem(sel)
            if 0 <= idx + delta < self.tree.topLevelItemCount():
                self.tree.takeTopLevelItem(idx)
                self.tree.insertTopLevelItem(idx + delta, sel)
        else:
            idx = parent.indexOfChild(sel)
            if 0 <= idx + delta < parent.childCount():
                parent.removeChild(sel)
                parent.insertChild(idx + delta, sel)
        self.tree.setCurrentItem(sel)
        self.tree.blockSignals(False)
        self._commit()

    def _promote(self, sel: QTreeWidgetItem) -> None:
        """Outdent: become the next sibling of the current parent."""
        parent = sel.parent()
        if parent is None:
            return
        self.tree.blockSignals(True)
        parent.removeChild(sel)
        grand = parent.parent()
        if grand is None:
            self.tree.insertTopLevelItem(
                self.tree.indexOfTopLevelItem(parent) + 1, sel)
        else:
            grand.insertChild(grand.indexOfChild(parent) + 1, sel)
        self.tree.setCurrentItem(sel)
        self.tree.blockSignals(False)
        self._commit()

    def _demote(self, sel: QTreeWidgetItem) -> None:
        """Indent: become a child of the previous sibling."""
        parent = sel.parent()
        self.tree.blockSignals(True)
        if parent is None:
            idx = self.tree.indexOfTopLevelItem(sel)
            if idx == 0:
                self.tree.blockSignals(False)
                return
            prev = self.tree.topLevelItem(idx - 1)
            self.tree.takeTopLevelItem(idx)
        else:
            idx = parent.indexOfChild(sel)
            if idx == 0:
                self.tree.blockSignals(False)
                return
            prev = parent.child(idx - 1)
            parent.removeChild(sel)
        prev.addChild(sel)
        prev.setExpanded(True)
        self.tree.setCurrentItem(sel)
        self.tree.blockSignals(False)
        self._commit()

    # --------------------------------------------------------- context menu
    def _show_menu(self, pos) -> None:
        if not self.state or not self.state.is_open:
            return
        sel = self._selected()
        menu = QMenu(self)
        menu.addAction("Add bookmark for current page", self._add_after_selected)
        if sel is not None:
            menu.addAction("Add bookmark inside this one", lambda: self._add_child(sel))
            menu.addSeparator()
            menu.addAction("Rename\tF2", lambda: self.tree.editItem(sel))
            menu.addAction("Set target page…", lambda: self._set_target_page(sel))
            menu.addSeparator()
            menu.addAction("Move up", lambda: self._move(sel, -1))
            menu.addAction("Move down", lambda: self._move(sel, +1))
            menu.addAction("Promote (outdent)", lambda: self._promote(sel))
            menu.addAction("Demote (indent)", lambda: self._demote(sel))
            menu.addSeparator()
            menu.addAction("Delete bookmark", self._delete_selected)
        menu.exec(self.tree.viewport().mapToGlobal(pos))
