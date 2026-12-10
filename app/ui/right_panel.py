"""Contextual right-hand panel — shows controls for the active tool.

Annotation tools get color/width/opacity controls plus quick-color swatches;
the redaction and crop tools get their apply/reset actions. The panel writes
directly onto the active canvas and calls back into the main window for the
multi-step tool actions.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, QEvent, QTimer
from PyQt6.QtGui import QColor
import fitz
from PyQt6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QFormLayout,
    QScrollArea,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
    QGridLayout, QToolButton,
)

from app.ui.widgets import ColorButton
from app.ui import icons
from app.viewer.pdf_canvas import Tool
from app.state import tool_presets
from app.ui import messages

_SWATCHES = ["#F2D544", "#78C99A", "#4A90D9", "#E05A5A", "#F5A623", "#1A1F2E", "#FFFFFF"]

_ANNOTATION_TOOLS = {
    Tool.HIGHLIGHT, Tool.UNDERLINE, Tool.STRIKE, Tool.PEN, Tool.RECT,
    Tool.ELLIPSE, Tool.LINE, Tool.ARROW, Tool.NOTE, Tool.TEXTBOX, Tool.STAMP,
    Tool.SQUIGGLY, Tool.AREA_HIGHLIGHT, Tool.INSERT_TEXT, Tool.REPLACE_TEXT, Tool.CALLOUT,
    Tool.CLOUD, Tool.POLYGON, Tool.POLYLINE, Tool.ATTACH_FILE,
}
#: Tools without a line width (text markup, notes, stamps, text boxes).
_NO_WIDTH_TOOLS = {
    Tool.HIGHLIGHT, Tool.UNDERLINE, Tool.STRIKE, Tool.NOTE, Tool.TEXTBOX, Tool.STAMP,
    Tool.SQUIGGLY, Tool.AREA_HIGHLIGHT, Tool.INSERT_TEXT, Tool.REPLACE_TEXT, Tool.CALLOUT,
    Tool.ATTACH_FILE,
}

_TITLES = {
    Tool.SELECT: "Select", Tool.HAND: "Pan", Tool.HIGHLIGHT: "Highlight",
    Tool.UNDERLINE: "Underline", Tool.STRIKE: "Strikethrough", Tool.PEN: "Pen",
    Tool.RECT: "Rectangle", Tool.ELLIPSE: "Ellipse", Tool.LINE: "Line",
    Tool.ARROW: "Arrow", Tool.NOTE: "Sticky note", Tool.TEXTBOX: "Text box",
    Tool.STAMP: "Stamp", Tool.REDACT: "Redaction", Tool.CROP: "Crop", Tool.ADD_TEXT: "Add text",
    Tool.ERASER: "Eraser", Tool.LINK: "Link", Tool.SIGN: "Signature",
    Tool.SNAPSHOT: "Snapshot", Tool.SQUIGGLY: "Squiggly underline",
    Tool.AREA_HIGHLIGHT: "Area highlight", Tool.INSERT_TEXT: "Insert text",
    Tool.REPLACE_TEXT: "Replace text", Tool.CALLOUT: "Callout", Tool.CLOUD: "Cloud",
    Tool.POLYGON: "Polygon", Tool.POLYLINE: "Polyline", Tool.ATTACH_FILE: "Attach file",
}


class RightPanel(QFrame):
    def __init__(self, main_window) -> None:
        super().__init__(main_window)
        self.setObjectName("RightPanel")
        self.mw = main_window
        self.canvas = None
        self._tool = Tool.SELECT
        self.line_width = None
        self.setMinimumWidth(310)
        self.setMaximumWidth(480)

        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(18, 16, 18, 14)
        self._lay.setSpacing(18)
        self._title = QLabel("Tool")
        self._title.setObjectName("InspectorHeading")
        header = QHBoxLayout()
        header.addWidget(self._title, 1)
        close = QToolButton()
        icons.themed(close.setIcon, "close", 16, "muted")
        close.setToolTip("Close properties")
        close.setAccessibleName("Close properties")
        close.clicked.connect(self.hide)
        header.addWidget(close)
        self._lay.addLayout(header)
        self._body = QWidget()
        self._body.setObjectName("RightPanelBody")
        self._body_lay = QVBoxLayout(self._body)
        self._body_lay.setContentsMargins(0, 0, 0, 0)
        self._body_lay.setSpacing(14)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self._body)
        self._lay.addWidget(scroll, 1)
        self._body_lay.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.hide()

    def set_canvas(self, canvas) -> None:
        self.canvas = canvas

    def show_for_tool(self, tool: str) -> None:
        if tool == Tool.EDIT_TEXT and self.canvas and self.canvas.inline_editor:
            self.show()
            return
        self._clear()
        self._tool = tool
        self._title.setText(_TITLES.get(tool, "Tool"))
        if tool in _ANNOTATION_TOOLS:
            self._build_annotation_controls(tool)
            self.show()
        elif tool == Tool.REDACT:
            self._build_redact_controls()
            self.show()
        elif tool == Tool.CROP:
            self._build_crop_controls()
            self.show()
        elif tool == Tool.SIGN:
            self._build_sign_controls()
            self.show()
        elif tool == Tool.SELECT:
            self._build_select_controls()
            self.hide()
        elif tool == Tool.SNAPSHOT:
            self._build_snapshot_controls()
            self.show()
        elif tool == Tool.EDIT_TEXT:
            self._build_edit_text_start()
            self.show()
        elif tool == Tool.ADD_TEXT:
            self._build_page_text_controls()
            self.show()
        else:
            from app.ui.tool_help import TOOLS
            title, hint = TOOLS.get(tool, ("Tool", "Choose a tool from the navigation above."))
            self._title.setText(title)
            info = QLabel(hint + " Press Esc to return to Select.")
            info.setWordWrap(True)
            self._body_lay.addWidget(info)
            self.show()

    # ------------------------------------------------------------ builders
    def show_text_editor(self, session):
        from app.ui.text_edit_panel import TextEditPanel
        self._clear()
        self.canvas = session.canvas
        self._tool = Tool.EDIT_TEXT
        self._title.setText("Edit text")
        panel = TextEditPanel(session)
        self._body_lay.addWidget(panel)
        self.show()
        return panel

    def _build_edit_text_start(self):
        """What to do before any text has been clicked."""
        self._title.setText("Edit text")
        info = QLabel("Click any outlined text and start typing. Double-click selects a word.")
        info.setWordWrap(True)
        self._body_lay.addWidget(info)
        canvas = self.canvas
        if canvas and canvas.state and canvas.state.is_open and canvas.is_scanned_page(canvas.current_page):
            note = QLabel("This page is a scan, so its words are a picture. Recognize the text to edit it.")
            note.setWordWrap(True)
            self._body_lay.addWidget(note)
            page = canvas.current_page
            button = QPushButton("Recognize this page")
            button.setObjectName("Primary")
            button.clicked.connect(lambda: self.mw.ocr.recognize([page]))
            self._body_lay.addWidget(button)
        add = QPushButton("Add new text")
        add.clicked.connect(lambda: self.mw.set_tool(Tool.ADD_TEXT))
        self._body_lay.addWidget(add)

    # ------------------------------------------------------- typed text
    def show_text_style(self, session) -> None:
        """Font, size, alignment and color for the text box being typed."""
        self._clear()
        self._tool = Tool.TEXTBOX if session.kind == "comment" else Tool.ADD_TEXT
        self._title.setText("Text box" if session.kind == "comment" else "Add text")
        self._add_text_controls(session, with_color=True)
        hint = QLabel("Type on the page. Click elsewhere or press Esc to finish.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        self._body_lay.addWidget(hint)
        self.show()

    def _add_text_controls(self, session=None, *, with_color=False) -> None:
        from app.ui.dialogs.textbox_dialog import TEXT_FONTS
        canvas = self.canvas
        style = session.style if session is not None else {
            "fontname": canvas.text_font, "fontsize": canvas.text_size,
            "align": canvas.text_align, "color": QColor(canvas.text_color)}
        self._add_label("Font")
        font = QComboBox()
        for label, code in TEXT_FONTS.items():
            font.addItem(label, code)
        font.setCurrentIndex(max(0, font.findData(style["fontname"])))
        self._body_lay.addWidget(font)
        row = QHBoxLayout()
        size = QSpinBox()
        size.setRange(4, 96)
        size.setSuffix(" pt")
        size.setValue(int(round(style["fontsize"])))
        size.setAccessibleName("Font size")
        align = QComboBox()
        align.addItems(["Left", "Center", "Right"])
        align.setCurrentIndex(int(style["align"]) if 0 <= int(style["align"]) <= 2 else 0)
        align.setAccessibleName("Alignment")
        row.addWidget(size)
        row.addWidget(align)
        self._body_lay.addLayout(row)
        color = None
        if with_color:
            self._add_label("Text color")
            color = ColorButton(QColor(style["color"]))
            self._body_lay.addWidget(color)

        def changed(*_):
            values = {"fontname": font.currentData(), "fontsize": float(size.value()),
                      "align": align.currentIndex()}
            if color is not None:
                values["color"] = color.color()
                canvas.set_color_for_tool(Tool.TEXTBOX, values["color"])
            canvas.text_font, canvas.text_size, canvas.text_align = (
                values["fontname"], int(values["fontsize"]), values["align"])
            editor = canvas.field_editor
            if editor is not None and hasattr(editor, "apply_style"):
                editor.apply_style(**values)
                editor.control.setFocus()   # keep typing where you were
        font.currentIndexChanged.connect(changed)
        size.valueChanged.connect(changed)
        align.currentIndexChanged.connect(changed)
        if color is not None:
            color.color_changed.connect(changed)

    def _build_page_text_controls(self) -> None:
        """Edit PDF ▸ Add text: page text has a font, size, alignment and color."""
        self._add_text_controls(with_color=True)
        hint = QLabel("Click or drag where the text goes, then type. It becomes part of the "
                      "page; change it later with Edit text.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        self._body_lay.addWidget(hint)

    def _build_annotation_controls(self, tool: str) -> None:
        self._restore_tool_style(tool)
        if tool == Tool.STAMP:
            self._build_stamp_picker()
        if tool in (Tool.TEXTBOX, Tool.CALLOUT):
            self._add_text_controls()
        current = self.canvas.color_for_tool(tool) if self.canvas else QColor("#F2D544")
        self._add_label("Color")
        if tool == Tool.STAMP:
            from app.state.settings import get_settings
            own = QCheckBox("Use each stamp's own color")
            own.setToolTip("Approved is green, Void red, Sign here orange. "
                           "Turn off to use the color below for every stamp.")
            own.setChecked(bool(get_settings().get("stamp_own_color", True)))
            own.toggled.connect(lambda on: get_settings().set("stamp_own_color", on))
            self._body_lay.addWidget(own)
        swatch_row = QHBoxLayout()
        swatch_row.setSpacing(6)
        for hexc in _SWATCHES:
            btn = QPushButton()
            btn.setFixedSize(22, 22)
            btn.setStyleSheet(
                f"QPushButton{{background:{hexc};border:1px solid #3A4257;border-radius:11px;}}"
                f"QPushButton:hover{{border:2px solid #63A2DE;}}")
            btn.clicked.connect(lambda _=False, c=hexc: self._set_color(c))
            swatch_row.addWidget(btn)
        swatch_row.addStretch(1)
        self._body_lay.addLayout(swatch_row)

        self.color_btn = ColorButton(current)
        self.color_btn.color_changed.connect(self._set_color)
        self._body_lay.addWidget(self.color_btn)

        if tool not in _NO_WIDTH_TOOLS:
            self._add_label("Line width")
            self.line_width = QDoubleSpinBox()
            self.line_width.setRange(0.5, 20.0)
            self.line_width.setSingleStep(0.5)
            self.line_width.setValue(self.canvas.annot_width if self.canvas else 2.0)
            self.line_width.valueChanged.connect(self._set_width)
            self._body_lay.addWidget(self.line_width)

        self._add_label("Opacity")
        self.opacity = QSlider(Qt.Orientation.Horizontal)
        self.opacity.setRange(10, 100)
        self.opacity.setValue(int((self.canvas.annot_opacity if self.canvas else 1.0) * 100))
        self.opacity.valueChanged.connect(self._set_opacity)
        self._body_lay.addWidget(self.opacity)

        self._build_presets(tool)

        from app.ui.tool_help import TOOLS
        hint = QLabel(TOOLS.get(tool, ("", "Drag on the page to draw."))[1]
                      + " Press Esc to go back to Select.")
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        self._body_lay.addWidget(hint)

    # -------------------------------------------------------------- stamps
    def _build_stamp_picker(self) -> None:
        """Acrobat's stamp palette: pick a category, then a stamp; clicking the
        page places it (no prompt)."""
        from PyQt6.QtGui import QIcon, QPixmap
        from PyQt6.QtWidgets import (QButtonGroup, QFileDialog, QLineEdit, QMessageBox,
                                     QSizePolicy)
        from app.editor import stamps
        from app.state.settings import get_settings

        self._add_label("Stamp")
        category = QComboBox()
        category.setAccessibleName("Stamp category")
        for name, kind in stamps.CATEGORIES.items():
            category.addItem(name, kind)
        category.setCurrentIndex(max(0, category.findData(stamps.current_choice()["kind"])))
        self._body_lay.addWidget(category)
        self.stamp_category = category

        name_box = QWidget()
        name_lay = QVBoxLayout(name_box)
        name_lay.setContentsMargins(0, 0, 0, 0)
        name_label = QLabel("Name on dynamic stamps")
        name_label.setObjectName("Muted")
        name_edit = QLineEdit(str(get_settings().get("stamp_name", "") or ""))
        name_edit.setPlaceholderText(stamps.annot._author())
        name_edit.setAccessibleName("Name on dynamic stamps")
        name_label.setBuddy(name_edit)
        name_lay.addWidget(name_label)
        name_lay.addWidget(name_edit)
        self._body_lay.addWidget(name_box)

        tiles = QWidget()
        tiles_lay = QVBoxLayout(tiles)
        tiles_lay.setContentsMargins(0, 0, 0, 0)
        tiles_lay.setSpacing(4)
        self._body_lay.addWidget(tiles)
        group = QButtonGroup(tiles)
        group.setExclusive(True)
        self.stamp_tiles = []

        custom_box = QWidget()
        custom_lay = QHBoxLayout(custom_box)
        custom_lay.setContentsMargins(0, 0, 0, 0)
        add_picture = QPushButton("Add picture…")
        add_picture.setToolTip("Add a PNG or JPEG (a seal, a logo, a signature) to your stamps")
        remove_picture = QPushButton("Remove")
        remove_picture.setToolTip("Remove the selected picture from your stamps")
        custom_lay.addWidget(add_picture, 1)
        custom_lay.addWidget(remove_picture)
        self._body_lay.addWidget(custom_box)

        def same(a, b):
            return all(a.get(k) == b.get(k) for k in ("kind", "label", "path"))

        def pick(choice):
            stamps.set_choice(choice)
            for tile, tile_choice in self.stamp_tiles:
                tile.setChecked(same(tile_choice, choice))
            remove_picture.setEnabled(choice.get("kind") == "image")

        def fill():
            for tile, _ in self.stamp_tiles:
                group.removeButton(tile)
            self._clear_layout(tiles_lay)
            self.stamp_tiles = []
            kind = category.currentData()
            name_box.setVisible(kind == "dynamic")
            custom_box.setVisible(kind == "image")
            choices = stamps.catalog(kind)
            if not choices:
                empty = QLabel("No picture stamps yet. Add a PNG or JPEG, such as a company "
                               "seal or logo; BMO keeps a copy for you.")
                empty.setObjectName("Muted")
                empty.setWordWrap(True)
                tiles_lay.addWidget(empty)
            current = stamps.current_choice()
            if choices and not any(same(c, current) for c in choices):
                current = choices[0]
                stamps.set_choice(current)
            for choice in choices:
                tile = QToolButton()
                tile.setObjectName("StampTile")
                tile.setCheckable(True)
                tile.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
                tile.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
                tile.setStyleSheet(
                    "QToolButton#StampTile { background: #FFFFFF; border: 1px solid #C9CED8;"
                    " border-radius: 6px; padding: 4px; }"
                    "QToolButton#StampTile:hover { border-color: #63A2DE; }"
                    "QToolButton#StampTile:checked { border: 2px solid #2785F5; background: #EAF3FE; }")
                try:
                    pixmap = QPixmap()
                    pixmap.loadFromData(stamps.preview_png(choice, name=stamps.stamper_name()))
                    if pixmap.width() > 228:
                        pixmap = pixmap.scaledToWidth(228, Qt.TransformationMode.SmoothTransformation)
                    if pixmap.height() > 90:
                        pixmap = pixmap.scaledToHeight(90, Qt.TransformationMode.SmoothTransformation)
                    tile.setIcon(QIcon(pixmap))
                    tile.setIconSize(pixmap.size())
                except Exception:
                    tile.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
                    tile.setText(stamps.title(choice))
                tile.setToolTip(stamps.title(choice))
                tile.setAccessibleName(stamps.title(choice) + " stamp")
                tile.setChecked(same(choice, current))
                tile.clicked.connect(lambda _=False, c=choice: pick(c))
                group.addButton(tile)
                tiles_lay.addWidget(tile)
                self.stamp_tiles.append((tile, choice))
            remove_picture.setEnabled(current.get("kind") == "image" and bool(choices))

        def rename():
            get_settings().set("stamp_name", name_edit.text().strip())
            fill()

        def add():
            path, _ = QFileDialog.getOpenFileName(self, "Add picture stamp", "",
                                                  "Pictures (*.png *.jpg *.jpeg)")
            if not path:
                return
            try:
                added = stamps.add_image(path)
            except (OSError, ValueError) as exc:
                messages.report(self, "Add picture stamp", "", exc)
                return
            stamps.set_choice({"kind": "image", "label": added.stem, "path": str(added)})
            fill()

        def remove():
            choice = stamps.current_choice()
            if choice.get("kind") != "image":
                return
            answer = QMessageBox.question(
                self, "Remove picture stamp",
                f"Remove “{choice['label']}” from your stamps?\n\n"
                "Only BMO's copy is removed; your original picture is not touched, and "
                "stamps already placed in PDFs stay.")
            if answer == QMessageBox.StandardButton.Yes:
                stamps.remove_image(choice["path"])
                fill()

        category.currentIndexChanged.connect(lambda _=0: fill())
        name_edit.editingFinished.connect(rename)
        add_picture.clicked.connect(add)
        remove_picture.clicked.connect(remove)
        fill()

    def _build_redact_controls(self) -> None:
        info = QLabel("Drag to mark areas, then apply. Applying permanently "
                      "removes the content.")
        info.setObjectName("Muted")
        info.setWordWrap(True)
        self._body_lay.addWidget(info)
        search_btn = QPushButton("Search & mark…")
        search_btn.clicked.connect(self.mw.search_and_redact)
        self._body_lay.addWidget(search_btn)
        apply_btn = QPushButton("Apply redactions")
        apply_btn.setObjectName("Danger")
        apply_btn.clicked.connect(self.mw.apply_redactions)
        self._body_lay.addWidget(apply_btn)

    def _build_select_controls(self) -> None:
        from app.ui.tool_help import TOOLS
        info = QLabel(TOOLS[Tool.SELECT][1])
        info.setObjectName("Muted")
        info.setWordWrap(True)
        self._body_lay.addWidget(info)

    def show_object(self, obj) -> None:
        if self.canvas is None or self.canvas.tool != Tool.SELECT:
            return
        if obj is None:
            if not self.canvas._moving:
                self.show_for_tool(Tool.SELECT)
            return
        self._clear()
        self._tool = Tool.SELECT
        self._title.setText("Object properties")
        kind = {"image": "Image", "annotation": "Annotation", "link": "Link"}[obj["kind"]]
        identity = QWidget()
        identity_layout = QHBoxLayout(identity)
        identity_layout.setContentsMargins(0, 0, 0, 4)
        mark = QLabel()
        mark.setPixmap(icons.pixmap("image" if obj["kind"] == "image" else "link" if obj["kind"] == "link" else "comment", 28, "accent"))
        identity_layout.addWidget(mark)
        labels = QVBoxLayout()
        title = QLabel(obj.get("name", kind).replace("FreeText", "Text box"))
        title.setObjectName("InspectorHeading")
        labels.addWidget(title)
        subtitle = QLabel(f"Selected on page {obj['page']+1}")
        subtitle.setObjectName("Muted")
        labels.addWidget(subtitle)
        identity_layout.addLayout(labels, 1)
        self._body_lay.addWidget(identity)
        rect = fitz.Rect(obj["rect"])
        inputs = []
        for heading, names, values in (("Position", ("X", "Y"), (rect.x0, rect.y0)),
                                        ("Size", ("Width", "Height"), (rect.width, rect.height))):
            self._add_label(heading)
            section = QWidget()
            grid = QGridLayout(section)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(10)
            grid.setVerticalSpacing(6)
            for col, (name, value) in enumerate(zip(names, values)):
                label = QLabel(name)
                label.setObjectName("Muted")
                box = QDoubleSpinBox()
                box.setRange(.01 if heading == "Size" else 0, 20000)
                box.setDecimals(2)
                label.setText(name + " (pt)")
                box.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
                box.setValue(value)
                box.setAccessibleName({"X":"Left (pt)","Y":"Top (pt)"}.get(name, name + " (pt)"))
                box.setKeyboardTracking(False)
                box.setMinimumWidth(0)
                grid.addWidget(label, 0, col)
                grid.addWidget(box, 1, col)
                inputs.append(box)
            self._body_lay.addWidget(section)
        self.geometry_inputs = inputs
        ratio = QCheckBox("Keep proportions")
        ratio.setChecked(True)
        self._body_lay.addWidget(ratio)
        aspect = rect.width / rect.height if rect.height else 1
        def sync_size(value, from_width):
            if ratio.isChecked():
                other = inputs[3] if from_width else inputs[2]
                other.blockSignals(True)
                other.setValue(value / aspect if from_width else value * aspect)
                other.blockSignals(False)
        inputs[2].valueChanged.connect(lambda v: sync_size(v, True))
        inputs[3].valueChanged.connect(lambda v: sync_size(v, False))
        apply = QPushButton("Apply changes")
        apply.setObjectName("Primary")
        def apply_geometry():
            x, y, width, height = [box.value() for box in inputs]
            self.canvas.apply_object_rect(fitz.Rect(x, y, x+width, y+height))
        apply.clicked.connect(apply_geometry)
        self._body_lay.addWidget(apply)
        buttons = QHBoxLayout()
        if obj["kind"] in ("image", "link"):
            edit = QPushButton("Replace image…" if obj["kind"] == "image" else "Edit link…")
            edit.clicked.connect(self.canvas.edit_selected_object)
            buttons.addWidget(edit)
        reset = QPushButton("Reset")
        reset.setToolTip("Reset these fields to the selected object's current position and size")
        def reset_fields():
            for box, value in zip(inputs, (rect.x0, rect.y0, rect.width, rect.height)):
                box.blockSignals(True)
                box.setValue(value)
                box.blockSignals(False)
        reset.clicked.connect(reset_fields)
        buttons.addWidget(reset)
        self._body_lay.addLayout(buttons)
        if obj["kind"] == "image":
            self._add_label("Quick actions")
            for label, icon, operation in (("Rotate left", "rotate_ccw", "left"),
                                            ("Rotate right", "rotate_cw", "right"),
                                            ("Delete image", "delete", "delete")):
                button = QPushButton(label)
                icons.themed(button.setIcon, icon, 20)
                button.clicked.connect(lambda _=False, op=operation: self.canvas.image_quick_action(op))
                self._body_lay.addWidget(button)
        elif obj["kind"] == "annotation" and hasattr(self.mw, "comments"):
            self._add_label("Comment")
            note_label = "Edit text box…" if obj.get("name") == "FreeText" else "Open note…"
            for label, icon, action in ((note_label, "note", "note"), ("Reply…", "comment", "reply"),
                                        ("Delete", "delete", "delete")):
                button = QPushButton(label)
                icons.themed(button.setIcon, icon, 20)
                button.clicked.connect(lambda _=False, a=action, p=obj["page"], x=obj["xref"]:
                                       self.mw.comments.run(a, p, x))
                self._body_lay.addWidget(button)
        elif obj["kind"] == "link":
            button = QPushButton("Delete link")
            icons.themed(button.setIcon, "delete", 20)
            button.clicked.connect(self.canvas.delete_selected_object)
            self._body_lay.addWidget(button)
        hint = QLabel("Drag to move or resize. Arrow keys nudge the selection. Delete removes it; "
                      "Esc clears it; Undo restores changes.")
        hint.setWordWrap(True)
        hint.setObjectName("Muted")
        self._body_lay.addWidget(hint)
        self._fit_inspector_width()
        QTimer.singleShot(0, self._fit_inspector_width)
        self.show()

    def _fit_inspector_width(self):
        if self._tool == Tool.SELECT:
            # Include margins and the vertical scrollbar after the current
            # theme's fonts have propagated through the nested layouts.
            self.setMinimumWidth(max(310, min(480, self._body.minimumSizeHint().width()+54)))

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "_body") and event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            QTimer.singleShot(0, self._fit_inspector_width)

    def _build_sign_controls(self) -> None:
        what = "initials" if self.canvas and self.canvas.sign_kind == "initials" else "signature"
        self._title.setText("Initials" if what == "initials" else "Signature")
        info = QLabel(f"Click where your {what} should go, or drag a box. Then type or load "
                      f"your {what}, and BMO places it there. Press V or Esc to stop.")
        info.setObjectName("Muted")
        info.setWordWrap(True)
        self._body_lay.addWidget(info)

    def _build_snapshot_controls(self) -> None:
        from PyQt6.QtWidgets import QComboBox

        from app.state.settings import get_settings

        info = QLabel("Drag a rectangle on the page — the region is copied to "
                      "the clipboard as an image. Press V or Esc to stop.")
        info.setObjectName("Muted")
        info.setWordWrap(True)
        self._body_lay.addWidget(info)
        self._add_label("Resolution")
        dpi_combo = QComboBox()
        current = int(get_settings().get("snapshot_dpi", 300))
        for dpi in (150, 300, 600):
            dpi_combo.addItem(f"{dpi} DPI", dpi)
        dpi_combo.setCurrentIndex({150: 0, 300: 1, 600: 2}.get(current, 1))
        dpi_combo.currentIndexChanged.connect(
            lambda i: get_settings().set("snapshot_dpi", dpi_combo.itemData(i)))
        self._body_lay.addWidget(dpi_combo)
        save_btn = QPushButton("Save last snapshot as PNG…")
        save_btn.clicked.connect(self.mw.save_last_snapshot)
        self._body_lay.addWidget(save_btn)

    def _build_crop_controls(self) -> None:
        info = QLabel("Drag a rectangle on the page to set the crop area.")
        info.setObjectName("Muted")
        info.setWordWrap(True)
        self._body_lay.addWidget(info)
        self.crop_all = QCheckBox("Apply to all pages")
        self._body_lay.addWidget(self.crop_all)
        self.mw.crop_all_pages = lambda: self.crop_all.isChecked()
        reset = QPushButton("Reset crop")
        reset.clicked.connect(self.mw.reset_crop)
        self._body_lay.addWidget(reset)

    # ------------------------------------------------------------- helpers
    def _add_label(self, text: str) -> None:
        lbl = QLabel(text)
        lbl.setObjectName("SectionHeader")
        self._body_lay.addWidget(lbl)

    def _set_color(self, color) -> None:
        qc = QColor(color)
        if self.canvas:
            self.canvas.set_color_for_tool(self._tool, qc)
        if hasattr(self, "color_btn"):
            # Block signals so syncing the button can't re-enter _set_color.
            self.color_btn.blockSignals(True)
            self.color_btn.set_color(qc)
            self.color_btn.blockSignals(False)
        self._remember_style()

    def _set_width(self, value: float) -> None:
        if self.canvas:
            self.canvas.annot_width = value
        self._remember_style()

    def _set_opacity(self, value: int) -> None:
        if self.canvas:
            self.canvas.annot_opacity = value / 100.0
        self._remember_style()

    # -------------------------------------------------------- tool presets
    def _restore_tool_style(self, tool: str) -> None:
        """Restore the selected tool's style whenever the tools share a canvas."""
        if not self.canvas:
            return
        style = tool_presets.default_for(tool)
        if style:
            self.canvas.set_color_for_tool(tool, QColor(style["color"]))
            self.canvas.annot_width = style["width"]
            self.canvas.annot_opacity = style["opacity"]

    def _style(self) -> dict:
        color = self.canvas.color_for_tool(self._tool).name() if self.canvas else "#F2D544"
        return {
            "color": color,
            "width": self.canvas.annot_width if self.canvas else 2.0,
            "opacity": self.canvas.annot_opacity if self.canvas else 1.0,
        }

    def _remember_style(self) -> None:
        if self._tool in _ANNOTATION_TOOLS:
            tool_presets.set_default(self._tool, self._style())

    def _build_presets(self, tool: str) -> None:
        # The list gets the panel's full width, so its text is never cut off
        # (it read "Apply saved pres" beside the button at the default width).
        self._add_label("Saved styles")
        self.preset_combo = QComboBox()
        self.preset_combo.setAccessibleName("Apply a saved style")
        presets = tool_presets.list_presets(tool)
        self.preset_combo.addItem("Apply a saved style…" if presets else "No saved styles yet", None)
        for preset in presets:
            self.preset_combo.addItem(preset["name"], preset)
        self.preset_combo.currentIndexChanged.connect(self._apply_preset)
        self._body_lay.addWidget(self.preset_combo)
        save = QPushButton("Save this style…")
        save.setToolTip("Save this color, line width and opacity to reuse with any tool")
        save.clicked.connect(self._save_preset)
        self._body_lay.addWidget(save)

    def _apply_preset(self, index: int) -> None:
        if index <= 0 or not hasattr(self, "preset_combo"):
            return
        preset = self.preset_combo.itemData(index)
        if not isinstance(preset, dict):
            return
        if self.canvas:
            self.canvas.set_color_for_tool(self._tool, QColor(preset["color"]))
            self.canvas.annot_width = float(preset["width"])
            self.canvas.annot_opacity = float(preset["opacity"])
        if hasattr(self, "color_btn"):
            self.color_btn.blockSignals(True)
            self.color_btn.set_color(QColor(preset["color"]))
            self.color_btn.blockSignals(False)
        if self.line_width is not None:
            self.line_width.blockSignals(True)
            self.line_width.setValue(float(preset["width"]))
            self.line_width.blockSignals(False)
        if hasattr(self, "opacity"):
            self.opacity.blockSignals(True)
            self.opacity.setValue(round(float(preset["opacity"]) * 100))
            self.opacity.blockSignals(False)
        self._remember_style()
        self.preset_combo.blockSignals(True)
        self.preset_combo.setCurrentIndex(0)
        self.preset_combo.blockSignals(False)

    def _save_preset(self) -> None:
        name, ok = QInputDialog.getText(self, "Save this style",
                                       "Name this color and line style so you can pick it again:")
        if ok and name.strip():
            tool_presets.save_preset(name, self._tool, self._style())
            # Rebuild so the freshly saved preset is immediately available.
            self.show_for_tool(self._tool)

    def _clear(self) -> None:
        self.line_width = None
        while self._body_lay.count():
            item = self._body_lay.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.deleteLater()
            elif item.layout():
                self._clear_layout(item.layout())

    def _clear_layout(self, layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w:
                w.hide()
                w.deleteLater()
            elif item.layout():
                self._clear_layout(item.layout())

