"""Text formatting in the existing right-hand inspector."""
from PyQt6.QtCore import QEvent, QSize, Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QBoxLayout, QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QHBoxLayout,
                             QLabel, QPushButton, QSizePolicy, QToolButton, QVBoxLayout, QWidget)

from app.editor import fonts
from app.ui import icons
from app.ui.widgets import ColorButton


_SCAN = ("This is text in a scan. Your words replace the printed ones in a matching font. To remove "
         "confidential information, use Mark redactions on the Protect tab.")
_SEARCHABLE = "These are the hidden words used for search and copy. The picture on the page stays as it is."


def _tool(icon, tip, checkable=True):
    button = QToolButton()
    button.setObjectName("FormatButton")
    icons.themed(button.setIcon, icon, 18, "text")
    button.setIconSize(QSize(18, 18))
    button.setCheckable(checkable)
    button.setToolTip(tip)
    button.setAccessibleName(tip.split(" (")[0])
    # Formatting must not take the caret out of the text.
    button.setFocusPolicy(Qt.FocusPolicy.TabFocus)
    return button


class TextEditPanel(QWidget):
    def __init__(self, session):
        super().__init__()
        self.session = session
        self._loading = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(12)
        hint = QLabel("Type on the page. Formatting changes the selected words, or all of this text if nothing is selected.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self._hint, self._rows = hint, []

        self.searchable = QCheckBox("Searchable text only")
        self.searchable.setToolTip("Leave the picture as it is and fix only the words used for search and copy.")
        self.searchable.setVisible(session.on_scan)
        self.scan_note = QLabel()
        self.scan_note.setObjectName("Muted")
        self.scan_note.setWordWrap(True)
        self.scan_note.setText(_SCAN if not session.searchable_only else _SEARCHABLE)
        self.scan_note.setVisible(session.source.invisible)
        layout.addWidget(self.scan_note)
        layout.addWidget(self.searchable)

        self.font = QComboBox()
        self.font.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.font.setMinimumContentsLength(8)
        self.font.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        for label, key in (("Original font", "original"), ("Helvetica", "helv"),
                           ("Times", "tiro"), ("Courier", "cour")):
            self.font.addItem(label, key)
        for family in fonts.available_families():
            self.font.addItem(family, family)
        self.font.setMaxVisibleItems(14)
        self.font.setAccessibleName("Font")
        self.size = self._spin("Font size", 1, 300, session.size)
        self.size.setDecimals(1)
        self.size.setSuffix(" pt")
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.font, 3)
        row.addWidget(self.size, 2)
        layout.addLayout(row)
        self._rows.append(row)

        row = QHBoxLayout()
        row.setSpacing(4)
        self.bold = _tool("bold", "Bold (Ctrl+B)")
        self.italic = _tool("italic", "Italic (Ctrl+I)")
        row.addWidget(self.bold)
        row.addWidget(self.italic)
        row.addSpacing(8)
        self.align_group = QButtonGroup(self)
        self.align = {}
        for key, label in (("left", "Align left"), ("center", "Center"), ("right", "Align right"),
                           ("justify", "Justify")):
            button = _tool("align_" + key, label)
            self.align[key] = button
            self.align_group.addButton(button)
            row.addWidget(button)
        row.addStretch(1)
        layout.addLayout(row)
        self.color = ColorButton(QColor(session.block.color))
        self.color.setAccessibleName("Text color")
        self.color.setToolTip("Text color")
        self.color.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        layout.addWidget(self.color)

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setAccessibleName("Text edit status")
        self.status.hide()
        layout.addWidget(self.status)
        self.shrink = QPushButton("Shrink text to fit")
        self.shrink.clicked.connect(session.shrink_to_fit)
        self.shrink.hide()
        layout.addWidget(self.shrink)

        actions = QHBoxLayout()
        done = QPushButton("Done")
        done.setObjectName("Primary")
        done.setToolTip("Finish editing (Ctrl+Enter, or click elsewhere on the page)")
        done.clicked.connect(session.finish)
        cancel = QPushButton("Cancel")
        cancel.setToolTip("Put this text back the way it was (Esc)")
        cancel.clicked.connect(session.cancel)
        actions.addWidget(done, 1)
        actions.addWidget(cancel, 1)
        layout.addLayout(actions)
        self._rows.append(actions)

        self.more = QToolButton()
        self.more.setText("More options")
        self.more.setCheckable(True)
        self.more.setArrowType(Qt.ArrowType.RightArrow)
        self.more.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.more.setAutoRaise(True)
        layout.addWidget(self.more)
        self.details = QWidget()
        geometry = QFormLayout(self.details)
        geometry.setContentsMargins(0, 0, 0, 0)
        geometry.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapAllRows)
        geometry.setVerticalSpacing(8)
        self.spacing = self._spin("Line spacing", .5, 3, session.spacing_value)
        self.spacing.setSingleStep(.05)
        geometry.addRow("Line spacing", self.spacing)
        r = session.rect
        self.geometry_inputs = []
        for name, value in zip(("Left", "Top", "Width", "Height"), (r.x0, r.y0, r.width, r.height)):
            spin = self._spin(name + " (pt)", 0 if name in ("Left", "Top") else 1, 20000, value)
            self.geometry_inputs.append(spin)
            geometry.addRow(name + " (pt)", spin)
        self.details.hide()
        layout.addWidget(self.details)
        layout.addStretch(1)
        self.more.toggled.connect(self._show_details)

        self.font.currentIndexChanged.connect(lambda _: self._apply(family=self.font.currentData()))
        self.size.valueChanged.connect(lambda value: self._apply(size=value))
        self.bold.clicked.connect(lambda on: self._apply(bold=on))
        self.italic.clicked.connect(lambda on: self._apply(italic=on))
        self.color.color_changed.connect(lambda c: self._apply(color=c.rgb() & 0xFFFFFF))
        for key, button in self.align.items():
            button.clicked.connect(lambda _, k=key: self._set_align(k))
        self.spacing.valueChanged.connect(self._set_spacing)
        for spin in self.geometry_inputs:
            spin.valueChanged.connect(self._set_box)
        self.searchable.toggled.connect(self._set_searchable)
        self._loading = False
        self.sync()

    # -------------------------------------------------------------- layout
    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._arrange()

    def showEvent(self, event):
        super().showEvent(event)
        self._arrange()

    def _arrange(self):
        """Stack side-by-side controls when the interface text is large."""
        if not hasattr(self, "_rows"):
            return
        self._hint.ensurePolished()
        large = self._hint.fontMetrics().height() >= 27
        for row in self._rows:
            row.setDirection(QBoxLayout.Direction.TopToBottom if large else QBoxLayout.Direction.LeftToRight)

    @staticmethod
    def _spin(name, low, high, value):
        spin = QDoubleSpinBox()
        spin.setRange(low, high)
        spin.setDecimals(2)
        spin.setValue(value)
        spin.setAccessibleName(name)
        spin.setKeyboardTracking(False)
        return spin

    # ------------------------------------------------------------- changes
    def _apply(self, **changes):
        if not self._loading:
            self.session.apply_format(**changes)
            if "size" in changes:
                self.size.setFocus()

    def _set_align(self, key):
        if not self._loading:
            self.session.set_align(key)

    def _set_spacing(self, value):
        if not self._loading:
            self.session.set_spacing(value)

    def _set_box(self, *_):
        if not self._loading:
            x, y, width, height = [spin.value() for spin in self.geometry_inputs]
            self.session.set_box((x, y, x + width, y + height))

    def _set_searchable(self, on):
        if not self._loading:
            self.session.set_searchable_only(on)

    def _show_details(self, on):
        self.details.setVisible(on)
        self.more.setArrowType(Qt.ArrowType.DownArrow if on else Qt.ArrowType.RightArrow)

    # -------------------------------------------------------------- display
    def sync(self):
        """Show the format of the text at the caret."""
        session = self.session
        if session.closed:
            return
        self._loading = True
        try:
            style = session.current_style()
            bold, italic = session.looks(style)
            index = self.font.findData(style.family)
            self.font.setCurrentIndex(max(0, index))
            if not self.size.hasFocus():
                self.size.setValue(style.size)
            self.bold.setChecked(bold)
            self.italic.setChecked(italic)
            self.color.set_color(QColor(style.color))
            self.align[session.align or session.block.align].setChecked(True)
            self.searchable.setChecked(session.searchable_only)
            self.font.setToolTip("Keep " + style.font.split("+")[-1] if style.family == "original" else "")
            scan = not session.searchable_only
            self.scan_note.setText(_SCAN if scan else _SEARCHABLE)
            for widget in (self.font, self.size, self.bold, self.italic, self.color, *self.align.values()):
                widget.setEnabled(scan)
        finally:
            self._loading = False

    def set_rect(self, rect):
        self._loading = True
        for spin, value in zip(self.geometry_inputs, (rect.x0, rect.y0, rect.width, rect.height)):
            spin.setValue(value)
        self._loading = False

    def reset_box(self):
        self.set_rect(self.session.rect)

    def set_status(self, text, error=False, shrink=False):
        self.status.setText(text)
        self.status.setVisible(bool(text))
        self.status.setStyleSheet("color: #D95757;" if error else "")
        self.shrink.setVisible(shrink)
