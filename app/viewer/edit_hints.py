"""Show what can be edited while the Edit text tool is active."""
from __future__ import annotations

import fitz
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QPen
from PyQt6.QtWidgets import QGraphicsRectItem

from app.editor import paragraphs, scans


class EditHintsMixin:
    """Outlines every editable paragraph and highlights the one under the mouse."""

    MAX_OUTLINES = 400       # dense drawings would turn into a grid of boxes

    def init_edit_hints(self):
        self._paragraphs: dict[int, list] = {}
        self._outline_items: dict[int, list] = {}
        self._hover_item = None
        self._hover_key = None
        self._click_hint = None
        self.searchable_only = False     # "Correct OCR text" instead of the page

    # ------------------------------------------------------------- content
    def page_paragraphs(self, idx):
        found = self._paragraphs.get(idx)
        if found is None:
            found = []
            if self.state is not None and self.state.is_open and idx < self.state.page_count:
                try:
                    found = [b for b in paragraphs.text_blocks(self.state.doc[idx]) if b.supported]
                except Exception:
                    found = []
            self._paragraphs[idx] = found
        return found

    def paragraph_at(self, idx, scene_point):
        page = self.state.doc[idx]
        point = self._to_pdf(idx, scene_point) * page.derotation_matrix
        best = None
        for block in self.page_paragraphs(idx):
            slack = min(3.0, .3 * block.size)
            rect = fitz.Rect(block.rect) + (-slack, -slack, slack, slack)
            if rect.contains(point):
                key = (block.invisible, rect.get_area())
                if best is None or key < best[0]:
                    best = (key, block)
        return best[1] if best else None

    def _hint_rect(self, idx, rect, pad):
        slot = self._slots[idx]
        r = fitz.Rect(rect) * self.state.doc[idx].rotation_matrix
        z = self._zoom
        return QRectF(slot.rect.left() + r.x0 * z - pad, slot.rect.top() + r.y0 * z - pad,
                      r.width * z + 2 * pad, r.height * z + 2 * pad)

    # ------------------------------------------------------------- drawing
    def _forget_hint_items(self):
        """The scene deleted every item (see refresh)."""
        self._outline_items = {}
        self._hover_item = self._hover_key = None

    def clear_edit_hints(self):
        for items in self._outline_items.values():
            for item in items:
                self._drop(item)
        self._outline_items = {}
        self._set_hover(None, None)

    def _drop(self, item):
        try:
            if item is not None and item.scene():
                self._scene.removeItem(item)
        except RuntimeError:
            pass

    def refresh_edit_hints(self):
        self.clear_edit_hints()
        if self.tool == "edit_text":
            self._draw_outlines()

    def _draw_outlines(self):
        if self.tool != "edit_text" or not (self.state and self.state.is_open):
            return
        view = self.mapToScene(self.viewport().rect()).boundingRect()
        active = self.inline_editor
        for idx, slot in self._slots.items():
            if idx in self._outline_items:
                continue
            if not slot.rect.intersects(view):
                continue
            items = []
            blocks = self.page_paragraphs(idx)
            if len(blocks) <= self.MAX_OUTLINES:
                color = QColor("#2875E5")
                color.setAlpha(105)
                pen = QPen(color, 1, Qt.PenStyle.DotLine)
                pen.setCosmetic(True)
                for block in blocks:
                    if active and active.page_index == idx and fitz.Rect(active.rect).intersects(fitz.Rect(block.rect)):
                        continue
                    item = QGraphicsRectItem(self._hint_rect(idx, block.rect, 2))
                    item.setPen(pen)
                    item.setZValue(7)
                    item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
                    self._scene.addItem(item)
                    items.append(item)
            self._outline_items[idx] = items

    def _set_hover(self, idx, block):
        key = (idx, tuple(block.rect)) if block is not None else None
        if key == self._hover_key:
            return
        self._drop(self._hover_item)
        self._hover_item, self._hover_key = None, key
        if block is None:
            return
        fill = QColor("#2875E5")
        fill.setAlpha(26)
        item = QGraphicsRectItem(self._hint_rect(idx, block.rect, 3))
        pen = QPen(QColor("#2875E5"), 1.6)
        pen.setCosmetic(True)
        item.setPen(pen)
        item.setBrush(fill)
        item.setZValue(8)
        item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self._scene.addItem(item)
        self._hover_item = item

    def hover_edit_text(self, scene_point):
        """Highlight the paragraph a click would edit, and set the cursor."""
        if self.inline_editor:
            shape = self.inline_editor.cursor_shape(scene_point)
            if shape is not None:
                self._set_hover(None, None)
                self.viewport().setCursor(shape)
                return
        idx = self._page_at(scene_point)
        block = self.paragraph_at(idx, scene_point) if idx is not None else None
        self._set_hover(idx, block)
        self.viewport().setCursor(Qt.CursorShape.IBeamCursor if block is not None else Qt.CursorShape.ArrowCursor)

    # -------------------------------------------------------------- bubble
    def show_click_hint(self, scene_point, text, actions=()):
        from app.ui.notices import ClickHint
        if self._click_hint is None:
            self._click_hint = ClickHint(self.viewport())
        self._click_hint.show_at(self.mapFromScene(scene_point), text, actions)

    def hide_click_hint(self):
        if self._click_hint is not None:
            self._click_hint.hide()

    def scene_point(self, idx, point):
        """Unrotated page point → scene."""
        slot = self._slots[idx]
        p = fitz.Point(point) * self.state.doc[idx].rotation_matrix
        from PyQt6.QtCore import QPointF
        return QPointF(slot.rect.left() + p.x * self._zoom, slot.rect.top() + p.y * self._zoom)

    def is_scanned_page(self, idx):
        try:
            return scans.is_scanned(self.state.doc[idx])
        except Exception:
            return False
