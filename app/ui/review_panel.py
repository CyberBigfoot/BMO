"""Local, single-user review list for PDF annotations.

The panel has no dependency on a document, cloud service, or sidecar format.
Its host supplies annotation mappings plus optional locally persisted metadata
keyed by the annotation's stable ``annotation_id`` (usually its PDF xref).
When the user changes a status, the host receives a signal and decides whether
and where that metadata is saved.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any, Iterable, Mapping

from PyQt6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QItemSelectionModel,
    QObject,
    QSortFilterProxyModel,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import QAction, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QStackedWidget,
    QStyledItemDelegate,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


REVIEW_STATUSES = ("Open", "In Progress", "Resolved")
_COLUMNS = ("page", "annotation_type", "author", "date", "status", "subject", "note")
_HEADERS = ("Page", "Type", "Author", "Date", "Status", "Subject", "Note")
_SORT_ROLE = int(Qt.ItemDataRole.UserRole) + 1


def _canonical_status(value: Any) -> str:
    """Return one of BMO's intentionally small, personal review statuses."""
    value = str(value or "").strip()
    normalized = value.casefold().replace("_", " ").replace("-", " ")
    normalized = " ".join(normalized.split())
    for status in REVIEW_STATUSES:
        if normalized == status.casefold():
            return status
    return "Open"


def _metadata_for(
    metadata: Mapping[object, Mapping[str, Any]] | None, raw_id: Any, annotation_id: str
) -> Mapping[str, Any]:
    if not metadata:
        return {}
    # Hosts frequently load JSON (string keys) while an in-memory caller may
    # key metadata by the integer PDF xref.  Accept either without dictating a
    # persistence representation.
    for key in (raw_id, annotation_id):
        try:
            candidate = metadata.get(key)
        except TypeError:
            candidate = None
        if isinstance(candidate, Mapping):
            return candidate
    return {}


def _annotation_id(annotation: Mapping[str, Any], ordinal: int) -> tuple[Any, str]:
    raw_id = annotation.get("annotation_id")
    if raw_id is None:
        raw_id = annotation.get("id")
    if raw_id is None:
        raw_id = annotation.get("key")
    if raw_id is None:
        raw_id = annotation.get("xref")
    # An xref is stable for the life of the opened PDF.  The ordinal fallback
    # keeps the panel usable for ad-hoc sources; hosts that persist metadata
    # should supply ``annotation_id`` for such records.
    if raw_id is None:
        raw_id = f"annotation-{ordinal}"
    return raw_id, str(raw_id)


def _date_sort_value(value: str) -> float:
    if not value:
        return 0.0
    raw = value.strip()
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        pass
    try:
        raw = raw[2:16] if raw.startswith("D:") else raw[:14]
        return datetime.strptime(raw, "%Y%m%d%H%M%S").timestamp()
    except (TypeError, ValueError):
        return 0.0


@dataclass(frozen=True)
class ReviewItem:
    """One annotation rendered in the Review List.

    ``page`` is zero-based, matching BMO's PDF canvas and annotation helpers.
    ``rect`` is intentionally an opaque object: callers can pass a
    ``fitz.Rect`` and use it for precise navigation without coupling this
    generic panel to PyMuPDF.
    """

    annotation_id: str
    page: int
    annotation_type: str
    author: str = ""
    date: str = ""
    status: str = "Open"
    subject: str = ""
    note: str = ""
    rect: object | None = None

    @classmethod
    def from_annotation(
        cls,
        annotation: Mapping[str, Any],
        metadata: Mapping[str, Any] | None = None,
        *,
        ordinal: int = 0,
    ) -> "ReviewItem":
        """Build an item from BMO's ``list_annotations``-style mapping.

        Metadata is deliberately only an input.  Expected optional keys are
        ``status``, ``subject``, and ``note``; an explicit metadata note takes
        precedence over the PDF annotation's ``content``.
        """
        _, annotation_id = _annotation_id(annotation, ordinal)
        local = metadata if isinstance(metadata, Mapping) else {}
        try:
            page = int(annotation.get("page", 0))
        except (TypeError, ValueError):
            page = 0
        return cls(
            annotation_id=annotation_id,
            page=max(0, page),
            annotation_type=str(annotation.get("type", annotation.get("annotation_type", "Annotation")) or "Annotation"),
            author=str(annotation.get("author", "") or ""),
            date=str(annotation.get("date", "") or ""),
            status=_canonical_status(local.get("status", annotation.get("status", "Open"))),
            subject=str(local.get("subject", annotation.get("subject", "")) or ""),
            note=str(local.get("note", annotation.get("note", annotation.get("content", ""))) or ""),
            rect=annotation.get("rect"),
        )

    def as_record(self) -> dict[str, Any]:
        """Return a plain record suitable for a host or export helper."""
        return {
            "annotation_id": self.annotation_id,
            "page": self.page,
            "type": self.annotation_type,
            "annotation_type": self.annotation_type,
            "author": self.author,
            "date": self.date,
            "status": self.status,
            "subject": self.subject,
            "note": self.note,
            "rect": self.rect,
        }

    def sort_value(self, column: int) -> int | float | str:
        values: tuple[int | float | str, ...] = (
            self.page,
            self.annotation_type.casefold(),
            self.author.casefold(),
            _date_sort_value(self.date),
            self.status.casefold(),
            self.subject.casefold(),
            self.note.casefold(),
        )
        return values[column]


class ReviewTableModel(QAbstractTableModel):
    """Small Qt model that owns only the panel's in-memory display state."""

    status_edited = pyqtSignal(str, str)  # annotation_id, status

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._items: list[ReviewItem] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._items)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(_COLUMNS)

    def data(self, index: QModelIndex, role: int = int(Qt.ItemDataRole.DisplayRole)) -> Any:  # noqa: N802
        if not index.isValid() or not (0 <= index.row() < len(self._items)):
            return None
        item = self._items[index.row()]
        column = index.column()
        if role in (int(Qt.ItemDataRole.DisplayRole), int(Qt.ItemDataRole.EditRole)):
            if column == 0:
                return str(item.page + 1)
            return getattr(item, _COLUMNS[column])
        if role == _SORT_ROLE:
            return item.sort_value(column)
        if role == int(Qt.ItemDataRole.ToolTipRole):
            if column == 0:
                return f"Go to page {item.page + 1}"
            if column == 4:
                return "Personal local review status"
            value = getattr(item, _COLUMNS[column])
            return str(value) if value else None
        if role == int(Qt.ItemDataRole.UserRole):
            return item
        return None

    def headerData(  # noqa: N802
        self, section: int, orientation: Qt.Orientation,
        role: int = int(Qt.ItemDataRole.DisplayRole),
    ) -> Any:
        if orientation == Qt.Orientation.Horizontal and role == int(Qt.ItemDataRole.DisplayRole):
            return _HEADERS[section] if 0 <= section < len(_HEADERS) else None
        return super().headerData(section, orientation, role)

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        flags = Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable
        if index.column() == 4:
            flags |= Qt.ItemFlag.ItemIsEditable
        return flags

    def setData(self, index: QModelIndex, value: Any, role: int = int(Qt.ItemDataRole.EditRole)) -> bool:  # noqa: N802
        if not index.isValid() or index.column() != 4 or role != int(Qt.ItemDataRole.EditRole):
            return False
        return self._set_status(index.row(), value, notify=True)

    def set_items(self, items: Iterable[ReviewItem]) -> None:
        self.beginResetModel()
        self._items = list(items)
        self.endResetModel()

    def items(self) -> list[ReviewItem]:
        return list(self._items)

    def item_at(self, row: int) -> ReviewItem | None:
        return self._items[row] if 0 <= row < len(self._items) else None

    def item_by_id(self, annotation_id: str) -> ReviewItem | None:
        return next((item for item in self._items if item.annotation_id == str(annotation_id)), None)

    def set_item_status(self, annotation_id: str, status: str, *, notify: bool = False) -> bool:
        for row, item in enumerate(self._items):
            if item.annotation_id == str(annotation_id):
                return self._set_status(row, status, notify=notify)
        return False

    def _set_status(self, row: int, status: Any, *, notify: bool) -> bool:
        item = self.item_at(row)
        if item is None:
            return False
        status = _canonical_status(status)
        if item.status == status:
            return True
        self._items[row] = replace(item, status=status)
        index = self.index(row, 4)
        self.dataChanged.emit(index, index, [
            int(Qt.ItemDataRole.DisplayRole), int(Qt.ItemDataRole.EditRole), _SORT_ROLE,
        ])
        if notify:
            self.status_edited.emit(item.annotation_id, status)
        return True


class ReviewFilterProxyModel(QSortFilterProxyModel):
    """Column-aware local filtering and correctly typed table sorting."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._search = ""
        self._status = ""
        self._type = ""
        self.setDynamicSortFilter(True)
        self.setSortRole(_SORT_ROLE)

    def set_search(self, text: str) -> None:
        text = str(text or "").casefold().strip()
        if text != self._search:
            self._search = text
            self.invalidateFilter()

    def set_status_filter(self, status: str) -> None:
        status = _canonical_status(status) if status else ""
        if status != self._status:
            self._status = status
            self.invalidateFilter()

    def set_type_filter(self, annotation_type: str) -> None:
        annotation_type = str(annotation_type or "").casefold().strip()
        if annotation_type != self._type:
            self._type = annotation_type
            self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:  # noqa: N802
        model = self.sourceModel()
        if not isinstance(model, ReviewTableModel):
            return True
        item = model.item_at(source_row)
        if item is None:
            return False
        if self._status and item.status != self._status:
            return False
        if self._type and item.annotation_type.casefold() != self._type:
            return False
        if self._search:
            searchable = " ".join((
                str(item.page + 1), item.annotation_type, item.author, item.date,
                item.status, item.subject, item.note,
            )).casefold()
            return self._search in searchable
        return True

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:  # noqa: N802
        left_value = left.data(_SORT_ROLE)
        right_value = right.data(_SORT_ROLE)
        try:
            return left_value < right_value
        except TypeError:
            return str(left_value) < str(right_value)


class StatusDelegate(QStyledItemDelegate):
    """Compact status picker used only by the editable Status column."""

    def createEditor(self, parent: QWidget, option, index: QModelIndex) -> QWidget:  # noqa: N802
        combo = QComboBox(parent)
        combo.addItems(REVIEW_STATUSES)
        return combo

    def setEditorData(self, editor: QWidget, index: QModelIndex) -> None:  # noqa: N802
        if isinstance(editor, QComboBox):
            current = str(index.data(int(Qt.ItemDataRole.EditRole)) or "Open")
            editor.setCurrentIndex(max(0, editor.findText(current)))

    def setModelData(self, editor: QWidget, model, index: QModelIndex) -> None:  # noqa: N802
        if isinstance(editor, QComboBox):
            model.setData(index, editor.currentText(), int(Qt.ItemDataRole.EditRole))


class ReviewPanel(QFrame):
    """A filterable review-list panel with host-owned metadata persistence.

    Public inputs:

    * :meth:`set_annotations` accepts annotation mappings and optional metadata
      keyed by each annotation's ``annotation_id`` / ``xref``.
    * :meth:`set_items` accepts already-normalized :class:`ReviewItem` values.
    * :meth:`set_status` updates an item programmatically without writing state.

    Signals intentionally hand policy to the host:

    * ``navigate_requested(page, rect)`` — page is zero-based.
    * ``status_changed(annotation_id, status)`` — persist if desired.
    * ``export_requested(format, records)`` — records are the current filtered
      rows, ready for ``app.tools.review_export``.
    """

    navigate_requested = pyqtSignal(int, object)
    status_changed = pyqtSignal(str, str)
    export_requested = pyqtSignal(str, object)
    #: ("note" | "reply" | "delete", [annotation ids]) — the host edits the PDF.
    comment_action = pyqtSignal(str, object)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ReviewPanel")
        self.setFrameShape(QFrame.Shape.NoFrame)

        self.model = ReviewTableModel(self)
        self.proxy = ReviewFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.model.status_edited.connect(self.status_changed)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel("Comments")
        title.setObjectName("SectionHeader")
        header.addWidget(title)
        self._count = QLabel("0 markups")
        self._count.setObjectName("Muted")
        header.addWidget(self._count)
        header.addStretch(1)
        self._local_label = QLabel("Local only")
        self._local_label.setObjectName("Muted")
        self._local_label.setToolTip("Personal review states stay on this device unless the host saves them.")
        header.addWidget(self._local_label)
        root.addLayout(header)

        filters = QHBoxLayout()
        filters.setSpacing(6)
        self.search = QLineEdit()
        self.search.setObjectName("SearchBar")
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Search markups")
        self.search.setToolTip("Search page, type, author, status, subject, or note")
        self.search.textChanged.connect(self.proxy.set_search)
        filters.addWidget(self.search, 1)

        self.status_filter = QComboBox()
        self.status_filter.setToolTip("Filter by personal review status")
        self.status_filter.addItem("All statuses", "")
        for status in REVIEW_STATUSES:
            self.status_filter.addItem(status, status)
        self.status_filter.currentIndexChanged.connect(
            lambda _index: self.proxy.set_status_filter(self.status_filter.currentData()))
        filters.addWidget(self.status_filter)

        self.type_filter = QComboBox()
        self.type_filter.setToolTip("Filter by markup type")
        self.type_filter.addItem("All types", "")
        self.type_filter.currentIndexChanged.connect(
            lambda _index: self.proxy.set_type_filter(self.type_filter.currentData()))
        filters.addWidget(self.type_filter)

        self.export_button = QToolButton()
        self.export_button.setText("Export")
        self.export_button.setToolTip("Export the currently filtered markup list")
        self.export_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        export_menu = QMenu(self.export_button)
        for label, export_format in (
            ("CSV…", "csv"), ("Markdown…", "markdown"), ("PDF report…", "pdf"),
        ):
            action = QAction(label, export_menu)
            # Findable with Find a tool (Ctrl+K) under a self-explanatory name.
            action.setProperty("command_label", "Export comment list as " + label)
            action.setProperty("command_path", "Comments panel > Export")
            action.setProperty("description", "Save the comments shown in the Comments panel, with the current filters.")
            action.triggered.connect(
                lambda _checked=False, fmt=export_format: self._request_export(fmt))
            export_menu.addAction(action)
        self.export_button.setMenu(export_menu)
        filters.addWidget(self.export_button)
        root.addLayout(filters)

        self.table = QTableView()
        self.table.setObjectName("ReviewTable")
        self.table.setModel(self.proxy)
        self.table.setItemDelegateForColumn(4, StatusDelegate(self.table))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.SelectedClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        for column in (1, 2, 3, 4):
            self.table.horizontalHeader().setSectionResizeMode(column, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.ResizeMode.Interactive)
        self.table.setColumnWidth(5, 130)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._show_context_menu)
        self.table.doubleClicked.connect(self._handle_double_click)
        self.table.setStyleSheet(
            "QTableView#ReviewTable { border: 1px solid palette(mid); border-radius: 5px; }"
            "QTableView#ReviewTable:focus { border: 2px solid palette(highlight); }"
            "QTableView#ReviewTable::item { padding: 4px 6px; }"
        )

        self._stack = QStackedWidget()
        self._stack.addWidget(self.table)
        self._empty = QLabel("No markups yet.")
        self._empty.setObjectName("Muted")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._stack.addWidget(self._empty)
        root.addWidget(self._stack, 1)

        self._go_shortcut = QShortcut(QKeySequence("Return"), self.table)
        self._go_shortcut.activated.connect(self._navigate_current)
        self._enter_shortcut = QShortcut(QKeySequence("Enter"), self.table)
        self._enter_shortcut.activated.connect(self._navigate_current)
        self._delete_shortcut = QShortcut(QKeySequence("Delete"), self.table)
        self._delete_shortcut.setContext(Qt.ShortcutContext.WidgetShortcut)
        self._delete_shortcut.activated.connect(self._delete_selected)

        for signal in (self.proxy.modelReset, self.proxy.rowsInserted, self.proxy.rowsRemoved,
                       self.proxy.layoutChanged):
            signal.connect(lambda *_args: self._refresh_summary())
        self.model.dataChanged.connect(lambda *_args: self._refresh_summary())
        self._refresh_summary()

    # -------------------------------------------------------------- public API
    def set_annotations(
        self,
        annotations: Iterable[Mapping[str, Any]],
        metadata: Mapping[object, Mapping[str, Any]] | None = None,
    ) -> None:
        """Display annotations plus optional caller-owned local metadata.

        For BMO's existing ``annotation_tools.list_annotations(doc)`` output,
        pass a metadata mapping such as ``{str(xref): {"status": "Resolved",
        "subject": "Legal review"}}``.  This method never reads or writes a
        sidecar/PDF; the host owns that policy.
        """
        items: list[ReviewItem] = []
        for ordinal, annotation in enumerate(annotations):
            raw_id, annotation_id = _annotation_id(annotation, ordinal)
            items.append(ReviewItem.from_annotation(
                annotation, _metadata_for(metadata, raw_id, annotation_id), ordinal=ordinal))
        self.set_items(items)

    def set_items(self, items: Iterable[ReviewItem]) -> None:
        """Replace visible rows with normalized, already-local data."""
        self.model.set_items(items)
        self._rebuild_type_filter()
        self._refresh_summary()

    def set_status(self, annotation_id: str, status: str, *, notify: bool = False) -> bool:
        """Update a local status; set ``notify`` when this should be persisted."""
        return self.model.set_item_status(annotation_id, status, notify=notify)

    def metadata_snapshot(self) -> dict[str, dict[str, str]]:
        """Return metadata the host may persist using its chosen local store."""
        return {
            item.annotation_id: {"status": item.status, "subject": item.subject}
            for item in self.model.items()
        }

    def filtered_records(self) -> list[dict[str, Any]]:
        """Return visible rows in their current sorted/filter order."""
        records: list[dict[str, Any]] = []
        for row in range(self.proxy.rowCount()):
            proxy_index = self.proxy.index(row, 0)
            source_index = self.proxy.mapToSource(proxy_index)
            item = self.model.item_at(source_index.row())
            if item is not None:
                records.append(item.as_record())
        return records

    def selected_records(self) -> list[dict[str, Any]]:
        """Return selected rows in current display order for host conveniences."""
        selected = {index.row() for index in self.table.selectionModel().selectedRows()}
        return [record for row, record in enumerate(self.filtered_records()) if row in selected]

    # --------------------------------------------------------------- handlers
    def _rebuild_type_filter(self) -> None:
        previous = self.type_filter.currentData()
        types = sorted({item.annotation_type for item in self.model.items()}, key=str.casefold)
        self.type_filter.blockSignals(True)
        self.type_filter.clear()
        self.type_filter.addItem("All types", "")
        for annotation_type in types:
            self.type_filter.addItem(annotation_type, annotation_type)
        index = self.type_filter.findData(previous)
        self.type_filter.setCurrentIndex(index if index >= 0 else 0)
        self.type_filter.blockSignals(False)
        self.proxy.set_type_filter(self.type_filter.currentData())

    def _refresh_summary(self) -> None:
        total = self.model.rowCount()
        visible = self.proxy.rowCount()
        self._count.setText(
            f"{visible} of {total} markup{'s' if total != 1 else ''}"
            if visible != total else f"{total} markup{'s' if total != 1 else ''}"
        )
        if visible:
            self._stack.setCurrentWidget(self.table)
        else:
            self._empty.setText("No markups yet." if total == 0 else "No markups match the current filters.")
            self._stack.setCurrentWidget(self._empty)

    def _request_export(self, export_format: str) -> None:
        self.export_requested.emit(export_format, self.filtered_records())

    def _navigate_current(self) -> None:
        selected = self.table.selectionModel().selectedRows()
        if selected:
            self._navigate_index(selected[0])
        elif self.table.currentIndex().isValid():
            self._navigate_index(self.table.currentIndex())

    def _handle_double_click(self, proxy_index: QModelIndex) -> None:
        # Double-clicking Status opens its delegate; all other columns navigate
        # to the markup as reviewers expect from a list row.
        if proxy_index.column() != 4:
            self._navigate_index(proxy_index)

    def _navigate_index(self, proxy_index: QModelIndex) -> None:
        if not proxy_index.isValid():
            return
        source_index = self.proxy.mapToSource(proxy_index)
        item = self.model.item_at(source_index.row())
        if item is not None:
            self.navigate_requested.emit(item.page, item.rect)

    def _show_context_menu(self, position) -> None:
        index = self.table.indexAt(position)
        if not index.isValid():
            return
        selection = self.table.selectionModel()
        selection.select(
            index,
            QItemSelectionModel.SelectionFlag.ClearAndSelect | QItemSelectionModel.SelectionFlag.Rows,
        )
        source_index = self.proxy.mapToSource(index)
        item = self.model.item_at(source_index.row())
        if item is None:
            return

        menu = QMenu(self)
        go_action = menu.addAction(f"Go to page {item.page + 1}")
        go_action.triggered.connect(lambda _checked=False: self._navigate_index(index))
        menu.addSeparator()
        for label, action_name in (("Open note…", "note"), ("Reply…", "reply")):
            menu.addAction(label).triggered.connect(
                lambda _checked=False, a=action_name, i=item.annotation_id:
                self.comment_action.emit(a, [i]))
        status_menu = menu.addMenu("Set status")
        for status in REVIEW_STATUSES:
            action = status_menu.addAction(status)
            action.setCheckable(True)
            action.setChecked(status == item.status)
            action.triggered.connect(
                lambda _checked=False, annotation_id=item.annotation_id, new_status=status:
                self.set_status(annotation_id, new_status, notify=True))
        if item.note:
            copy_action = menu.addAction("Copy note")
            copy_action.triggered.connect(lambda _checked=False: self._copy_note(item.note))
        menu.addSeparator()
        menu.addAction("Delete\tDel").triggered.connect(
            lambda _checked=False, i=item.annotation_id: self.comment_action.emit("delete", [i]))
        menu.exec(self.table.viewport().mapToGlobal(position))

    def selected_ids(self) -> list[str]:
        ids = []
        for proxy_index in self.table.selectionModel().selectedRows():
            item = self.model.item_at(self.proxy.mapToSource(proxy_index).row())
            if item is not None:
                ids.append(item.annotation_id)
        return ids

    def _delete_selected(self) -> None:
        ids = self.selected_ids()
        if ids:
            self.comment_action.emit("delete", ids)

    @staticmethod
    def _copy_note(note: str) -> None:
        from PyQt6.QtWidgets import QApplication
        QApplication.clipboard().setText(note)
