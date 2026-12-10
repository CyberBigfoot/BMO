"""An on-page text editor with a single, undoable live editing session.

The words are drawn by the same engine that writes the PDF, so fonts, spacing
and line breaks while typing are the ones that will be saved. Qt's text edit
supplies the typing itself: keyboard, clipboard, input methods and undo.
"""
from __future__ import annotations

from bisect import bisect_left
from dataclasses import asdict, replace
import json
import time

import fitz
from PyQt6.QtCore import QEvent, QObject, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import (QColor, QFont, QImage, QKeySequence, QPainter, QPen, QPixmap, QTextCharFormat,
                         QTextCursor, QTextFormat, QTransform)
from PyQt6.QtWidgets import (QApplication, QGraphicsPixmapItem, QGraphicsProxyWidget, QGraphicsRectItem,
                             QTextEdit)

from app.editor import content_editor as engine
from app.editor import fonts, paragraphs, scan_text, scans
from app.editor.fonts import Style
from app.editor.paragraph_editor import ErasedPage, ParagraphEditor, checked_rect
from app.editor.paragraphs import TextRun
from app.editor.text_layout import TextPreview, base_style, restyle, run_style

_STYLE = QTextFormat.Property.UserProperty.value + 1
_ACCENT = QColor("#2875E5")


class PageTextEdit(QTextEdit):
    """Keyboard, clipboard and undo for the session; draws only caret and selection."""

    def __init__(self, session):
        super().__init__()
        self.session = session
        self.setObjectName("InlinePageText")
        self.setAccessibleName("Edit text directly on page")
        self.setAcceptRichText(False)
        self.setFrameShape(QTextEdit.Shape.NoFrame)
        self.setMinimumSize(1, 1)
        self.setContentsMargins(0, 0, 0, 0)
        self.document().setDocumentMargin(0)
        self.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setStyleSheet("QTextEdit { background: transparent; border: none; padding: 0; border-radius: 0; }")
        self.viewport().setAutoFillBackground(False)
        self._preedit = ""
        self._goal = None
        self._caret_on = True
        self._blink = QTimer(self)
        self._blink.setInterval(max(250, QApplication.cursorFlashTime() // 2 or 530))
        self._blink.timeout.connect(self._toggle_caret)
        self._blink.start()
        self.cursorPositionChanged.connect(self._show_caret)
        self.selectionChanged.connect(self.viewport().update)

    # ----------------------------------------------------------- geometry
    def cursorRect(self, cursor=None):
        return self.session.caret_rect(cursor or self.textCursor()).toAlignedRect()

    def cursorForPosition(self, point):
        cursor = self.textCursor()
        cursor.setPosition(self.session.position_at(QPointF(point)))
        return cursor

    def _toggle_caret(self):
        self._caret_on = not self._caret_on
        self.viewport().update()

    def _show_caret(self):
        self._caret_on = True
        self._blink.start()
        self.viewport().update()

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        fill = QColor(_ACCENT)
        fill.setAlpha(85)
        for rect in self.session.selection_rects():
            painter.fillRect(rect, fill)
        caret = self.session.caret_rect(self.textCursor())
        if self._preedit:
            font = QFont("Arial")
            font.setPixelSize(max(1, round(caret.height() * .8)))
            painter.setFont(font)
            painter.setPen(_ACCENT)
            painter.drawText(QPointF(caret.left(), caret.bottom() - caret.height() * .24), self._preedit)
        elif self.hasFocus() and self._caret_on:
            painter.fillRect(caret, QColor("#111111") if self.session.canvas.reading_mode != "night" else QColor("#FFFFFF"))
        painter.end()

    # ------------------------------------------------------------- typing
    def event(self, event):
        if event.type() == QEvent.Type.ShortcutOverride:
            # Plain-letter tool shortcuts and editing shortcuts belong to the
            # paragraph while it has focus. Ctrl+S still reaches the window.
            editing = (QKeySequence.StandardKey.Copy, QKeySequence.StandardKey.Cut,
                       QKeySequence.StandardKey.Paste, QKeySequence.StandardKey.SelectAll,
                       QKeySequence.StandardKey.Undo, QKeySequence.StandardKey.Redo,
                       QKeySequence.StandardKey.Bold, QKeySequence.StandardKey.Italic)
            if (not event.modifiers() & (Qt.KeyboardModifier.ControlModifier |
                                         Qt.KeyboardModifier.AltModifier |
                                         Qt.KeyboardModifier.MetaModifier)
                    or any(event.matches(key) for key in editing)
                    or event.key() in (Qt.Key.Key_Escape, Qt.Key.Key_Return, Qt.Key.Key_Enter,
                                       Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End,
                                       Qt.Key.Key_Backspace, Qt.Key.Key_Delete)):
                event.accept()
                return True
        return super().event(event)

    def keyPressEvent(self, event):
        key, modifiers = event.key(), event.modifiers()
        control = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        goal, self._goal = self._goal, None
        if key == Qt.Key.Key_Escape:
            self.session.cancel()
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and control:
            self.session.finish()
        elif event.matches(QKeySequence.StandardKey.Bold):
            self.session.toggle("bold")
        elif event.matches(QKeySequence.StandardKey.Italic):
            self.session.toggle("italic")
        elif key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and not control:
            self._move_vertically(-1 if key == Qt.Key.Key_Up else 1, goal,
                                  bool(modifiers & Qt.KeyboardModifier.ShiftModifier))
        elif key in (Qt.Key.Key_Home, Qt.Key.Key_End) and not control:
            self._move_to_edge(key == Qt.Key.Key_End, bool(modifiers & Qt.KeyboardModifier.ShiftModifier))
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def _place(self, position, keep):
        cursor = self.textCursor()
        cursor.setPosition(position, QTextCursor.MoveMode.KeepAnchor if keep else QTextCursor.MoveMode.MoveAnchor)
        self.setTextCursor(cursor)

    def _move_vertically(self, step, goal, keep):
        session = self.session
        layout, pos = session.plan.layout, session.to_index(self.textCursor().position())
        number = layout.line_of(pos)
        x = layout.x_of(number, pos) if goal is None else goal
        if not 0 <= number + step < len(layout.lines):
            self._place(0 if step < 0 else session.length(), keep)
            return
        self._place(session.to_offset(layout.position_on(number + step, x)), keep)
        self._goal = x

    def _move_to_edge(self, end, keep):
        session = self.session
        layout = session.plan.layout
        number = layout.line_of(session.to_index(self.textCursor().position()))
        position = layout.end_of(number) if end else layout.lines[number].start
        self._place(session.to_offset(position), keep)

    def inputMethodEvent(self, event):
        self._preedit = event.preeditString()
        super().inputMethodEvent(event)
        self.viewport().update()

    def inputMethodQuery(self, query):
        if query == Qt.InputMethodQuery.ImCursorRectangle:
            return QRectF(self.session.caret_rect(self.textCursor()))
        return super().inputMethodQuery(query)


class InlineTextSession(QObject):
    """Keep the original PDF as the layout source; never re-edit a partial result.

    Typing paints immediately. Changes reach DocumentState after a short pause
    and share one undo entry.
    """

    def __init__(self, canvas, window, page_index, block, searchable_only=False):
        super().__init__(canvas)
        self.canvas, self.window, self.state = canvas, window, canvas.state
        self.page_index, self.source = page_index, block
        self.data = self.state.snapshot()
        self.revision = self.state.revision
        self.was_modified = self.state.is_modified
        self.closed = self.applying = self.has_undo = False
        self._doc = fitz.open(stream=self.data, filetype="pdf")
        self._page = self._doc[page_index]
        # The editor works in unrotated coordinates throughout.
        self._page.set_rotation(0)
        self.on_scan = scans.is_scan_text(self._page, block)
        self.searchable_only = bool(block.invisible and (searchable_only or not self.on_scan))
        self._look = None
        self.manual = None          # a box the person moved or resized
        self.align = self.spacing = None
        self.fit = False
        self._erased = self._background = self._preview = None
        self._prepare()
        self.spacing_value = self.block.lineheight
        self.editor = PageTextEdit(self)
        self._set_runs(self.block.runs)
        self.plan = self._make_plan()
        self.last_values = self.values()
        self.proxy = QGraphicsProxyWidget()
        self.proxy.setWidget(self.editor)
        self.proxy.setZValue(31)
        self._build_handles()
        self.patch = QGraphicsPixmapItem()
        self.patch.setZValue(30)
        self.patch.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(300)
        self.timer.timeout.connect(self.flush)
        self.editor.document().clearUndoRedoStacks()
        self.editor.document().contentsChanged.connect(self.changed)
        self.editor.cursorPositionChanged.connect(self._cursor_moved)
        self.editor.selectionChanged.connect(self._cursor_moved)
        self.state.changed.connect(self._document_changed)
        self.state.modified_changed.connect(self._saved)
        self._anchor = self._drag = None
        self._press_point = QPointF()
        canvas.inline_editor = self
        canvas.clear_selection()
        self.panel = window.right_panel.show_text_editor(self)
        self.attach()
        self.editor.setFocus(Qt.FocusReason.MouseFocusReason)

    # --------------------------------------------------------------- setup
    def _prepare(self):
        """(Re)build everything that depends on how the words are treated."""
        self.look = None
        if self.on_scan and not self.searchable_only:
            if self._look is None:
                self._look = scan_text.appearance(self._page, self.source)
            self.look = self._look
        self.block = self.look.block if self.look else self.source
        # Validate support, and keep the page with only this paragraph erased.
        for item in (self._erased, self._preview):
            if item is not None:
                item.close()
        self._erased = ErasedPage(self.data, self.page_index, self.block, self.look)
        self._background = None
        self.planner = ParagraphEditor(self._page, self.block)
        self._preview = TextPreview(self._page)

    @property
    def rect(self):
        return fitz.Rect(self.plan.rect)

    @property
    def size(self):
        """The font size most of the text has."""
        counts = {}
        for run in self.runs():
            counts[run.size] = counts.get(run.size, 0) + len(run.text.strip())
        return max(counts, key=counts.get) if counts else self.block.size

    # ---------------------------------------------------------- text model
    def _format(self, style: Style) -> QTextCharFormat:
        fmt = QTextCharFormat()
        fmt.setProperty(_STYLE, json.dumps(asdict(style)))
        return fmt

    def _style_of(self, fmt) -> Style:
        value = fmt.property(_STYLE)
        return Style(**json.loads(value)) if value else base_style(self.block)

    def _set_runs(self, runs):
        self._loading = True
        self.editor.clear()
        cursor = QTextCursor(self.editor.document())
        cursor.beginEditBlock()
        cursor.setBlockCharFormat(self._format(base_style(self.block)))
        for run in runs:
            cursor.insertText(run.text, self._format(run_style(run)))
        cursor.endEditBlock()
        self._loading = False

    def runs(self) -> list[TextRun]:
        out = []
        block = self.editor.document().begin()
        while block.isValid():
            if out or block.blockNumber():
                last = run_style(out[-1]) if out else self._style_of(block.charFormat())
                out.append(TextRun("\n", **self._run_fields(last)))
            it = block.begin()
            while not it.atEnd():
                fragment = it.fragment()
                if fragment.isValid():
                    text = fragment.text().replace(" ", "\n").replace(" ", " ")
                    out.append(TextRun(text, **self._run_fields(self._style_of(fragment.charFormat()))))
                it += 1
            block = block.next()
        return out

    @staticmethod
    def _run_fields(style):
        return dict(font=style.font, size=style.size, color=style.color, family=style.family,
                    bold=style.bold, italic=style.italic, flags=style.flags, rise=style.rise)

    def text(self):
        return "".join(run.text for run in self.runs())

    def _utf16(self):
        # Qt counts UTF-16 units; the layout counts characters.
        offsets, total = [0], 0
        for ch in self.text():
            total += 2 if ord(ch) > 0xFFFF else 1
            offsets.append(total)
        return offsets

    def to_index(self, offset):
        offsets = self._offsets
        if offset >= offsets[-1]:
            return len(offsets) - 1
        return bisect_left(offsets, offset)

    def to_offset(self, index):
        return self._offsets[max(0, min(index, len(self._offsets) - 1))]

    def length(self):
        return self._offsets[-1]

    # -------------------------------------------------------------- layout
    def _make_plan(self):
        runs = self.runs()
        self._offsets = self._utf16()
        return self.planner.plan(runs=runs, spacing=self.spacing, align=self.align, rect=self.manual, fit=self.fit)

    def values(self):
        return (tuple((r.text, *self._run_fields(run_style(r)).values()) for r in self.runs()),
                self.manual, self.align, self.spacing, self.fit, self.searchable_only)

    def caret_rect(self, cursor) -> QRectF:
        layout = self.plan.layout
        pos = self.to_index(cursor.position())
        number = layout.line_of(pos)
        top, bottom = layout.line_box(number)
        width = max(.6, 1.6 / max(.1, self.canvas.zoom))
        return QRectF(layout.x_of(number, pos) - width / 2, top, width, bottom - top)

    def selection_rects(self):
        cursor = self.editor.textCursor()
        if not cursor.hasSelection():
            return []
        a, b = self.to_index(cursor.selectionStart()), self.to_index(cursor.selectionEnd())
        layout, out = self.plan.layout, []
        for number, line in enumerate(layout.lines):
            following = layout.lines[number + 1].start if number + 1 < len(layout.lines) else line.stop + 1
            if line.start < b and following > a:
                x0, x1 = layout.x_of(number, max(a, line.start)), layout.x_of(number, min(b, following))
                if b >= following and number + 1 < len(layout.lines):
                    x1 += .25 * layout.line_size(number)    # the line end is selected too
                top, bottom = layout.line_box(number)
                out.append(QRectF(x0, top, max(.5, x1 - x0), bottom - top))
        return out

    def position_at(self, local: QPointF) -> int:
        return self.to_offset(self.plan.layout.position_at(local.x(), local.y()))

    # ------------------------------------------------------------- drawing
    def _build_handles(self):
        self.border = QGraphicsRectItem(self.proxy)
        pen = QPen(_ACCENT, 1.4)
        pen.setCosmetic(True)
        self.border.setPen(pen)
        self.handles = {}
        for name in ("left", "right", "move"):
            handle = QGraphicsRectItem(self.proxy)
            handle.setBrush(QColor("#FFFFFF") if name != "move" else _ACCENT)
            outline = QPen(_ACCENT, 1.4)
            outline.setCosmetic(True)
            handle.setPen(outline)
            handle.setToolTip("Drag to move this text" if name == "move" else "Drag to change the width")
            self.handles[name] = handle
        for item in (self.border, *self.handles.values()):
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def _local_size(self):
        r = self.rect
        return (r.height, r.width) if self.block.rotation in (90, 270) else (r.width, r.height)

    def _place_handles(self):
        width, height = self._local_size()
        unit = 1 / max(.1, self.canvas.zoom)        # one screen pixel
        pad = 4 * unit
        self.border.setRect(-pad, -pad, width + 2 * pad, height + 2 * pad)
        half = 4.5 * unit
        for name, x, y, w, h in (("left", -pad, height / 2, half, half), ("right", width + pad, height / 2, half, half),
                                 ("move", width / 2, -pad, 11 * unit, 3 * unit)):
            self.handles[name].setRect(x - w, y - h, 2 * w, 2 * h)

    def detach(self):
        self._had_focus = self.editor.hasFocus()
        for item in (self.proxy, self.patch):
            if item.scene():
                item.scene().removeItem(item)

    def attach(self):
        if self.closed or self.page_index not in self.canvas._slots:
            return
        c = self.canvas
        slot = c._slots[self.page_index]
        page = self.state.doc[self.page_index]
        r = self.rect
        origin = {0: r.tl, 90: r.bl, 180: r.br, 270: r.tr}[self.block.rotation]
        origin = origin * page.rotation_matrix
        width, height = self._local_size()
        self.proxy.resize(max(1, width), max(1, height))
        self._place_handles()
        self.proxy.setTransform(QTransform().rotate(page.rotation - self.block.rotation).scale(c.zoom, c.zoom))
        self.proxy.setPos(slot.rect.left() + origin.x*c.zoom, slot.rect.top() + origin.y*c.zoom)
        self._draw_patch(page, slot)
        for item in (self.patch, self.proxy):
            if item.scene() is None:
                c.scene().addItem(item)
        if getattr(self, "_had_focus", False):
            self.proxy.setFocus()
            self.editor.setFocus()
        self._had_focus = False

    def _draw_patch(self, page, slot):
        """The edited area: the page without the old words, plus the new ones."""
        c = self.canvas
        ink = fitz.Rect(self.plan.rect) + (-3, -3, 3, 3)
        # Letters may overhang the box, and lines may extend below it.
        slack = .4 * self.block.size
        clip = fitz.Rect(self.source.rect) | (ink + (-slack, -slack, slack, slack))
        if self.look:
            clip |= fitz.Rect(self.look.patch_rect)
        clip = (clip * page.rotation_matrix) & page.rect
        if clip.is_empty:
            return
        dpr = c.devicePixelRatioF() or 1.0
        zoom = c.zoom * dpr
        # Very large type at high zoom does not need device resolution.
        zoom = min(zoom, (12_000_000 / max(1.0, clip.get_area())) ** .5)
        key = (tuple(clip), round(zoom, 4))
        if self._background is None or self._background[0] != key:
            pix = self._erased.pixmap(zoom, clip)
            image = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
            self._background = (key, image, pix.x, pix.y)
        _, image, x, y = self._background
        image = image.convertToFormat(QImage.Format.Format_RGB32)
        text = self._preview.pixmap(self.plan, self.block.rotation, page.rotation, zoom, clip)
        overlay = QImage(text.samples, text.width, text.height, text.stride,
                         QImage.Format.Format_RGBA8888_Premultiplied).copy()
        painter = QPainter(image)
        if self.searchable_only:
            # Show the searchable words over a faded picture.
            painter.fillRect(image.rect(), QColor(255, 255, 255, 215))
        painter.drawImage(text.x - x, text.y - y, overlay)
        painter.end()
        from app.viewer.page_renderer import apply_reading_mode
        apply_reading_mode(image, c.reading_mode)
        self.patch.setPixmap(QPixmap.fromImage(image))
        self.patch.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self.patch.setScale(c.zoom / zoom)
        self.patch.setPos(slot.rect.left() + x * c.zoom / zoom, slot.rect.top() + y * c.zoom / zoom)

    # --------------------------------------------------------------- mouse
    def contains(self, scene_point):
        width, height = self._local_size()
        local = self.proxy.mapFromScene(scene_point)
        pad = 4 / max(.1, self.canvas.zoom)
        return -pad <= local.x() <= width + pad and -pad <= local.y() <= height + pad

    def handle_at(self, scene_point):
        """``left``, ``right`` or ``move`` for a point on the frame, else None."""
        width, height = self._local_size()
        local = self.proxy.mapFromScene(scene_point)
        unit = 1 / max(.1, self.canvas.zoom)
        x, y, reach = local.x(), local.y(), 9 * unit
        if not (-reach <= x <= width + reach and -reach <= y <= height + reach):
            return None
        if abs(y - height / 2) <= max(reach, height / 2):
            if -reach <= x < -1 * unit:
                return "left"
            if width + 1 * unit < x <= width + reach:
                return "right"
        if y < -1 * unit or y > height + 1 * unit:
            return "move"
        return None

    def cursor_shape(self, scene_point):
        handle = self.handle_at(scene_point)
        if handle == "move":
            return Qt.CursorShape.SizeAllCursor
        if handle:
            turned = (self.state.doc[self.page_index].rotation - self.block.rotation) % 180
            return Qt.CursorShape.SizeVerCursor if turned else Qt.CursorShape.SizeHorCursor
        return Qt.CursorShape.IBeamCursor if self.contains(scene_point) else None

    def begin_drag(self, handle, scene_point):
        frame = paragraphs.frame_rect(self.plan.rect, self.block.rotation)
        self._drag = (handle, scene_point, frame, self.proxy.transform().inverted()[0])

    @property
    def dragging(self):
        return self._drag is not None

    def drag_to(self, scene_point):
        handle, start, frame, inverse = self._drag
        delta = inverse.map(scene_point - start)
        u0, v0, u1, v1 = frame
        left, top, right, bottom = self.planner.bounds
        if handle == "move":
            dx = max(left - u0, min(delta.x(), right - u1))
            dy = max(top - v0, min(delta.y(), bottom - v1))
            moved = (u0 + dx, v0 + dy, u1 + dx, v1 + dy)
        elif handle == "left":
            moved = (max(left, min(u0 + delta.x(), u1 - self.block.size)), v0, u1, v1)
        else:
            moved = (u0, v0, min(right, max(u1 + delta.x(), u0 + self.block.size)), v1)
        if handle != "move":
            # Let the height follow the text at the new width.
            moved = (moved[0], moved[1], moved[2], moved[1] + 1)
        self.manual = tuple(paragraphs.page_rect(moved, self.block.rotation))
        self._replan()

    def end_drag(self):
        self._drag = None
        self.panel.set_rect(self.rect)
        self.editor.setFocus(Qt.FocusReason.MouseFocusReason)

    def begin_selection(self, scene_point, extend=False, clicks=1):
        self._press_point = scene_point
        position = self.position_at(self.proxy.mapFromScene(scene_point))
        cursor = self.editor.textCursor()
        self._anchor = cursor.anchor() if extend else position
        if clicks == 2:
            cursor.setPosition(position)
            cursor.select(QTextCursor.SelectionType.WordUnderCursor)
            self._anchor = None
        elif clicks >= 3:
            cursor.select(QTextCursor.SelectionType.Document)
            self._anchor = None
        else:
            cursor.setPosition(self._anchor)
            cursor.setPosition(position, QTextCursor.MoveMode.KeepAnchor)
        self.editor.setTextCursor(cursor)
        self.editor.setFocus(Qt.FocusReason.MouseFocusReason)

    def extend_selection(self, scene_point, released=False):
        if self._anchor is None:
            return
        if (scene_point - self._press_point).manhattanLength() > 3:
            cursor = self.editor.textCursor()
            cursor.setPosition(self._anchor)
            cursor.setPosition(self.position_at(self.proxy.mapFromScene(scene_point)),
                               QTextCursor.MoveMode.KeepAnchor)
            self.editor.setTextCursor(cursor)
        if released:
            self._anchor = None
            self.editor.setFocus(Qt.FocusReason.MouseFocusReason)

    # ---------------------------------------------------------- formatting
    def current_style(self) -> Style:
        cursor = self.editor.textCursor()
        if cursor.hasSelection():
            probe = QTextCursor(self.editor.document())
            probe.setPosition(cursor.selectionStart() + 1)
            return self._style_of(probe.charFormat())
        return self._style_of(cursor.charFormat())

    @staticmethod
    def looks(style: Style) -> tuple[bool, bool]:
        """Whether a style appears bold and italic."""
        if style.family != "original":
            return style.bold, style.italic
        _, bold, italic = fonts.split_name(style.font)
        return (bold or style.bold or bool(style.flags & 16), italic or style.italic or bool(style.flags & 2))

    def _changed_style(self, style: Style, changes) -> Style:
        bold, italic = self.looks(style)
        if "family" in changes:
            family = changes["family"]
            if family == "original":
                style = replace(style, family=family, bold=False, italic=False)
            else:
                style = replace(style, family=family, bold=bold, italic=italic)
        if "size" in changes:
            style = replace(style, size=float(changes["size"]),
                            rise=style.rise * changes["size"] / max(.1, style.size))
        if "scale" in changes:
            style = restyle(style, scale=changes["scale"])
        if "color" in changes:
            style = replace(style, color=changes["color"])
        for name, shown in (("bold", bold), ("italic", italic)):
            if name in changes and changes[name] != shown:
                if not changes[name] and style.family == "original":
                    # Plain text from a bold original needs the regular font.
                    family, _, _ = fonts.split_name(style.font)
                    match = next((f for f in fonts.available_families() if fonts._key(f) == family), None)
                    style = replace(style, family=match or fonts.generic_family(style.font, style.flags),
                                    bold=bold, italic=italic)
                style = replace(style, **{name: changes[name]})
        return style

    def apply_format(self, **changes):
        """Change the selected words, or all the text when nothing is selected."""
        original = self.editor.textCursor()
        cursor = QTextCursor(original)
        if not cursor.hasSelection():
            cursor.select(QTextCursor.SelectionType.Document)
        first, last = cursor.selectionStart(), cursor.selectionEnd()
        edit = QTextCursor(self.editor.document())
        pieces = []
        block = self.editor.document().begin()
        while block.isValid():
            it = block.begin()
            while not it.atEnd():
                fragment = it.fragment()
                if fragment.isValid():
                    a, b = max(first, fragment.position()), min(last, fragment.position() + fragment.length())
                    if a < b:
                        pieces.append((a, b, self._changed_style(self._style_of(fragment.charFormat()), changes)))
                it += 1
            block = block.next()
        edit.beginEditBlock()
        for a, b, style in pieces:
            edit.setPosition(a)
            edit.setPosition(b, QTextCursor.MoveMode.KeepAnchor)
            edit.setCharFormat(self._format(style))
        edit.endEditBlock()
        if not original.hasSelection():
            style = self._changed_style(self._style_of(original.charFormat()), changes)
            self.editor.setCurrentCharFormat(self._format(style))
        self.changed()
        self.editor.setFocus()

    def toggle(self, name):
        bold, italic = self.looks(self.current_style())
        self.apply_format(**{name: not (bold if name == "bold" else italic)})
        self.panel.sync()

    def set_align(self, align):
        self.align = align
        self.changed()

    def set_spacing(self, spacing):
        self.spacing = spacing
        self.changed()

    def set_box(self, rect):
        try:
            self.manual = tuple(checked_rect(rect, self._page))
        except ValueError:
            self.panel.reset_box()
            self.panel.set_status("That position is outside the page.", error=True)
            return
        self.changed()

    def shrink_to_fit(self):
        try:
            plan = self.planner.plan(runs=self.runs(), spacing=self.spacing, align=self.align,
                                     rect=self.manual, fit=True)
        except ValueError as exc:
            self.panel.set_status(str(exc), error=True)
            return
        if plan.scale < 1:
            cursor = self.editor.textCursor()
            cursor.clearSelection()
            self.editor.setTextCursor(cursor)
            self.apply_format(scale=plan.scale)

    def set_searchable_only(self, on):
        """Switch between changing the page and only its searchable text."""
        if on == self.searchable_only or not self.on_scan:
            return
        text = self.text()
        self.searchable_only = on
        self._prepare()
        # Keep what was typed, in the look that now applies.
        self._set_runs([TextRun(text, **self._run_fields(base_style(self.block)))])
        self.editor.document().clearUndoRedoStacks()
        self.manual = self.align = self.spacing = None
        self.changed()
        self.panel.sync()

    # ------------------------------------------------------------- editing
    def _cursor_moved(self):
        if not self.closed and not self._loading and hasattr(self, "panel"):
            self.panel.sync()

    def _replan(self):
        try:
            self.plan = self._make_plan()
        except ValueError as exc:
            self.timer.stop()
            self.panel.set_status(str(exc), error=True)
            return False
        self._report()
        self.attach_if_shown()
        self.timer.start()
        return True

    def attach_if_shown(self):
        if self.proxy.scene() is not None:
            self._had_focus = False
            self.attach()
            self.editor.viewport().update()

    def _report(self):
        if self.plan.covers:
            self.panel.set_status("This text now runs into other text on the page.", shrink=True)
        elif self.plan.scale < 1:
            self.panel.set_status("The text was made a little smaller so it fits on the page.")
        else:
            self.panel.set_status("")

    def changed(self):
        if self.closed or self._loading:
            return
        self._replan()

    def flush(self):
        if self.closed:
            return True
        self.timer.stop()
        if self.state.revision != self.revision or not self.state.is_open:
            self.close()
            return False
        values = self.values()
        if values == self.last_values:
            return True
        started = time.monotonic()
        try:
            output = engine.replace_text(
                self.data, self.page_index, self.block, "", rect=self.manual, runs=self.runs(),
                lineheight=self.spacing, align=self.align, grow=True, fit=self.fit, look=self.look)
        except Exception as exc:
            self.panel.set_status(str(exc), error=True)
            return False
        self.applying = True
        try:
            if not self.has_undo:
                self.state.begin_edit()
                self.has_undo = True
            self.state.swap_doc_bytes(output)
            self.state.mark_modified()
            self.revision = self.state.revision
            self.last_values = values
        finally:
            self.applying = False
        # Large documents take longer to rebuild, so wait for a longer pause.
        self.timer.setInterval(min(2000, max(300, int((time.monotonic() - started) * 3000))))
        return True

    def finish(self):
        if not self.flush():
            self.window.right_panel.show()
            self.editor.setFocus()
            return False
        self.close()
        return True

    def cancel(self):
        revert = self.has_undo and self.state.revision == self.revision
        changed = revert or self.values() != self.last_values
        self.close()
        if revert:
            self.state.undo()
            if not self.was_modified:
                self.state.mark_saved()
        if changed and hasattr(self.window, "status"):
            self.window.status.showMessage("Text restored" + (". Redo (Ctrl+Y) brings your changes back." if revert else ""), 5000)

    def undo(self):
        """Undo typing one step at a time, then leave the paragraph unchanged."""
        if self.editor.document().isUndoAvailable():
            self.editor.undo()
            self.editor.setFocus()
        else:
            self.cancel()

    def redo(self):
        if self.editor.document().isRedoAvailable():
            self.editor.redo()
            self.editor.setFocus()

    def _document_changed(self):
        if not self.applying and self.state.revision != self.revision:
            # Undo, OCR and other tools invalidate the source coordinates.
            self.close()

    def _saved(self, modified):
        if not modified and not self.closed:
            # Autosave is a boundary: subsequent typing must undo to that save.
            self.has_undo = False
            self.was_modified = False
            self.revision = self.state.revision

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.timer.stop()
        self.editor._blink.stop()
        self.state.changed.disconnect(self._document_changed)
        self.state.modified_changed.disconnect(self._saved)
        self.canvas.inline_editor = None
        self.detach()
        self.proxy.hide()
        self.proxy.deleteLater()
        for item in (self._erased, self._preview):
            item.close()
        self._doc.close()
        if self.window.right_panel.canvas is self.canvas:
            self.window.right_panel.show_for_tool(self.canvas.tool)
        self.canvas.refresh_edit_hints()
        self.canvas.setFocus()
        self.deleteLater()

