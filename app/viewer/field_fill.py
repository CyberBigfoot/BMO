"""Fill form fields on the page: click a field and type, as in Acrobat and Foxit.

With Select or Hand, clicking a text field opens an editor over it; a check box
or radio button toggles at once; a list opens its choices. Tab and Shift+Tab
move through the fields in tab order, Enter accepts, Esc restores the
original value. Each committed field is one undoable edit.

Values go through the same path as **Fill form**: when the document has BMO
field rules (required, number/date, calculations) or the field is a radio
group, :func:`app.editor.form_automation.fill` validates and recalculates;
otherwise the field is updated in place, which keeps typing fast on large
documents.
"""
from __future__ import annotations

import fitz
from PyQt6.QtCore import QEvent, QObject, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QKeySequence, QPainter, QPen
from PyQt6.QtWidgets import QComboBox, QGraphicsProxyWidget, QLineEdit, QPlainTextEdit, QWidget

from app.editor import form_automation as engine
from app.security import permissions

TEXT = fitz.PDF_WIDGET_TYPE_TEXT
CHECKBOX = fitz.PDF_WIDGET_TYPE_CHECKBOX
RADIO = fitz.PDF_WIDGET_TYPE_RADIOBUTTON
COMBO = fitz.PDF_WIDGET_TYPE_COMBOBOX
LIST = fitz.PDF_WIDGET_TYPE_LISTBOX
SIGNATURE = fitz.PDF_WIDGET_TYPE_SIGNATURE
FILLABLE = (TEXT, CHECKBOX, RADIO, COMBO, LIST)
_READ_ONLY = 1
_MULTILINE = fitz.PDF_TX_FIELD_IS_MULTILINE
_COMBO_EDIT = 1 << 18

_FIELD_STYLE = ("background: #EAF2FF; color: #111111; border: 2px solid #2785F5;"
                " border-radius: 2px; padding: 0px 2px; selection-background-color: #9CC3F5;")


# --------------------------------------------------------------------------- #
#  Document helpers (no widgets; tested headlessly)
# --------------------------------------------------------------------------- #
def can_fill(state) -> bool:
    return bool(state and state.is_open
                and state.allows(permissions.FORM | permissions.ANNOTATE))


def field_at(page: fitz.Page, point: fitz.Point):
    """The topmost form field at *point* (unrotated page coordinates)."""
    hit = None
    for widget in page.widgets() or []:
        if fitz.Rect(widget.rect).contains(point):
            hit = widget
    return hit


def is_read_only(state, widget) -> bool:
    if widget.field_flags & _READ_ONLY:
        return True
    rule = engine.rules(state.doc).get(widget.field_name, {})
    return bool(rule.get("formula", "").strip())   # calculated by BMO


def fill_order(state) -> list[tuple[int, int]]:
    """(page, xref) of every fillable field, in tab order.

    Pages in order; on each page the annotation order, which **Tab order**
    sets. A radio group is one stop, at its first button.
    """
    stops, seen_radio = [], set()
    for page_index in range(state.page_count):
        page = state.doc[page_index]
        for widget in page.widgets() or []:
            if widget.field_type not in FILLABLE or is_read_only(state, widget):
                continue
            if widget.field_type == RADIO:
                if widget.field_name in seen_radio:
                    continue
                seen_radio.add(widget.field_name)
            stops.append((page_index, widget.xref))
    return stops


def load_field(state, page_index: int, xref: int):
    page = state.doc[page_index]
    for widget in page.widgets() or []:
        if widget.xref == xref:
            return page, widget
    return page, None


def on_state(widget) -> str:
    states = [s for s in engine.radio_options(widget) if s != "Off"]
    return states[0] if states else "Yes"


def is_on(widget) -> bool:
    return widget.field_value not in (None, False, "", "Off")


def write_value(state, page_index: int, xref: int, value) -> bool:
    """Set the field at (*page_index*, *xref*) to *value* as one undoable edit.

    *value* is text for text and list fields, ``True``/``False`` for a check
    box, and the chosen option for a radio button. Raises ``ValueError`` when a
    field rule rejects the value. Returns whether the document changed.
    """
    page, widget = load_field(state, page_index, xref)
    if widget is None:
        return False
    name, kind = widget.field_name, widget.field_type
    config = engine.rules(state.doc)
    if config or kind == RADIO:
        supplied = value if kind != CHECKBOX else bool(value)
        data = engine.fill(state.snapshot(), {name: supplied}, config=config, partial=True)
        if data == state.snapshot():
            return False
        state.begin_edit()
        state.swap_doc_bytes(data)
        state.mark_modified()
        return True
    if kind == CHECKBOX:
        wanted_state = on_state(widget)
        targets = []
        for number in range(state.page_count):
            for other in state.doc[number].widgets() or []:
                if other.field_name == name:
                    targets.append((number, other.xref, bool(value) and on_state(other) == wanted_state))
        if all(is_on(load_field(state, n, x)[1]) == v for n, x, v in targets):
            return False
        state.begin_edit()
        for number, other_xref, turn_on in targets:
            _, other = load_field(state, number, other_xref)
            other.field_value = turn_on
            other.update()
        state.mark_modified()
        return True
    text = "" if value is None else str(value)
    if str(widget.field_value or "") == text:
        return False
    state.begin_edit()
    for number in range(state.page_count):
        doc_page = state.doc[number]   # bound while its widgets are updated
        for other in doc_page.widgets() or []:
            if other.field_name == name:
                other.field_value = text
                other.update()
    state.mark_modified()
    return True


# --------------------------------------------------------------------------- #
#  Editors shown over a field
# --------------------------------------------------------------------------- #
def _owns_shortcut(event) -> bool:
    """Letters, editing keys and Tab belong to the field, not to tool shortcuts."""
    editing = (QKeySequence.StandardKey.Copy, QKeySequence.StandardKey.Cut,
               QKeySequence.StandardKey.Paste, QKeySequence.StandardKey.SelectAll,
               QKeySequence.StandardKey.Undo, QKeySequence.StandardKey.Redo)
    if Qt.Key.Key_F1 <= event.key() <= Qt.Key.Key_F35:
        return False   # F4, F5, F11… still reach the window
    plain = not event.modifiers() & (Qt.KeyboardModifier.ControlModifier
                                     | Qt.KeyboardModifier.AltModifier
                                     | Qt.KeyboardModifier.MetaModifier)
    return plain or any(event.matches(key) for key in editing)


class _Keys:
    """Shared key handling for every field editor."""
    session: "FieldSession"

    def _field_event(self, event) -> bool | None:
        if event.type() == QEvent.Type.ShortcutOverride and _owns_shortcut(event):
            event.accept()
            return True
        if event.type() == QEvent.Type.KeyPress:
            key = event.key()
            if key == Qt.Key.Key_Tab and not event.modifiers() & Qt.KeyboardModifier.ControlModifier:
                self.session.move(1)
                return True
            if key == Qt.Key.Key_Backtab:
                self.session.move(-1)
                return True
            if key == Qt.Key.Key_Escape:
                self.session.cancel()
                return True
        return None

    def _field_focus_out(self, event) -> None:
        if event.reason() not in (Qt.FocusReason.PopupFocusReason,
                                  Qt.FocusReason.ActiveWindowFocusReason):
            QTimer.singleShot(0, self.session.finish_quietly)


class _LineEditor(_Keys, QLineEdit):
    def __init__(self, session):
        super().__init__()
        self.session = session

    def event(self, event):
        handled = self._field_event(event)
        if handled is None and event.type() == QEvent.Type.KeyPress and event.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.session.finish()
            return True
        return handled if handled is not None else super().event(event)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._field_focus_out(event)


class _TextEditor(_Keys, QPlainTextEdit):
    """Multi-line text field: Enter makes a new line, Ctrl+Enter accepts."""

    def __init__(self, session):
        super().__init__()
        self.session = session
        self.setTabChangesFocus(False)

    def event(self, event):
        handled = self._field_event(event)
        if (handled is None and event.type() == QEvent.Type.KeyPress
                and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)
                and event.modifiers() & Qt.KeyboardModifier.ControlModifier):
            self.session.finish()
            return True
        return handled if handled is not None else super().event(event)

    def text(self) -> str:
        return self.toPlainText()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._field_focus_out(event)


class _ChoiceEditor(_Keys, QComboBox):
    def __init__(self, session):
        super().__init__()
        self.session = session

    def event(self, event):
        handled = self._field_event(event)
        if handled is None and event.type() == QEvent.Type.KeyPress and event.key() in (
                Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.session.finish()
            return True
        return handled if handled is not None else super().event(event)

    def text(self) -> str:
        data = self.currentData()
        return self.currentText() if data is None or self.isEditable() else str(data)

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._field_focus_out(event)


class _ToggleFocus(_Keys, QWidget):
    """A focus frame over a check box or radio button: Space toggles it."""

    def __init__(self, session):
        super().__init__()
        self.session = session
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def event(self, event):
        handled = self._field_event(event)
        if handled is None and event.type() == QEvent.Type.KeyPress and event.key() in (
                Qt.Key.Key_Space, Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.session.toggle()
            return True
        return handled if handled is not None else super().event(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(QPen(QColor("#2785F5"), 2))
        painter.drawRect(self.rect().adjusted(1, 1, -1, -1))
        painter.end()

    def focusOutEvent(self, event):
        super().focusOutEvent(event)
        self._field_focus_out(event)


# --------------------------------------------------------------------------- #
#  One field being filled on the canvas
# --------------------------------------------------------------------------- #
class FieldSession(QObject):
    """The field the person is filling. ``canvas.field_editor`` holds it."""

    def __init__(self, canvas, page_index: int, xref: int, by_click: bool = False):
        super().__init__(canvas)
        self.by_click = by_click
        self.canvas, self.state = canvas, canvas.state
        self.page_index, self.xref = page_index, xref
        self.closed = False
        _, widget = load_field(self.state, page_index, xref)
        self.name, self.kind = widget.field_name, widget.field_type
        self.rect = fitz.Rect(widget.rect)
        self.original = widget.field_value
        self.control = self._make_control(widget)
        self.control.setAccessibleName(widget.field_label or widget.field_name)
        self.control.setToolTip(widget.field_label or "")
        self.proxy = QGraphicsProxyWidget()
        self.proxy.setWidget(self.control)
        self.proxy.setZValue(32)
        canvas._scene.addItem(self.proxy)
        self.proxy.setGeometry(self.scene_rect())
        canvas.ensureVisible(self.scene_rect(), 40, 60)
        canvas.setFocus(Qt.FocusReason.OtherFocusReason)
        self.proxy.setFocus()
        self.control.setFocus(Qt.FocusReason.MouseFocusReason)

    # ------------------------------------------------------------ setup
    def _font(self, widget) -> QFont:
        size = widget.text_fontsize or min(max(self.rect.height * .62, 7), 12)
        font = QFont(widget.text_font if widget.text_font not in ("", "Helv", "helv") else "Arial")
        font.setPixelSize(max(8, round(size * self.canvas._zoom)))
        return font

    def _make_control(self, widget):
        if self.kind == TEXT:
            multiline = bool(widget.field_flags & _MULTILINE)
            control = _TextEditor(self) if multiline else _LineEditor(self)
            if multiline:
                control.setPlainText(str(widget.field_value or ""))
                control.selectAll()
            else:
                control.setText(str(widget.field_value or ""))
                control.selectAll()
                if widget.text_maxlen:
                    control.setMaxLength(widget.text_maxlen)
            control.setFont(self._font(widget))
        elif self.kind in (COMBO, LIST):
            control = _ChoiceEditor(self)
            current = str(widget.field_value or "")
            for choice in widget.choice_values or []:
                if isinstance(choice, (list, tuple)) and len(choice) == 2:
                    export, shown = str(choice[0]), str(choice[1])
                else:
                    export = shown = str(choice)
                control.addItem(shown, export)
            control.setEditable(bool(widget.field_flags & _COMBO_EDIT))
            index = control.findData(current)
            if index < 0 and control.isEditable():
                control.setEditText(current)
            else:
                control.setCurrentIndex(max(0, index))
            control.setFont(self._font(widget))
            control.activated.connect(lambda _=0: QTimer.singleShot(0, self.finish_quietly))
            if self.by_click:   # a click opens the list; Tab only focuses it
                QTimer.singleShot(0, lambda: None if self.closed else control.showPopup())
        else:
            control = _ToggleFocus(self)
        control.setStyleSheet(_FIELD_STYLE if self.kind not in (CHECKBOX, RADIO) else "")
        return control

    def scene_rect(self) -> QRectF:
        return self.canvas.pdf_rect_to_scene(self.page_index, self.rect)

    def contains(self, scene_point) -> bool:
        return not self.closed and self.scene_rect().contains(scene_point)

    # ------------------------------------------------------------ ending
    def _detach(self) -> None:
        self.closed = True
        if self.canvas.field_editor is self:
            self.canvas.field_editor = None
        scene = self.proxy.scene()
        if scene is not None:
            scene.removeItem(self.proxy)
        self.proxy.deleteLater()
        self.canvas.setFocus()

    def _value(self):
        if self.kind == TEXT:
            return self.control.text()
        if self.kind in (COMBO, LIST):
            return self.control.text()
        return None

    def _commit(self, value) -> bool:
        """Write *value*; on a rule error, explain and return False."""
        try:
            write_value(self.state, self.page_index, self.xref, value)
            return True
        except ValueError as exc:   # the rule's message names the field
            self.canvas.operation_failed.emit(str(exc))
            return False

    def finish(self, deferred: bool = False) -> bool:
        """Accept the typed value. False keeps the field open (a rule rejected it)."""
        if self.closed:
            return True
        value = self._value()
        if self.kind in (CHECKBOX, RADIO):
            self._detach()
            return True
        if deferred:
            # The scene is about to be rebuilt (zoom, resize): leave it now,
            # write once the current layout pass is done.
            self._detach()
            QTimer.singleShot(0, lambda: self._commit(value))
            return True
        if str(value) == str(self.original or ""):
            self._detach()
            return True
        page_index, xref = self.page_index, self.xref
        self._detach()
        if not self._commit(value):
            # Reopen with what was typed so it can be corrected.
            session = self.canvas.open_field(page_index, xref)
            if session is not None:
                if isinstance(session.control, _TextEditor):
                    session.control.setPlainText(str(value))
                elif isinstance(session.control, _LineEditor):
                    session.control.setText(str(value))
            return False
        return True

    def finish_quietly(self) -> None:
        if not self.closed:
            self.finish()

    def cancel(self) -> None:
        if not self.closed:
            self._detach()

    def discard(self) -> None:
        self.cancel()

    def toggle(self) -> None:
        """Space on a check box or radio button."""
        page_index, xref = self.page_index, self.xref
        _, widget = load_field(self.state, page_index, xref)
        if widget is None:
            return
        position = self._stop_index()
        self._detach()
        toggle_field(self.state, page_index, xref, self.canvas)
        stops = fill_order(self.state)
        if position is not None and position < len(stops):
            self.canvas.open_field(*stops[position])

    def _stop_index(self):
        stops = fill_order(self.state)
        for i, (page_index, xref) in enumerate(stops):
            if page_index == self.page_index and (xref == self.xref or self._same_radio(page_index, xref)):
                return i
        return None

    def _same_radio(self, page_index, xref) -> bool:
        if self.kind != RADIO:
            return False
        _, widget = load_field(self.state, page_index, xref)
        return widget is not None and widget.field_name == self.name

    def move(self, step: int) -> None:
        """Tab / Shift+Tab: accept this field and open the next one."""
        position = self._stop_index()
        if not self.finish():
            return
        stops = fill_order(self.state)
        if not stops:
            return
        position = 0 if position is None else (position + step) % len(stops)
        self.canvas.open_field(*stops[position])


def toggle_field(state, page_index: int, xref: int, canvas=None) -> bool:
    """Click on a check box or radio button: tick it, or choose that option."""
    _, widget = load_field(state, page_index, xref)
    if widget is None:
        return False
    try:
        if widget.field_type == CHECKBOX:
            return write_value(state, page_index, xref, not is_on(widget))
        return write_value(state, page_index, xref, on_state(widget))
    except ValueError as exc:
        if canvas is not None:
            canvas.operation_failed.emit(str(exc))
        return False
