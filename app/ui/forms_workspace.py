"""Reusable, local-first form-field workspace.

The workspace deliberately owns only inspection and user intent.  It reads an
open :class:`~app.state.document_state.DocumentState` and presents its AcroForm
widgets in a compact field list plus a read-only property inspector.  It does
not mutate a PDF, decide how fields should be aligned, or persist templates;
the host remains responsible for those policies.

Typical host wiring::

    forms = FormsWorkspace()
    forms.set_document_state(active_state)
    forms.navigate_requested.connect(show_field_on_canvas)
    forms.alignment_requested.connect(apply_field_alignment)
    forms.duplicate_requested.connect(duplicate_fields)
    forms.template_requested.connect(show_form_template_picker)

``navigate_requested`` receives a zero-based page number and a ``fitz.Rect``.
The three editing signals receive a snapshot list of :class:`FormFieldRecord`
objects, so an integration can resolve current widgets on demand without the
workspace holding stale PyMuPDF widget references.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

import fitz
from PyQt6.QtCore import (
    QAbstractTableModel,
    QItemSelectionModel,
    QModelIndex,
    QObject,
    QSortFilterProxyModel,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import QAction, QKeySequence, QShortcut
from PyQt6.QtWidgets import (
    QAbstractItemView,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QSplitter,
    QStackedWidget,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.state.document_state import DocumentState


_REQUIRED_FLAG = int(getattr(fitz, "PDF_FIELD_IS_REQUIRED", 2))
_READ_ONLY_FLAG = int(getattr(fitz, "PDF_FIELD_IS_READ_ONLY", 1))
_SORT_ROLE = int(Qt.ItemDataRole.UserRole) + 1
_RECORD_ROLE = int(Qt.ItemDataRole.UserRole)

_FIELD_TYPE_NAMES = {
    int(getattr(fitz, "PDF_WIDGET_TYPE_BUTTON", -1)): "Button",
    int(getattr(fitz, "PDF_WIDGET_TYPE_CHECKBOX", -1)): "Checkbox",
    int(getattr(fitz, "PDF_WIDGET_TYPE_COMBOBOX", -1)): "Dropdown",
    int(getattr(fitz, "PDF_WIDGET_TYPE_LISTBOX", -1)): "List box",
    int(getattr(fitz, "PDF_WIDGET_TYPE_RADIOBUTTON", -1)): "Radio button",
    int(getattr(fitz, "PDF_WIDGET_TYPE_SIGNATURE", -1)): "Signature",
    int(getattr(fitz, "PDF_WIDGET_TYPE_TEXT", -1)): "Text",
}

_COLUMNS = ("page", "field_type", "name", "value", "required")
_HEADERS = ("Page", "Type", "Name", "Value", "Required")
_PROPERTY_ORDER = (
    "Name",
    "Type",
    "Page",
    "Value",
    "Required",
    "Read-only",
    "Label",
    "Options",
    "Bounds",
)


def _display_value(value: Any) -> str:
    """Turn PyMuPDF's heterogeneous widget value into a compact UI value."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value)


def _field_type(widget: Any) -> str:
    """Return a stable, readable type name across PyMuPDF releases."""
    try:
        type_code = int(getattr(widget, "field_type", -1))
    except (TypeError, ValueError):
        type_code = -1
    if type_code in _FIELD_TYPE_NAMES:
        return _FIELD_TYPE_NAMES[type_code]

    # ``field_type_string`` is exposed by current PyMuPDF releases and makes a
    # useful fallback for newer widget kinds that BMO has not named yet.
    value = str(getattr(widget, "field_type_string", "") or "").strip()
    return value.title() if value else "Other"


def _widget_id(page: int, widget: Any, ordinal: int) -> tuple[str, int | None]:
    """Return a per-document stable-ish ID without retaining a widget handle."""
    try:
        xref = int(getattr(widget, "xref", 0) or 0)
    except (TypeError, ValueError):
        xref = 0
    if xref > 0:
        return f"p{page + 1}:x{xref}", xref

    # The fallback is intentionally descriptive.  A host that persists an
    # operation should resolve the field again before editing it, because
    # unnamed widgets and xref-less test doubles are not durable identifiers.
    name = str(getattr(widget, "field_name", "") or "").strip() or "unnamed"
    return f"p{page + 1}:{name}:{ordinal}", None


@dataclass(frozen=True)
class FormFieldRecord:
    """A detached snapshot of one AcroForm widget suitable for UI signals."""

    field_id: str
    page: int
    name: str
    field_type: str
    value: Any
    required: bool
    rect: fitz.Rect
    label: str = ""
    read_only: bool = False
    options: tuple[str, ...] = ()
    widget_xref: int | None = None

    @property
    def page_label(self) -> str:
        """Human-facing, one-based page label."""
        return str(self.page + 1)

    @property
    def value_text(self) -> str:
        return _display_value(self.value)

    @property
    def required_hint(self) -> str:
        return "Required" if self.required else "Optional"

    def properties(self) -> dict[str, str]:
        """Return the basic inspector representation in display order."""
        rect = self.rect
        bounds = f"{rect.x0:.1f}, {rect.y0:.1f} — {rect.width:.1f} × {rect.height:.1f} pt"
        return {
            "Name": self.name or "(unnamed)",
            "Type": self.field_type,
            "Page": self.page_label,
            "Value": self.value_text or "—",
            "Required": self.required_hint,
            "Read-only": "Yes" if self.read_only else "No",
            "Label": self.label or "—",
            "Options": ", ".join(self.options) if self.options else "—",
            "Bounds": bounds,
        }

    # A conventional alias makes the representation pleasant for non-Qt
    # callers and keeps it future-compatible with a dedicated inspector model.
    as_properties = properties


def inspect_form_fields(state: DocumentState | None) -> list[FormFieldRecord]:
    """Inspect AcroForm widgets from an open ``DocumentState`` safely.

    The function is deliberately read-only and returns an empty list for no
    state, a closed state, malformed PDFs, or individual widgets PyMuPDF
    cannot inspect.  This keeps the workspace useful with older PDFs and
    PyMuPDF versions without changing existing form fill/designer behavior.
    """
    doc = getattr(state, "doc", None)
    if doc is None:
        return []
    try:
        page_count = int(doc.page_count)
    except (AttributeError, RuntimeError, ValueError):
        return []

    records: list[FormFieldRecord] = []
    for page_number in range(max(0, page_count)):
        try:
            widgets = doc[page_number].widgets() or []
        except Exception:
            # A single damaged page should not hide fields on other pages.
            continue
        for ordinal, widget in enumerate(widgets):
            try:
                flags = int(getattr(widget, "field_flags", 0) or 0)
                raw_options = getattr(widget, "choice_values", None) or []
                options = tuple(str(option) for option in raw_options)
                rect = fitz.Rect(getattr(widget, "rect", fitz.Rect()))
                field_id, xref = _widget_id(page_number, widget, ordinal)
                records.append(FormFieldRecord(
                    field_id=field_id,
                    page=page_number,
                    name=str(getattr(widget, "field_name", "") or ""),
                    field_type=_field_type(widget),
                    value=getattr(widget, "field_value", ""),
                    required=bool(flags & _REQUIRED_FLAG),
                    rect=rect,
                    label=str(getattr(widget, "field_label", "") or ""),
                    read_only=bool(flags & _READ_ONLY_FLAG),
                    options=options,
                    widget_xref=xref,
                ))
            except Exception:
                # Widget access can fail for unusual or partially corrupt form
                # dictionaries.  Keep the list responsive and inspect the rest.
                continue
    return records


class FormFieldsModel(QAbstractTableModel):
    """Read-only table model for detached :class:`FormFieldRecord` values."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._records: list[FormFieldRecord] = []

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(self._records)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:  # noqa: N802
        return 0 if parent.isValid() else len(_COLUMNS)

    def data(self, index: QModelIndex, role: int = int(Qt.ItemDataRole.DisplayRole)) -> Any:
        if (not index.isValid() or not 0 <= index.row() < len(self._records)
                or not 0 <= index.column() < len(_COLUMNS)):
            return None
        record = self._records[index.row()]
        column = _COLUMNS[index.column()]
        values: dict[str, Any] = {
            "page": record.page_label,
            "field_type": record.field_type,
            "name": record.name or "(unnamed)",
            "value": record.value_text,
            "required": record.required_hint,
        }
        sort_values: dict[str, Any] = {
            "page": record.page,
            "field_type": record.field_type.casefold(),
            "name": (record.name or "").casefold(),
            "value": record.value_text.casefold(),
            "required": record.required,
        }
        if role == int(Qt.ItemDataRole.DisplayRole):
            return values[column]
        if role == int(Qt.ItemDataRole.ToolTipRole):
            return "\n".join(f"{key}: {value}" for key, value in record.properties().items())
        if role == _RECORD_ROLE:
            return record
        if role == _SORT_ROLE:
            return sort_values[column]
        if role == int(Qt.ItemDataRole.TextAlignmentRole) and column == "page":
            return int(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return None

    def headerData(self, section: int, orientation: Qt.Orientation,
                   role: int = int(Qt.ItemDataRole.DisplayRole)) -> Any:  # noqa: N802
        if orientation == Qt.Orientation.Horizontal and role == int(Qt.ItemDataRole.DisplayRole):
            return _HEADERS[section] if 0 <= section < len(_HEADERS) else None
        return super().headerData(section, orientation, role)

    def flags(self, index: QModelIndex) -> Qt.ItemFlag:
        if not index.isValid():
            return Qt.ItemFlag.NoItemFlags
        return Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable

    def set_records(self, records: Iterable[FormFieldRecord]) -> None:
        self.beginResetModel()
        self._records = list(records)
        self.endResetModel()

    def records(self) -> list[FormFieldRecord]:
        return list(self._records)

    def record_at(self, row: int) -> FormFieldRecord | None:
        return self._records[row] if 0 <= row < len(self._records) else None

    def row_for_id(self, field_id: str) -> int:
        for row, record in enumerate(self._records):
            if record.field_id == field_id:
                return row
        return -1


class FormFieldFilterProxyModel(QSortFilterProxyModel):
    """Small local search layer over :class:`FormFieldsModel`."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._search = ""
        self.setSortRole(_SORT_ROLE)

    def set_search(self, text: str) -> None:
        normalized = str(text or "").strip().casefold()
        if normalized == self._search:
            return
        self._search = normalized
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:  # noqa: N802
        if not self._search:
            return True
        model = self.sourceModel()
        record = model.record_at(source_row) if isinstance(model, FormFieldsModel) else None
        if record is None:
            return False
        searchable = " ".join((
            record.page_label,
            record.field_type,
            record.name,
            record.value_text,
            record.required_hint,
            record.label,
            " ".join(record.options),
        )).casefold()
        return self._search in searchable


class FormPropertiesPanel(QFrame):
    """Read-only inspector for the selected form-field snapshot."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FormPropertiesPanel")
        self._field: FormFieldRecord | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(8)

        title = QLabel("Properties")
        title.setObjectName("SectionHeader")
        root.addWidget(title)

        self._empty = QLabel("Select a field to inspect its properties.")
        self._empty.setObjectName("Muted")
        self._empty.setWordWrap(True)
        root.addWidget(self._empty)

        self._form = QFormLayout()
        self._form.setContentsMargins(0, 0, 0, 0)
        self._form.setSpacing(6)
        self._form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.AllNonFixedFieldsGrow)
        self._values: dict[str, QLabel] = {}
        for name in _PROPERTY_ORDER:
            name_label = QLabel(name)
            name_label.setObjectName("Muted")
            value_label = QLabel("—")
            value_label.setWordWrap(True)
            value_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            self._form.addRow(name_label, value_label)
            self._values[name] = value_label
        root.addLayout(self._form)
        root.addStretch(1)
        self._set_visible(False)

    @property
    def field(self) -> FormFieldRecord | None:
        return self._field

    def properties(self) -> dict[str, str]:
        """Return the current detached properties, useful to non-visual hosts."""
        return self._field.properties() if self._field is not None else {}

    def set_field(self, field: FormFieldRecord | None) -> None:
        self._field = field
        self._set_visible(field is not None)
        values = field.properties() if field is not None else {}
        for name, label in self._values.items():
            label.setText(values.get(name, "—"))

    def _set_visible(self, visible: bool) -> None:
        self._empty.setVisible(not visible)
        for label in self._values.values():
            label.setVisible(visible)
        for row in range(self._form.rowCount()):
            item = self._form.itemAt(row, QFormLayout.ItemRole.LabelRole)
            if item is not None and item.widget() is not None:
                item.widget().setVisible(visible)


class FormsWorkspace(QFrame):
    """A local form-field list and inspector with host-owned edit intents.

    Public integration API:

    * :meth:`set_document_state` / :meth:`refresh` attach and inspect the
      active document.  ``DocumentState.changed`` refreshes it automatically.
    * :meth:`select_field`, :meth:`select_fields`, :meth:`selected_fields`, and
      :meth:`current_field` expose selection without exposing Qt indexes.
    * :meth:`request_alignment`, :meth:`request_duplicate`, and
      :meth:`request_template` emit intent signals but never mutate the PDF.

    Signals:

    * ``selection_changed(records)`` when the selected rows change.
    * ``field_selected(record)`` when the current field changes.
    * ``navigate_requested(page, rect)`` on double click or Enter.
    * ``alignment_requested(operation, records)`` for a two-or-more selection.
    * ``duplicate_requested(records)`` and ``template_requested(records)``.
    """

    selection_changed = pyqtSignal(object)
    field_selected = pyqtSignal(object)
    navigate_requested = pyqtSignal(int, object)
    alignment_requested = pyqtSignal(str, object)
    duplicate_requested = pyqtSignal(object)
    template_requested = pyqtSignal(object)

    def __init__(self, state: DocumentState | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("FormsWorkspace")
        self._state: DocumentState | None = None

        self.model = FormFieldsModel(self)
        self.proxy = FormFieldFilterProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self._build_ui()
        self._connect_model_signals()
        self.set_document_state(state)

    # -------------------------------------------------------------- document
    @property
    def document_state(self) -> DocumentState | None:
        return self._state

    def set_document_state(self, state: DocumentState | None) -> None:
        """Attach an active state and refresh without changing that document."""
        if state is self._state:
            self.refresh()
            return
        if self._state is not None:
            try:
                self._state.changed.disconnect(self.refresh)
            except (TypeError, RuntimeError):
                pass
        self._state = state
        if self._state is not None:
            self._state.changed.connect(self.refresh)
        self.refresh()

    # A concise alias reads naturally in tab-change handlers.
    set_state = set_document_state

    def refresh(self) -> None:
        """Re-inspect the current document while preserving visible selection."""
        selected_ids = [field.field_id for field in self.selected_fields()]
        self.model.set_records(inspect_form_fields(self._state))
        self._refresh_summary()
        if selected_ids:
            self.select_fields(selected_ids)
        else:
            self._update_selection_context()

    def field_records(self) -> list[FormFieldRecord]:
        """Return all currently inspected records, before the text filter."""
        return self.model.records()

    # ------------------------------------------------------------- selection
    def selected_fields(self) -> list[FormFieldRecord]:
        selection = self.table.selectionModel()
        if selection is None:
            return []
        fields: list[FormFieldRecord] = []
        for index in selection.selectedRows():
            source_index = self.proxy.mapToSource(index)
            record = self.model.record_at(source_index.row())
            if record is not None:
                fields.append(record)
        return fields

    def current_field(self) -> FormFieldRecord | None:
        index = self.table.currentIndex()
        if not index.isValid():
            return None
        source_index = self.proxy.mapToSource(index)
        return self.model.record_at(source_index.row())

    def select_field(self, field_id: str, *, navigate: bool = False) -> bool:
        """Select one record by stable field ID; optionally emit navigation."""
        return self.select_fields([field_id], navigate=navigate)

    def select_fields(self, field_ids: Iterable[str], *, navigate: bool = False) -> bool:
        """Select records by ID in the visible proxy order.

        Filtered-out IDs are skipped, which makes callers free to preserve a
        selection across a temporary search filter.  ``True`` means at least
        one field could be selected.
        """
        requested = {str(field_id) for field_id in field_ids}
        selection = self.table.selectionModel()
        if selection is None:
            return False
        selection.clearSelection()
        first: QModelIndex | None = None
        for source_row, record in enumerate(self.model.records()):
            if record.field_id not in requested:
                continue
            source_index = self.model.index(source_row, 0)
            proxy_index = self.proxy.mapFromSource(source_index)
            if not proxy_index.isValid():
                continue
            flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
            selection.select(proxy_index, flags)
            if first is None:
                first = proxy_index
        if first is None:
            self._update_selection_context()
            return False
        # ``QTableView.setCurrentIndex`` can replace an extended selection.
        # Set only the current index through its selection model so alignment
        # intent retains every selected field.
        selection.setCurrentIndex(first, QItemSelectionModel.SelectionFlag.NoUpdate)
        self.table.scrollTo(first, QAbstractItemView.ScrollHint.PositionAtCenter)
        self._update_selection_context()
        if navigate:
            self.activate_current()
        return True

    def activate_current(self) -> bool:
        """Emit a canvas-navigation request for the current record."""
        record = self.current_field()
        if record is None:
            return False
        self.navigate_requested.emit(record.page, fitz.Rect(record.rect))
        return True

    # --------------------------------------------------------------- intents
    def request_alignment(self, operation: str) -> bool:
        """Emit an alignment intent for at least two selected fields."""
        operation = str(operation or "").strip().lower()
        if operation not in {"left", "center", "right", "top", "middle", "bottom"}:
            raise ValueError(f"Unsupported alignment operation: {operation!r}")
        fields = self.selected_fields()
        if len(fields) < 2:
            return False
        self.alignment_requested.emit(operation, list(fields))
        return True

    def request_duplicate(self) -> bool:
        """Emit a duplicate intent for the selected field snapshots."""
        fields = self.selected_fields()
        if not fields:
            return False
        self.duplicate_requested.emit(list(fields))
        return True

    def request_template(self) -> None:
        """Open host-owned local template flow with the current selection."""
        self.template_requested.emit(list(self.selected_fields()))

    # ------------------------------------------------------------ UI wiring
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        title = QLabel("Form fields")
        title.setObjectName("SectionHeader")
        header.addWidget(title)
        self._count = QLabel("0 fields")
        self._count.setObjectName("Muted")
        header.addWidget(self._count)
        header.addStretch(1)
        local = QLabel("Local only")
        local.setObjectName("Muted")
        local.setToolTip("Field inspection and template choices stay on this device.")
        header.addWidget(local)
        root.addLayout(header)

        tools = QHBoxLayout()
        tools.setSpacing(6)
        self.search = QLineEdit()
        self.search.setObjectName("FormsSearch")
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Search fields")
        self.search.setToolTip("Search field name, type, value, label, or required state")
        self.search.setAccessibleName("Search form fields")
        self.search.textChanged.connect(self.proxy.set_search)
        tools.addWidget(self.search, 1)

        self.align_button = QToolButton()
        self.align_button.setObjectName("FormsAction")
        self.align_button.setText("Align")
        self.align_button.setToolTip("Request alignment for selected fields")
        self.align_button.setAccessibleName("Align selected fields")
        self.align_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(self.align_button)
        for label, operation in (
            ("Left edges", "left"), ("Horizontal centres", "center"),
            ("Right edges", "right"), ("Top edges", "top"),
            ("Vertical centres", "middle"), ("Bottom edges", "bottom"),
        ):
            action = QAction(label, menu)
            action.triggered.connect(
                lambda _checked=False, value=operation: self.request_alignment(value))
            menu.addAction(action)
        self.align_button.setMenu(menu)
        tools.addWidget(self.align_button)

        self.duplicate_button = QToolButton()
        self.duplicate_button.setObjectName("FormsAction")
        self.duplicate_button.setText("Duplicate")
        self.duplicate_button.setToolTip("Request a duplicate of selected fields")
        self.duplicate_button.setAccessibleName("Duplicate selected fields")
        self.duplicate_button.clicked.connect(self.request_duplicate)
        tools.addWidget(self.duplicate_button)

        self.template_button = QToolButton()
        self.template_button.setObjectName("FormsAction")
        self.template_button.setText("Templates")
        self.template_button.setToolTip("Choose or save a local form template")
        self.template_button.setAccessibleName("Form templates")
        self.template_button.clicked.connect(self.request_template)
        tools.addWidget(self.template_button)
        root.addLayout(tools)

        self.table = QTableView()
        self.table.setObjectName("FormFieldsTable")
        self.table.setModel(self.proxy)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.SortOrder.AscendingOrder)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        self.table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setColumnWidth(2, 150)
        self.table.doubleClicked.connect(lambda _index: self.activate_current())
        self.table.setStyleSheet(
            "QTableView#FormFieldsTable { border: 1px solid palette(mid); border-radius: 5px; }"
            "QTableView#FormFieldsTable:focus { border: 2px solid palette(highlight); }"
            "QTableView#FormFieldsTable::item { padding: 4px 6px; }"
            "QLineEdit#FormsSearch:focus, QToolButton#FormsAction:focus "
            "{ border: 2px solid palette(highlight); }"
        )

        self._empty = QLabel("No form fields in this document.")
        self._empty.setObjectName("Muted")
        self._empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._stack = QStackedWidget()
        self._stack.addWidget(self.table)
        self._stack.addWidget(self._empty)

        self.properties_panel = FormPropertiesPanel()
        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setObjectName("FormsWorkspaceSplitter")
        splitter.addWidget(self._stack)
        splitter.addWidget(self.properties_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([540, 250])
        root.addWidget(splitter, 1)

        self._go_shortcut = QShortcut(QKeySequence("Return"), self.table)
        self._go_shortcut.activated.connect(self.activate_current)
        self._enter_shortcut = QShortcut(QKeySequence("Enter"), self.table)
        self._enter_shortcut.activated.connect(self.activate_current)

    def _connect_model_signals(self) -> None:
        selection = self.table.selectionModel()
        if selection is not None:
            selection.selectionChanged.connect(lambda *_args: self._update_selection_context())
            selection.currentChanged.connect(lambda *_args: self._update_selection_context())
        for signal in (self.proxy.modelReset, self.proxy.rowsInserted, self.proxy.rowsRemoved,
                       self.proxy.layoutChanged):
            signal.connect(lambda *_args: self._refresh_summary())

    def _update_selection_context(self) -> None:
        current = self.current_field()
        self.properties_panel.set_field(current)
        selected = self.selected_fields()
        count = len(selected)
        self.align_button.setEnabled(count >= 2)
        self.duplicate_button.setEnabled(count >= 1)
        self.selection_changed.emit(list(selected))
        if current is not None:
            self.field_selected.emit(current)

    def _refresh_summary(self) -> None:
        total = self.model.rowCount()
        visible = self.proxy.rowCount()
        if visible == total:
            self._count.setText(f"{total} field{'s' if total != 1 else ''}")
        else:
            self._count.setText(f"{visible} of {total} field{'s' if total != 1 else ''}")
        if visible:
            self._stack.setCurrentWidget(self.table)
        else:
            self._empty.setText(
                "No form fields in this document."
                if total == 0 else "No fields match the current search."
            )
            self._stack.setCurrentWidget(self._empty)


# Both names are intentionally available: ``FormsWorkspace`` reads well for a
# full side panel, while ``FormWorkspace`` preserves a natural singular import
# for integrations that treat it as the current document's workspace.
FormWorkspace = FormsWorkspace


__all__ = [
    "FormFieldFilterProxyModel",
    "FormFieldRecord",
    "FormFieldsModel",
    "FormPropertiesPanel",
    "FormWorkspace",
    "FormsWorkspace",
    "inspect_form_fields",
]
