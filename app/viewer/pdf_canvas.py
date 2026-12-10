"""The PDF rendering surface.

A :class:`QGraphicsView` that renders the active :class:`DocumentState` with
lazy per-page rasterisation (only visible pages keep a pixmap; far pages drop
back to a placeholder to bound memory). Pages are rasterised off the GUI
thread (:mod:`app.viewer.page_renderer`) with an LRU pixmap cache, so zooming
and scrolling stay responsive on heavy documents. Supports single / continuous
/ two-page view modes, fit/width/custom zoom, reading-mode color filters, live
search highlight overlays, text selection with the Select tool, and per-tool
mouse interaction for annotation, redaction and crop tools.
"""
from __future__ import annotations

import time
from collections import OrderedDict
from dataclasses import dataclass, field

import fitz
from PyQt6.QtCore import QEvent, QPointF, QRectF, Qt, pyqtSignal
from PyQt6.QtGui import (
    QColor,
    QImage,
    QPainter,
    QPen,
    QPixmap,
    QTransform,
)
from PyQt6.QtWidgets import (
    QApplication,
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsView,
    QMenu,
)

from app.editor import annotation_tools as annot
from app.state.document_state import DocumentState
from app.tools import measure
from app.utils import clipboard
from app.viewer import text_selection as textsel
from app.viewer.page_renderer import PageRenderThread, apply_reading_mode
from app.viewer.edit_hints import EditHintsMixin
from app.viewer.object_selection import ObjectSelectionMixin


class Tool:
    EDIT_TEXT = "edit_text"
    EDIT_IMAGE = "edit_image"
    SELECT = "select"
    HAND = "hand"
    ZOOM = "zoom"
    HIGHLIGHT = "highlight"
    UNDERLINE = "underline"
    STRIKE = "strike"
    NOTE = "note"
    PEN = "pen"
    RECT = "rect"
    ELLIPSE = "ellipse"
    LINE = "line"
    ARROW = "arrow"
    TEXTBOX = "textbox"
    ADD_TEXT = "add_text"          # Edit PDF ▸ Add text: real page text, typed in place
    LINK = "link"
    STAMP = "stamp"
    SIGN = "sign"
    ERASER = "eraser"
    REDACT = "redact"
    CROP = "crop"
    MEASURE = "measure"            # drag a line → distance readout + label
    MEASURE_AREA = "measure_area"  # drag a box → area/perimeter readout + label
    FORMFIELD = "formfield"        # drag a box → create an AcroForm field
    SNAPSHOT = "snapshot"          # drag a box → copy the region as an image
    # The rest of Acrobat's and Foxit's comment types.
    SQUIGGLY = "squiggly"              # squiggly underline under text
    AREA_HIGHLIGHT = "area_highlight"  # highlight a region (picture, table, scan)
    INSERT_TEXT = "insert_text"        # click: a caret holding text to insert
    REPLACE_TEXT = "replace_text"      # drag across text: strike it, give the new text
    CALLOUT = "callout"                # drag from the point to the box, then type
    CLOUD = "cloud"                    # click corners, double-click: cloudy outline
    POLYGON = "polygon"                # click corners, double-click: closed shape
    POLYLINE = "polyline"              # click points, double-click: open line
    ATTACH_FILE = "attach_file"        # click: embed a file in a paperclip comment


# Tools that drag out a rectangle. SIGN drags a box to pick the placement area,
# then the signature image is baked into it.
_RECT_TOOLS = {
    Tool.HIGHLIGHT, Tool.UNDERLINE, Tool.STRIKE, Tool.RECT, Tool.ELLIPSE,
    Tool.TEXTBOX, Tool.ADD_TEXT, Tool.LINK, Tool.REDACT, Tool.CROP, Tool.ZOOM, Tool.SIGN,
    Tool.MEASURE_AREA, Tool.FORMFIELD, Tool.SNAPSHOT, Tool.SQUIGGLY, Tool.AREA_HIGHLIGHT,
    Tool.REPLACE_TEXT,
}
_TEXT_TOOLS = {Tool.TEXTBOX, Tool.ADD_TEXT}
#: Tools whose color is the text color rather than the marking color.
_TEXT_COLOR_TOOLS = _TEXT_TOOLS | {Tool.CALLOUT}
_LINE_TOOLS = {Tool.LINE, Tool.ARROW, Tool.MEASURE, Tool.CALLOUT}
_CLICK_TOOLS = {Tool.NOTE, Tool.STAMP, Tool.ERASER, Tool.INSERT_TEXT, Tool.ATTACH_FILE}
#: Click the corners, then double-click or press Enter to finish.
_POLY_TOOLS = {Tool.CLOUD, Tool.POLYGON, Tool.POLYLINE}
#: Dragging these across text marks the words, as Acrobat's text tools do;
#: elsewhere they mark the dragged box.
_TEXT_MARKUP_TOOLS = {Tool.HIGHLIGHT, Tool.UNDERLINE, Tool.STRIKE, Tool.SQUIGGLY,
                      Tool.REPLACE_TEXT}


@dataclass
class _PageSlot:
    rect: QRectF                       # logical scene rect of the page
    bg: QGraphicsRectItem
    pix_item: QGraphicsPixmapItem | None = None
    overlays: list = field(default_factory=list)
    tile_rect: fitz.Rect | None = None  # page-coord region a tile render covers


class PdfCanvas(EditHintsMixin, ObjectSelectionMixin, QGraphicsView):
    page_changed = pyqtSignal(int)      # 0-based current page
    zoom_changed = pyqtSignal(float)    # effective zoom factor
    selection_made = pyqtSignal()       # a tool produced/changed content
    text_selection_changed = pyqtSignal(bool)   # a text selection exists / cleared
    measured = pyqtSignal(str)          # live/final measurement readout
    object_selected = pyqtSignal(object)
    link_edit_requested = pyqtSignal(object)

    PAGE_GAP = 18
    RENDER_BUFFER = 1                    # extra pages each side to keep rendered
    PIXMAP_CACHE_PAGES = 24              # LRU cap on cached page rasters
    PIXMAP_CACHE_BYTES = 256 * 1024 * 1024
    # Above this many device pixels a full-page raster is replaced by a tile
    # covering just the visible region (extreme zoom / very large pages).
    TILE_PIXEL_BUDGET = 16_000_000
    TILE_MARGIN = 256                    # scene px rendered beyond the viewport

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setBackgroundBrush(QColor("#11151F"))
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.SmartViewportUpdate)
        self.setDragMode(QGraphicsView.DragMode.NoDrag)
        self.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        self.state: DocumentState | None = None
        self._slots: dict[int, _PageSlot] = {}
        self._page_sizes: dict[int, tuple[float, float]] = {}
        self._zoom = 1.0
        self._zoom_mode = "fit_width"   # fit_page | fit_width | custom
        self._view_mode = "continuous"  # single | continuous | two_page
        self._reading_mode = "normal"   # normal | night | sepia | contrast
        self._current_page = 0
        self._search_hits: list[tuple[int, fitz.Rect]] = []
        self._active_hit = -1

        # Tool state
        self.tool = Tool.SELECT
        self.inline_editor = None
        # The on-page typing session: field_fill.FieldSession while filling a
        # form field, text_box_typing.TextBoxSession while typing a text box.
        self.field_editor = None
        self._space_pan = False    # Space held: temporary Hand tool
        # Rotate view (display only, as in Acrobat): the scene keeps pages
        # upright and the view transform turns them; layout compensates so
        # pages still flow downward on screen.
        self._view_rotation = 0
        self.init_edit_hints()
        self._last_press = (0.0, QPointF(), 0)   # time, place, click count
        self.annot_color = QColor("#F2D544")   # marking tools (highlight, shapes…)
        self.text_color = QColor("#1A1F2E")    # text box — readable near-black
        self.text_font = "helv"                # last-used text box font/size/align
        self.text_size = 14
        self.text_align = 0
        self.annot_width = 2.0
        self.annot_opacity = 1.0
        self._dragging = False
        self._drag_start = QPointF()
        self._temp_item = None
        self._ink_points: list[QPointF] = []
        self._ink_pressures: list[float] = []   # stylus pressure samples
        self._pending_redactions: dict[int, list[fitz.Rect]] = {}
        self.form_field_kind = "text"           # active kind for the FORMFIELD tool
        self._poly_points: list[QPointF] = []   # corners clicked so far (polygon tools)
        self._poly_page: int | None = None
        self._markup_drag = None                # (page, anchor) while marking text
        self.sign_kind = "signature"            # SIGN tool: "signature" or "initials"

        # Select-tool move state
        self._moving = False
        self._move_idx = 0
        self._move_annot = None
        self._move_image = None
        self._pressed_link = None
        self.init_object_selection()
        self._move_page = None                  # keep the grabbed annot's page alive
        self._move_start = QPointF()
        self._move_rect0 = QRectF()             # page-coord rect captured at grab

        # Text selection (Select tool)
        self._selecting = False                 # drag in progress
        self._sel_page: int | None = None
        self._sel_anchor: fitz.Point | None = None
        self._sel_words: list = []              # selected word tuples, reading order
        self._sel_items: list = []              # selection overlay items
        self._words_cache: dict[int, list] = {}  # page index -> word boxes

        # Background rasteriser + LRU pixmap cache. The worker renders from a
        # private snapshot; ``_doc_gen`` invalidates stale results/cache entries.
        self._doc_gen = 0
        self._sync_fallback = False             # snapshot failed → render inline
        self._pix_cache: OrderedDict[tuple, QPixmap] = OrderedDict()
        self._requested: dict[int, tuple] = {}  # page -> in-flight request params
        self._renderer = PageRenderThread(self)
        self._renderer.image_ready.connect(self._on_image_ready)
        self._renderer.start()

        # File drops are handled by the main window; don't swallow them here.
        self.setAcceptDrops(False)
        self.viewport().setAcceptDrops(False)

        # Touch: pinch-to-zoom.
        self.grabGesture(Qt.GestureType.PinchGesture)

        self.verticalScrollBar().valueChanged.connect(self._on_scroll)
        self.horizontalScrollBar().valueChanged.connect(self._on_scroll)
        self._background_color = QColor("#11151F")
        # Page-edge hairline. Dark theme keeps the original (near-invisible on the
        # dark canvas) black edge; light theme gets a soft gray so the white page
        # is defined. Derived from the canvas color so the themes stay separate.
        self._page_edge = QColor("#000000")

    def set_canvas_color(self, color) -> None:
        """Set the area-around-the-page color so it tracks the active theme
        (a dark void around the page looks wrong in light mode)."""
        self._background_color = QColor(color)
        self.setBackgroundBrush(self._background_color)
        self._page_edge = (QColor("#9AA6B8") if self._background_color.lightnessF() > 0.5
                           else QColor("#000000"))
        self.refresh()   # re-render pages so the new edge color takes effect

    # ----------------------------------------------------------- document
    def set_document(self, state: DocumentState | None) -> None:
        if self.inline_editor:
            self.inline_editor.close()
        if self.field_editor:
            self.field_editor.discard()
        if self.state is not None:
            try:
                self.state.changed.disconnect(self._on_content_changed)
                self.state.changed.disconnect(self.refresh)
                self.state.page_changed.disconnect(self._on_state_page)
            except Exception:
                pass
        self.state = state
        if state is not None:
            # Order matters: the renderer must get the new snapshot (and the
            # caches must drop) before refresh() requests page renders.
            state.changed.connect(self._on_content_changed)
            state.changed.connect(self.refresh)
            state.page_changed.connect(self._on_state_page)
        self._on_content_changed()
        self.refresh()

    def _on_content_changed(self) -> None:
        """Document content changed (open/edit/undo): drop derived caches and
        hand the renderer a fresh snapshot."""
        if self.field_editor:
            # Undo or another tool changed the form under the open field.
            self.field_editor.discard()
        self._words_cache.clear()
        self._paragraphs.clear()
        self._page_sizes.clear()
        self.hide_click_hint()
        self.cancel_interaction()
        self.clear_selection()
        self._doc_gen += 1
        self._pix_cache.clear()
        self._requested.clear()
        data = None
        if self.state is not None and self.state.is_open:
            # Cached per revision — begin_edit() has usually just paid for this
            # same serialization, so the stroke that got us here only pays once.
            data = self.state.snapshot()
        # No snapshot (rare) → render synchronously so pages still appear.
        self._sync_fallback = data is None and self.state is not None and self.state.is_open
        self._renderer.set_document(data, self._doc_gen)

    def shutdown(self) -> None:
        """Stop the background renderer (call before the canvas is destroyed)."""
        if self.inline_editor:
            self.inline_editor.close()
        if self.field_editor:
            self.field_editor.discard()
        try:
            self._renderer.stop()
        except Exception:
            pass

    def _on_state_page(self, index: int) -> None:
        self.go_to_page(index)

    # ------------------------------------------------------------- layout
    def refresh(self) -> None:
        if self.inline_editor:
            self.inline_editor.detach()
        if self.field_editor:
            # Zoom or resize rebuilds the scene: keep what was typed.
            self.field_editor.finish(deferred=True)
        self._scene.clear()
        self._slots.clear()
        self._forget_hint_items()
        # scene.clear() deletes any temp/preview/selection item; drop the
        # stale references. A half-drawn polygon's points are scene positions
        # the new layout no longer matches.
        self._temp_item = None
        self._poly_points, self._poly_page = [], None
        self._markup_drag = None
        self._sel_items = []
        self._object_items = []
        if not self.state or not self.state.page_count:
            self._current_page = 0
            self._scene.setSceneRect(0, 0, 10, 10)
            return
        doc = self.state.doc
        self._current_page = min(self._current_page, doc.page_count - 1)
        self._resolve_zoom()
        gap = self.PAGE_GAP
        # Lay pages out in screen ("view") space, then place each in the scene
        # through the inverse view rotation, so a rotated view still scrolls down.
        to_scene = self._view_transform().inverted()[0]
        y = gap
        max_w = 0.0
        pair = self._view_mode == "two_page"
        single = self._view_mode == "single"
        i = self._current_page if single else 0
        n = i + 1 if single else doc.page_count
        while i < n:
            if pair:
                idxs = [i] if i + 1 >= n else [i, i + 1]
            else:
                idxs = [i]
            row_h = 0.0
            row_w = 0.0
            sizes = []
            for idx in idxs:
                pw, ph = self._display_size(idx)
                w, h = pw * self._zoom, ph * self._zoom
                sizes.append((w, h))
                row_h = max(row_h, h)
                row_w += w
            row_w += gap * (len(idxs) - 1)
            x = -row_w / 2
            for k, idx in enumerate(idxs):
                w, h = sizes[k]
                rect = to_scene.mapRect(QRectF(x, y, w, h))
                bg = self._scene.addRect(
                    rect, QPen(self._page_edge, 0), QColor("#FFFFFF")
                )
                bg.setZValue(0)
                self._slots[idx] = _PageSlot(rect=rect, bg=bg)
                x += w + gap
            y += row_h + gap
            max_w = max(max_w, row_w)
            i += len(idxs)
        self._scene.setSceneRect(to_scene.mapRect(QRectF(-max_w / 2 - gap, 0, max_w + 2 * gap, y)))
        self._update_visible()
        self._draw_search_overlays()
        self._draw_selection_overlays()
        self.draw_object_selection()
        if self.inline_editor:
            self.inline_editor.attach()
        self._draw_outlines()
        self.zoom_changed.emit(self._zoom)

    def _page_size(self, index: int) -> tuple[float, float]:
        # Rotation, crop and UserUnit are already applied by MuPDF. Zoom and
        # window resizes can reuse these dimensions until the document changes.
        if index not in self._page_sizes:
            rect = self.state.doc[index].rect
            self._page_sizes[index] = (rect.width, rect.height)
        return self._page_sizes[index]

    def _display_size(self, index: int) -> tuple[float, float]:
        """Page size as shown on screen, after Rotate view."""
        w, h = self._page_size(index)
        return (h, w) if self._view_rotation in (90, 270) else (w, h)

    def _view_transform(self) -> QTransform:
        return QTransform().rotate(self._view_rotation)

    def rotate_view(self, degrees: int) -> None:
        """Turn the display by *degrees* (±90). The document is not changed."""
        page = self._current_page
        self._view_rotation = (self._view_rotation + degrees) % 360
        self.setTransform(self._view_transform())
        self.refresh()
        self.go_to_page(page)

    @property
    def view_rotation(self) -> int:
        return self._view_rotation

    def _resolve_zoom(self) -> None:
        if not self.state or not self.state.is_open:
            return
        # Base fit calculations on the available frame. Using the current
        # viewport lets a vertical scrollbar change the zoom that showed it.
        vp = self.maximumViewportSize()
        index = min(self._current_page, self.state.page_count - 1)
        pw, ph = self._display_size(index)
        gap = 0
        if self._view_mode == "two_page":
            first = index - index % 2
            if first + 1 < self.state.page_count:
                left, right = self._display_size(first), self._display_size(first + 1)
                pw, ph = left[0] + right[0], max(left[1], right[1])
                gap = self.PAGE_GAP
        if pw <= 0 or ph <= 0:
            self._zoom = 1.0
            return
        margin = 40
        avail_w = max(vp.width() - margin - gap, 100)
        if self._view_mode != "single" or (
                self._zoom_mode == "fit_width" and ph * avail_w / pw + self.PAGE_GAP * 2 > vp.height()):
            avail_w = max(avail_w - self.verticalScrollBar().sizeHint().width(), 100)
        if self._zoom_mode == "fit_width":
            self._zoom = avail_w / pw
        elif self._zoom_mode == "fit_page":
            avail_h = max(vp.height() - margin, 100)
            self._zoom = min(avail_w / pw, avail_h / ph)
        # custom: keep self._zoom as-is
        self._zoom = max(0.1, min(self._zoom, 8.0))

    # ----------------------------------------------------------- rendering
    def _active_rect(self) -> QRectF:
        view_rect = self.mapToScene(self.viewport().rect()).boundingRect()
        if self._view_rotation:
            # Pages flow along a scene axis that depends on the rotation.
            buffer = max(view_rect.width(), view_rect.height())
            return view_rect.adjusted(-buffer, -buffer, buffer, buffer)
        buffer = view_rect.height()
        return view_rect.adjusted(0, -buffer, 0, buffer)

    def _update_visible(self) -> None:
        if not self.state or not self.state.is_open:
            return
        view_rect = self.mapToScene(self.viewport().rect()).boundingRect()
        active = self._active_rect()
        dpr = self.devicePixelRatioF() or 1.0
        visible: list[int] = []
        for idx, slot in self._slots.items():
            if slot.rect.intersects(active):
                visible.append(idx)
                # Tiled pages re-check coverage on every scroll.
                if slot.pix_item is None or slot.tile_rect is not None:
                    self._render_page(idx, slot, dpr)
            elif slot.pix_item is not None:
                self._scene.removeItem(slot.pix_item)
                slot.pix_item = None
                slot.tile_rect = None
                self._requested.pop(idx, None)
        # Warm the cache for the next page in reading direction.
        if visible and not self._sync_fallback:
            self._prefetch(max(visible) + 1, dpr)
        self._detect_current_page(view_rect)

    def _cache_key(self, idx: int, zoom: float, dpr: float) -> tuple:
        return (idx, round(zoom, 4), round(dpr, 3), self._reading_mode, self._doc_gen)

    @staticmethod
    def _pixmap_bytes(qpix: QPixmap) -> int:
        return qpix.width() * qpix.height() * 4

    def _cache_put(self, key: tuple, qpix: QPixmap) -> None:
        self._pix_cache[key] = qpix
        self._pix_cache.move_to_end(key)
        total = sum(self._pixmap_bytes(p) for p in self._pix_cache.values())
        while len(self._pix_cache) > 1 and (
                len(self._pix_cache) > self.PIXMAP_CACHE_PAGES
                or total > self.PIXMAP_CACHE_BYTES):
            _, old = self._pix_cache.popitem(last=False)
            total -= self._pixmap_bytes(old)

    def _full_raster_pixels(self, slot: _PageSlot, dpr: float) -> float:
        return (slot.rect.width() * dpr) * (slot.rect.height() * dpr)

    def _render_page(self, idx: int, slot: _PageSlot, dpr: float) -> None:
        if (self._full_raster_pixels(slot, dpr) > self.TILE_PIXEL_BUDGET
                and not self._sync_fallback):
            self._render_tile(idx, slot, dpr)
            return
        key = self._cache_key(idx, self._zoom, dpr)
        qpix = self._pix_cache.get(key)
        if qpix is not None:
            self._pix_cache.move_to_end(key)
            self._set_page_pixmap(slot, qpix, scale=1.0)
            slot.tile_rect = None
            return
        if self._sync_fallback:
            self._render_page_sync(idx, slot, dpr)
            return
        req = key[1:] + (None,)
        if self._requested.get(idx) != req:
            self._requested[idx] = req
            self._renderer.request(idx, self._zoom, dpr, self._reading_mode,
                                   self._doc_gen)
        if slot.pix_item is None:
            self._set_preview_pixmap(idx, slot)

    def _render_tile(self, idx: int, slot: _PageSlot, dpr: float) -> None:
        """Render only the visible part of an oversized page raster."""
        view = self.mapToScene(self.viewport().rect()).boundingRect()
        needed = view.intersected(slot.rect)
        if needed.isEmpty():
            return
        # Already covered by the current tile? Nothing to do.
        need_page = fitz.Rect(
            (needed.left() - slot.rect.left()) / self._zoom,
            (needed.top() - slot.rect.top()) / self._zoom,
            (needed.right() - slot.rect.left()) / self._zoom,
            (needed.bottom() - slot.rect.top()) / self._zoom,
        )
        if (slot.tile_rect is not None and slot.pix_item is not None
                and slot.tile_rect.contains(need_page)):
            return
        expanded = needed.adjusted(-self.TILE_MARGIN, -self.TILE_MARGIN,
                                   self.TILE_MARGIN, self.TILE_MARGIN
                                   ).intersected(slot.rect)
        clip = (
            (expanded.left() - slot.rect.left()) / self._zoom,
            (expanded.top() - slot.rect.top()) / self._zoom,
            (expanded.right() - slot.rect.left()) / self._zoom,
            (expanded.bottom() - slot.rect.top()) / self._zoom,
        )
        req = self._cache_key(idx, self._zoom, dpr)[1:] + (clip,)
        if self._requested.get(idx) != req:
            self._requested[idx] = req
            self._renderer.request(idx, self._zoom, dpr, self._reading_mode,
                                   self._doc_gen, clip=clip)
        if slot.pix_item is None:
            self._set_preview_pixmap(idx, slot)

    def _prefetch(self, idx: int, dpr: float) -> None:
        slot = self._slots.get(idx)
        if slot is None or self._full_raster_pixels(slot, dpr) > self.TILE_PIXEL_BUDGET:
            return
        key = self._cache_key(idx, self._zoom, dpr)
        if key in self._pix_cache:
            return
        req = key[1:] + (None,)
        if self._requested.get(idx) != req:
            self._requested[idx] = req
            self._renderer.request(idx, self._zoom, dpr, self._reading_mode,
                                   self._doc_gen)

    def _set_page_pixmap(self, slot: _PageSlot, qpix: QPixmap, scale: float) -> None:
        if slot.pix_item is not None:
            self._scene.removeItem(slot.pix_item)
        item = QGraphicsPixmapItem(qpix)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        item.setPos(slot.rect.topLeft())
        if scale != 1.0:
            item.setScale(scale)
        item.setZValue(1)
        self._scene.addItem(item)
        slot.pix_item = item

    def _set_tile_pixmap(self, slot: _PageSlot, qpix: QPixmap, clip: tuple) -> None:
        if slot.pix_item is not None:
            self._scene.removeItem(slot.pix_item)
        item = QGraphicsPixmapItem(qpix)
        item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        item.setPos(slot.rect.left() + clip[0] * self._zoom,
                    slot.rect.top() + clip[1] * self._zoom)
        item.setZValue(1)
        self._scene.addItem(item)
        slot.pix_item = item
        slot.tile_rect = fitz.Rect(*clip)

    def _set_preview_pixmap(self, idx: int, slot: _PageSlot) -> None:
        """While the real render is in flight, show the nearest-zoom cached
        raster scaled to fit (instant feedback when zooming); otherwise the
        page keeps its white placeholder."""
        best = None
        for (i, z, _d, mode, gen), qpix in self._pix_cache.items():
            if i == idx and mode == self._reading_mode and gen == self._doc_gen:
                if best is None or abs(z - self._zoom) < abs(best[0] - self._zoom):
                    best = (z, qpix)
        if best is None:
            return
        z, qpix = best
        if z <= 0:
            return
        self._set_page_pixmap(slot, qpix, scale=self._zoom / z)

    def _on_image_ready(self, idx: int, zoom: float, dpr: float, mode: str,
                        gen: int, img: QImage, clip: object) -> None:
        if img.isNull():
            self._requested.pop(idx, None)   # failed render — allow a retry
            return
        if gen != self._doc_gen:
            return
        key = (idx, round(zoom, 4), round(dpr, 3), mode, gen)
        qpix = QPixmap.fromImage(img)
        qpix.setDevicePixelRatio(dpr)
        if self._requested.get(idx) == key[1:] + (clip,):
            self._requested.pop(idx, None)
        if clip is not None:
            # Tile renders are not cached (they change with every scroll).
            if key != self._cache_key(idx, self._zoom, dpr):
                return
            slot = self._slots.get(idx)
            if slot is not None and slot.rect.intersects(self._active_rect()):
                self._set_tile_pixmap(slot, qpix, tuple(clip))
            return
        self._cache_put(key, qpix)
        # Stale zoom/mode: keep it cached (it feeds previews) but don't show it.
        if key != self._cache_key(idx, self._zoom, dpr):
            return
        slot = self._slots.get(idx)
        if slot is not None and slot.rect.intersects(self._active_rect()):
            self._set_page_pixmap(slot, qpix, scale=1.0)
            slot.tile_rect = None

    def _render_page_sync(self, idx: int, slot: _PageSlot, dpr: float) -> None:
        """Inline fallback when no document snapshot could be taken."""
        try:
            page = self.state.doc[idx]
            matrix = fitz.Matrix(self._zoom * dpr, self._zoom * dpr)
            pix = page.get_pixmap(matrix=matrix, alpha=False)
            img = QImage(
                pix.samples, pix.width, pix.height, pix.stride,
                QImage.Format.Format_RGB888,
            ).copy()
            if self._reading_mode != "normal":
                apply_reading_mode(img, self._reading_mode)
            qpix = QPixmap.fromImage(img)
            qpix.setDevicePixelRatio(dpr)
            self._set_page_pixmap(slot, qpix, scale=1.0)
        except Exception:
            pass  # a render failure should never crash the viewer

    # ----------------------------------------------------------- navigation
    def _on_scroll(self) -> None:
        self.hide_click_hint()
        self._update_visible()
        self._draw_outlines()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        if self._zoom_mode in ("fit_width", "fit_page"):
            self.refresh()
        else:
            self._update_visible()

    def _detect_current_page(self, view_rect: QRectF) -> None:
        to_view = self._view_transform()   # compare positions as seen on screen
        center_y = to_view.map(view_rect.center()).y()
        best, best_d = self._current_page, float("inf")
        for idx, slot in self._slots.items():
            d = abs(to_view.map(slot.rect.center()).y() - center_y)
            if d < best_d or (d == best_d and idx == self._current_page):
                best_d, best = d, idx
        if best != self._current_page:
            self._current_page = best
            self.page_changed.emit(best)

    def go_to_page(self, index: int, emit: bool = True) -> None:
        if not self.state or not 0 <= index < self.state.page_count:
            return
        if self._view_mode == "single" and index not in self._slots:
            self._current_page = index
            self.refresh()
        if index not in self._slots:
            return
        slot = self._slots[index]
        # Scroll so the page top sits at the top of the viewport. (ensureVisible
        # scrolls *minimally*, which left the target page's top strip at the
        # bottom edge when navigating forward — showing the previous page.)
        # Worked out on screen, so it also holds for a rotated view.
        vp_h = self.viewport().height()
        to_view = self._view_transform()
        shown = to_view.mapRect(slot.rect)
        target = QPointF(shown.center().x(), shown.top() - self.PAGE_GAP / 2 + vp_h / 2)
        self.centerOn(to_view.inverted()[0].map(target))
        self._current_page = index
        if emit:
            self.page_changed.emit(index)
        self._update_visible()

    @property
    def current_page(self) -> int:
        return self._current_page

    # --------------------------------------------------------------- zoom
    def set_zoom(self, zoom: float) -> None:
        self._zoom = max(0.1, min(zoom, 8.0))
        self._zoom_mode = "custom"
        self.refresh()

    def zoom_in(self) -> None:
        self.set_zoom(self._zoom * 1.2)

    def zoom_out(self) -> None:
        self.set_zoom(self._zoom / 1.2)

    def set_zoom_mode(self, mode: str) -> None:
        self._zoom_mode = mode
        self.refresh()

    def _zoom_to_rect(self, idx: int, rect: QRectF) -> None:
        """Zoom so a dragged region fills the viewport, and centre on it."""
        viewport = self.viewport()
        if rect.width() < 3 or rect.height() < 3:
            return
        # Capture the target in page space first: set_zoom() rebuilds the scene,
        # which invalidates these scene coordinates.
        centre = self._to_pdf(idx, rect.center())
        shown = self._view_transform().mapRect(rect)
        factor = min(viewport.width() / shown.width(),
                     viewport.height() / shown.height())
        self.set_zoom(self._zoom * factor)
        slot = self._slots.get(idx)
        if slot is not None:
            self.centerOn(slot.rect.left() + centre.x * self._zoom,
                          slot.rect.top() + centre.y * self._zoom)
            self._update_visible()

    @property
    def zoom(self) -> float:
        return self._zoom

    @property
    def zoom_mode(self) -> str:
        return self._zoom_mode

    def set_view_mode(self, mode: str) -> None:
        page = self._current_page
        self._view_mode = mode
        self.refresh()
        self.go_to_page(page)

    @property
    def view_mode(self) -> str:
        return self._view_mode

    def set_reading_mode(self, mode: str) -> None:
        self._reading_mode = mode
        self.refresh()

    @property
    def reading_mode(self) -> str:
        return self._reading_mode

    # ------------------------------------------------------------- search
    def set_search_hits(self, hits: list[tuple[int, fitz.Rect]], active: int = -1) -> None:
        self._search_hits = hits
        self._active_hit = active
        self._draw_search_overlays()

    def clear_search_hits(self) -> None:
        self.set_search_hits([], -1)

    def _draw_search_overlays(self) -> None:
        for slot in self._slots.values():
            for ov in slot.overlays:
                if ov.scene():
                    self._scene.removeItem(ov)
            slot.overlays.clear()
        for hi, (page_idx, rect) in enumerate(self._search_hits):
            slot = self._slots.get(page_idx)
            if not slot:
                continue
            rect = rect * self.state.doc[page_idx].rotation_matrix
            scene_rect = QRectF(
                slot.rect.left() + rect.x0 * self._zoom,
                slot.rect.top() + rect.y0 * self._zoom,
                rect.width * self._zoom,
                rect.height * self._zoom,
            )
            color = QColor("#F5A623") if hi == self._active_hit else QColor("#4A90D9")
            color.setAlpha(90 if hi != self._active_hit else 140)
            item = self._scene.addRect(scene_rect, QPen(Qt.PenStyle.NoPen), color)
            item.setZValue(5)
            slot.overlays.append(item)

    def center_on_hit(self, page_idx: int, rect: fitz.Rect) -> None:
        slot = self._slots.get(page_idx)
        if not slot:
            self.go_to_page(page_idx)
            slot = self._slots.get(page_idx)
            if not slot:
                return
        rect = rect * self.state.doc[page_idx].rotation_matrix
        cx = slot.rect.left() + (rect.x0 + rect.width / 2) * self._zoom
        cy = slot.rect.top() + (rect.y0 + rect.height / 2) * self._zoom
        self.centerOn(cx, cy)
        self._update_visible()

    # --------------------------------------------------------------- tools
    def set_tool(self, tool: str) -> None:
        if self.inline_editor and tool != Tool.EDIT_TEXT:
            if not self.inline_editor.finish():
                return
        if self.field_editor:
            self.field_editor.finish(deferred=True)
        self.cancel_interaction()
        self.tool = tool
        self.searchable_only = False
        self.hide_click_hint()
        self.clear_selection()
        self.refresh_edit_hints()
        self._space_pan = False
        self._apply_tool_cursor()

    def _apply_tool_cursor(self) -> None:
        """Drag mode and cursor for the current tool."""
        tool = self.tool
        if tool == Tool.HAND:
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        elif tool in (Tool.SELECT, Tool.EDIT_TEXT):
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        else:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.viewport().setCursor(Qt.CursorShape.CrossCursor)

    # Hold Space to pan with any tool, as in Acrobat and Foxit.
    def _begin_space_pan(self) -> None:
        self._space_pan = True
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)

    def _end_space_pan(self) -> None:
        if self._space_pan:
            self._space_pan = False
            self._apply_tool_cursor()

    def keyReleaseEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat() and self._space_pan:
            self._end_space_pan()
            event.accept()
            return
        super().keyReleaseEvent(event)

    def focusOutEvent(self, event) -> None:
        self._end_space_pan()
        super().focusOutEvent(event)

    def color_for_tool(self, tool: str) -> QColor:
        """The active color a given tool should use. Text boxes keep their own
        (readable) color independent of the marking-tool color."""
        return QColor(self.text_color if tool in _TEXT_COLOR_TOOLS else self.annot_color)

    def set_color_for_tool(self, tool: str, color) -> None:
        if tool in _TEXT_COLOR_TOOLS:
            self.text_color = QColor(color)
        else:
            self.annot_color = QColor(color)

    def _page_at(self, scene_pt: QPointF) -> int | None:
        for idx, slot in self._slots.items():
            if slot.rect.contains(scene_pt):
                return idx
        return None

    def _to_pdf(self, idx: int, scene_pt: QPointF) -> fitz.Point:
        slot = self._slots[idx]
        px = (scene_pt.x() - slot.rect.left()) / self._zoom
        py = (scene_pt.y() - slot.rect.top()) / self._zoom
        return fitz.Point(px, py)

    # ------------------------------------------------------- touch / stylus
    def event(self, e) -> bool:
        if e.type() == QEvent.Type.Gesture:
            pinch = e.gesture(Qt.GestureType.PinchGesture)
            if pinch is not None:
                factor = pinch.scaleFactor()
                if abs(factor - 1.0) > 0.01:
                    self.set_zoom(self._zoom * factor)
                e.accept()
                return True
        return super().event(e)

    def viewportEvent(self, e) -> bool:
        # Stylus/Windows-Ink input drives the pen tool directly, with pressure.
        if e.type() in (QEvent.Type.TabletPress, QEvent.Type.TabletMove,
                        QEvent.Type.TabletRelease):
            if self._handle_tablet(e):
                e.accept()
                return True
        return super().viewportEvent(e)

    def _handle_tablet(self, e) -> bool:
        if self.tool != Tool.PEN or not (self.state and self.state.is_open):
            return False   # other tools use the synthesized mouse events
        scene_pt = self.mapToScene(e.position().toPoint())
        if e.type() == QEvent.Type.TabletPress:
            if self._page_at(scene_pt) is None:
                return False
            self._dragging = True
            self._drag_start = scene_pt
            self._ink_points = [scene_pt]
            self._ink_pressures = [e.pressure()]
            return True
        if e.type() == QEvent.Type.TabletMove and self._dragging:
            self._ink_points.append(scene_pt)
            self._ink_pressures.append(e.pressure())
            self._draw_temp_ink()
            return True
        if e.type() == QEvent.Type.TabletRelease and self._dragging:
            self._dragging = False
            self._clear_temp()
            idx = self._page_at(self._drag_start)
            if idx is None:
                idx = self._page_at(scene_pt)
            if idx is not None:
                self._commit_ink(idx)
            return True
        return False

    # ---------------------------------------------------- keyboard handling
    def keyPressEvent(self, event) -> None:
        """Left/Right step through pages, which the shortcuts dialog promises.

        Only when the page already fits the viewport width — once the user has
        zoomed in far enough to scroll sideways, the arrows must keep panning.
        """
        if self.inline_editor or self.field_editor:
            super().keyPressEvent(event)   # typing goes to the open editor
            return
        key = event.key()
        if key == Qt.Key.Key_Space and not event.modifiers():
            if not event.isAutoRepeat() and self.tool != Tool.HAND:
                self._begin_space_pan()
            event.accept(); return
        if self._poly_points:
            # Enter finishes the shape, Backspace takes back a corner, Esc drops it.
            if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.finish_poly()
                event.accept(); return
            if key == Qt.Key.Key_Backspace:
                self._poly_points.pop()
                self._draw_temp_poly()
                event.accept(); return
            if key == Qt.Key.Key_Escape:
                self.cancel_poly()
                event.accept(); return
        if key == Qt.Key.Key_Escape:
            self.set_tool(Tool.SELECT)
            event.accept(); return
        if (self.selected_object and key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace)
                and not event.modifiers()):
            # As in Acrobat and Foxit: select a comment, link or image, press Delete.
            self.delete_selected_object()
            event.accept(); return
        if self.selected_object and key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down):
            step = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            dx, dy = {Qt.Key.Key_Left:(-step,0), Qt.Key.Key_Right:(step,0), Qt.Key.Key_Up:(0,-step), Qt.Key.Key_Down:(0,step)}[key]
            self.apply_object_rect(self._translated_rect(QPointF(dx*self._zoom,dy*self._zoom)))
            event.accept(); return
        if key in (Qt.Key.Key_Left, Qt.Key.Key_Right) and not event.modifiers():
            # Compare widths rather than the scroll range: QGraphicsView keeps a
            # small non-zero range from centring even when nothing can pan.
            if self._view_transform().mapRect(self.sceneRect()).width() <= self.viewport().width():
                step = 2 if self._view_mode == "two_page" else 1
                target = self._current_page + (-step if key == Qt.Key.Key_Left else step)
                if self.state and 0 <= target < self.state.page_count:
                    self.go_to_page(target)
                event.accept()
                return
        super().keyPressEvent(event)

    # ------------------------------------------------------- mouse handling
    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y() > 0:
                self.zoom_in()
            else:
                self.zoom_out()
            event.accept()
            return
        if self._view_mode == "single" and self.state:
            bar = self.verticalScrollBar()
            dy = event.angleDelta().y()
            if dy < 0 and bar.value() == bar.maximum() and self._current_page + 1 < self.state.page_count:
                self.go_to_page(self._current_page + 1)
                event.accept()
                return
            if dy > 0 and bar.value() == bar.minimum() and self._current_page > 0:
                self.go_to_page(self._current_page - 1)
                bar.setValue(bar.maximum())
                event.accept()
                return
        super().wheelEvent(event)

    def _count_clicks(self, event) -> int:
        """1, 2 or 3 for a single, double or triple click."""
        when, where, count = self._last_press
        now, point = time.monotonic(), event.position()
        if event.type() == QEvent.Type.MouseButtonDblClick:
            count = 2
        else:
            near = (point - where).manhattanLength() <= QApplication.startDragDistance()
            quick = now - when <= QApplication.doubleClickInterval() / 1000
            count = 3 if count == 2 and near and quick else 1
        self._last_press = (now, QPointF(point), count)
        return count

    def mousePressEvent(self, event) -> None:
        self.hide_click_hint()
        if self.field_editor:
            point = self.mapToScene(event.position().toPoint())
            if self.field_editor.contains(point):
                super().mousePressEvent(event)   # caret placement in the field
                return
            typing_text_box = hasattr(self.field_editor, "apply_style")
            if not self.field_editor.finish():
                return   # a field rule rejected the value; it stays open
            if typing_text_box:
                return   # this click only finishes the text box, as in Acrobat
        if self._space_pan:
            super().mousePressEvent(event)   # Space held: drag to pan
            return
        clicks = self._count_clicks(event) if event.button() == Qt.MouseButton.LeftButton else 1
        if self.inline_editor:
            point = self.mapToScene(event.position().toPoint())
            if event.button() == Qt.MouseButton.LeftButton:
                handle = self.inline_editor.handle_at(point)
                if handle:
                    self.inline_editor.begin_drag(handle, point)
                    return
            if self.inline_editor.contains(point):
                if event.button() == Qt.MouseButton.LeftButton:
                    self.inline_editor.begin_selection(point, clicks=clicks,
                        extend=bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
                else:
                    super().mousePressEvent(event)
                return
            if event.button() == Qt.MouseButton.LeftButton and not self.inline_editor.finish():
                return
        if event.button() == Qt.MouseButton.LeftButton and self.tool == Tool.SELECT:
            point = self.mapToScene(event.position().toPoint())
            if self.begin_object_resize(point): return
            if event.modifiers() & Qt.KeyboardModifier.AltModifier:
                idx = self._page_at(point)
                if idx is not None and self.begin_object_drag(idx, point, include_links=True): return
        if event.button() == Qt.MouseButton.LeftButton and self.tool in (Tool.SELECT, Tool.HAND):
            # Click a form field to fill it, as in Acrobat and Foxit.
            point = self.mapToScene(event.position().toPoint())
            if self.begin_field_fill(point):
                return
        if event.button() == Qt.MouseButton.LeftButton and self.tool in (Tool.SELECT, Tool.HAND, Tool.LINK):
            point = self.mapToScene(event.position().toPoint())
            link = self._link_at(point)
            if link is not None:
                self._pressed_link = (link, point)
                return
        if self.tool == Tool.HAND or event.button() != Qt.MouseButton.LeftButton:
            super().mousePressEvent(event)
            return
        scene_pt = self.mapToScene(event.position().toPoint())
        idx = self._page_at(scene_pt)
        if self.tool in (Tool.EDIT_TEXT, Tool.EDIT_IMAGE):
            if idx is not None:
                point = self._to_pdf(idx, scene_pt) * self.state.doc[idx].derotation_matrix
                self.content_edit_requested.emit(idx, point, "text" if self.tool == Tool.EDIT_TEXT else "image")
                if self.inline_editor:
                    self.inline_editor.begin_selection(scene_pt, clicks=clicks)
            return
        if self.tool == Tool.SELECT:
            # Grab and move a placed element; otherwise start a text selection.
            self.clear_selection()
            if idx is not None and self._begin_move(idx, scene_pt):
                return
            if idx is not None:
                self._begin_text_selection(idx, scene_pt)
                return
            super().mousePressEvent(event)
            return
        if idx is None:
            return
        if self.tool in _POLY_TOOLS:
            self._add_poly_point(idx, scene_pt)
            return
        if self.tool in _TEXT_MARKUP_TOOLS and self._begin_markup_drag(idx, scene_pt):
            return
        self._dragging = True
        self._drag_start = scene_pt
        if self.tool == Tool.PEN:
            self._ink_points = [scene_pt]
        elif self.tool in _CLICK_TOOLS:
            self._handle_click_tool(idx, scene_pt)
            self._dragging = False

    def mouseMoveEvent(self, event) -> None:
        if self.field_editor and (event.buttons() & Qt.MouseButton.LeftButton) and \
                self.field_editor.contains(self.mapToScene(event.position().toPoint())):
            super().mouseMoveEvent(event)   # drag-select inside the field
            return
        if self._space_pan:
            super().mouseMoveEvent(event)
            return
        if self.tool == Tool.EDIT_TEXT:
            point = self.mapToScene(event.position().toPoint())
            if self.inline_editor and self.inline_editor.dragging:
                self.inline_editor.drag_to(point)
                return
            if not (self.inline_editor and self.inline_editor._anchor is not None):
                self.hover_edit_text(point)
        if self.inline_editor:
            if self.inline_editor._anchor is not None:
                self.inline_editor.extend_selection(self.mapToScene(event.position().toPoint()))
            return
        if self._resize_corner is not None:
            self.preview_object_resize(self.mapToScene(event.position().toPoint()), bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            return
        if self._pressed_link is not None:
            point = self.mapToScene(event.position().toPoint())
            _, start = self._pressed_link
            if (point-start).manhattanLength() > 4 / self._zoom:
                self._pressed_link = None
                idx = self._page_at(start)
                if self.tool == Tool.SELECT and idx is not None:
                    self.clear_selection()
                    self._begin_text_selection(idx, start)
                    self._extend_text_selection(point)
            return
        if self._moving:
            scene_pt = self.mapToScene(event.position().toPoint())
            self._draw_move_overlay(scene_pt - self._move_start)
            return
        if self._selecting:
            self._extend_text_selection(self.mapToScene(event.position().toPoint()))
            return
        if self._markup_drag is not None:
            self._extend_markup_drag(self.mapToScene(event.position().toPoint()))
            return
        if self._poly_points and self.tool in _POLY_TOOLS:
            self._draw_temp_poly(self.mapToScene(event.position().toPoint()))
        if not self._dragging:
            if self.tool in (Tool.SELECT, Tool.HAND, Tool.LINK):
                self._update_hover_cursor(self.mapToScene(event.position().toPoint()))
            super().mouseMoveEvent(event)
            return
        scene_pt = self.mapToScene(event.position().toPoint())
        if self.tool == Tool.PEN:
            self._ink_points.append(scene_pt)
            self._draw_temp_ink()
        elif self.tool in _RECT_TOOLS:
            self._draw_temp_rect(QRectF(self._drag_start, scene_pt).normalized())
            if self.tool == Tool.MEASURE_AREA:
                self._emit_live_area(scene_pt)
        elif self.tool in _LINE_TOOLS:
            self._draw_temp_line(self._drag_start, scene_pt)
            if self.tool == Tool.MEASURE:
                self._emit_live_distance(scene_pt)

    def mouseReleaseEvent(self, event) -> None:
        if self.field_editor and self.field_editor.contains(self.mapToScene(event.position().toPoint())):
            super().mouseReleaseEvent(event)
            return
        if self._space_pan:
            super().mouseReleaseEvent(event)
            return
        if self.inline_editor:
            if self.inline_editor.dragging:
                self.inline_editor.end_drag()
            elif self.inline_editor._anchor is not None:
                self.inline_editor.extend_selection(self.mapToScene(event.position().toPoint()), released=True)
            else:
                super().mouseReleaseEvent(event)
            return
        if self._resize_corner is not None:
            self.finish_object_resize(); return
        if self._pressed_link is not None:
            link, start = self._pressed_link
            self._pressed_link = None
            point = self.mapToScene(event.position().toPoint())
            if (point-start).manhattanLength() <= 4 / self._zoom:
                self.link_activated.emit(link)
            return
        if self._moving:
            self._finish_move(self.mapToScene(event.position().toPoint()))
            return
        if self._selecting:
            self._finish_text_selection()
            return
        if self._markup_drag is not None:
            self._finish_markup_drag(self.mapToScene(event.position().toPoint()))
            return
        if not self._dragging:
            super().mouseReleaseEvent(event)
            return
        self._dragging = False
        scene_pt = self.mapToScene(event.position().toPoint())
        self._clear_temp()
        # Page 0 is falsy — an ``or`` fallback here silently dropped commits
        # whenever a drag started on the first page and released off-page.
        idx = self._page_at(self._drag_start)
        if idx is None:
            idx = self._page_at(scene_pt)
        if idx is None:
            return
        if self.tool == Tool.PEN:
            self._commit_ink(idx)
        elif self.tool in _RECT_TOOLS:
            self._commit_rect(idx, QRectF(self._drag_start, scene_pt).normalized())
        elif self.tool in _LINE_TOOLS:
            self._commit_line(idx, self._drag_start, scene_pt)

    def mouseDoubleClickEvent(self, event) -> None:
        if self.field_editor and self.field_editor.contains(self.mapToScene(event.position().toPoint())):
            super().mouseDoubleClickEvent(event)   # select a word in the field
            return
        if self.inline_editor or self.tool == Tool.EDIT_TEXT:
            self.mousePressEvent(event)
            return
        if self.tool in _POLY_TOOLS and self._poly_points:
            # The second click of the double-click is the last corner.
            scene_pt = self.mapToScene(event.position().toPoint())
            if self._page_at(scene_pt) == self._poly_page:
                self._add_poly_point(self._poly_page, scene_pt)
            self.finish_poly()
            return
        # Double-click a text box or sticky note with the Select tool to edit it.
        if (self.tool == Tool.SELECT and event.button() == Qt.MouseButton.LeftButton
                and self.state and self.state.is_open):
            scene_pt = self.mapToScene(event.position().toPoint())
            idx = self._page_at(scene_pt)
            if idx is not None:
                page = self.state.doc[idx]
                pdf_pt = self._to_pdf(idx, scene_pt) * page.derotation_matrix
                hit = annot.annot_at(page, pdf_pt)
                if hit is not None and hit.type[0] == fitz.PDF_ANNOT_FREE_TEXT:
                    self.textbox_edit_requested.emit(idx, hit.xref)
                    return
                if hit is not None and hit.type[0] == fitz.PDF_ANNOT_TEXT:
                    self.note_edit_requested.emit(idx, hit.xref)
                    return
                if self.selected_object and self.selected_object["kind"] == "image":
                    self._moving = False
                    self.edit_selected_object()
                    return
                # Not on an annotation: double-click selects the word under it.
                words = self._page_words(idx)
                wi = textsel.word_at(words, self._to_pdf(idx, scene_pt))
                if wi is not None:
                    self._sel_page = idx
                    self._set_selection(words[wi:wi + 1])
                    return
        super().mouseDoubleClickEvent(event)

    # ------------------------------------------------------- temp overlays
    def _pen(self) -> QPen:
        c = QColor(self.annot_color)
        pen = QPen(c, self.annot_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                   Qt.PenJoinStyle.RoundJoin)
        return pen

    def _mark_pen(self) -> QPen:
        """A solid, visible pen for shape/line marking previews."""
        c = QColor(self.annot_color)
        return QPen(c, max(2.0, self.annot_width), Qt.PenStyle.SolidLine,
                    Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)

    def _draw_temp_rect(self, rect: QRectF) -> None:
        """Preview the shape the active tool will actually create, so the user
        sees the ellipse / underline / strike / rectangle as they drag rather
        than a generic selection box."""
        self._clear_temp()
        c = QColor(self.annot_color)
        tool = self.tool
        if tool in (Tool.HIGHLIGHT, Tool.AREA_HIGHLIGHT):
            fill = QColor(c)
            fill.setAlpha(70)
            self._temp_item = self._scene.addRect(rect, QPen(c, 1), fill)
        elif tool == Tool.REDACT:
            fill = QColor("#000000")
            fill.setAlpha(120)
            self._temp_item = self._scene.addRect(
                rect, QPen(QColor("#000000"), 1, Qt.PenStyle.DashLine), fill)
        elif tool in (Tool.CROP, Tool.ZOOM, Tool.LINK, Tool.TEXTBOX, Tool.FORMFIELD,
                      Tool.SNAPSHOT):
            # Region-selection tools: a dashed marquee reads best.
            fill = QColor(c)
            fill.setAlpha(30)
            self._temp_item = self._scene.addRect(
                rect, QPen(c, 1, Qt.PenStyle.DashLine),
                fill if tool in (Tool.CROP, Tool.ZOOM, Tool.SNAPSHOT)
                else QColor(Qt.GlobalColor.transparent))
        elif tool == Tool.ELLIPSE:
            self._temp_item = self._scene.addEllipse(rect, self._mark_pen())
        elif tool in (Tool.UNDERLINE, Tool.SQUIGGLY):
            y = rect.bottom()
            self._temp_item = self._scene.addLine(
                rect.left(), y, rect.right(), y, self._mark_pen())
        elif tool in (Tool.STRIKE, Tool.REPLACE_TEXT):
            y = rect.center().y()
            self._temp_item = self._scene.addLine(
                rect.left(), y, rect.right(), y, self._mark_pen())
        else:   # RECT and anything else that drags a box
            self._temp_item = self._scene.addRect(rect, self._mark_pen())
        self._temp_item.setZValue(10)

    def _draw_temp_line(self, a: QPointF, b: QPointF) -> None:
        self._clear_temp()
        self._temp_item = self._scene.addLine(a.x(), a.y(), b.x(), b.y(), self._pen())
        self._temp_item.setZValue(10)

    def _draw_temp_ink(self) -> None:
        self._clear_temp()
        from PyQt6.QtGui import QPainterPath
        path = QPainterPath(self._ink_points[0])
        for p in self._ink_points[1:]:
            path.lineTo(p)
        self._temp_item = self._scene.addPath(path, self._pen())
        self._temp_item.setZValue(10)

    def _clear_temp(self) -> None:
        if self._temp_item is not None and self._temp_item.scene():
            self._scene.removeItem(self._temp_item)
        self._temp_item = None

    # ------------------------------------------- polygon, polyline, cloud
    def _add_poly_point(self, idx: int, scene_pt: QPointF) -> None:
        if self._poly_points and idx != self._poly_page:
            return   # a shape stays on the page it started on
        slot = self._slots.get(idx)
        if slot is None:
            return
        point = QPointF(min(max(scene_pt.x(), slot.rect.left()), slot.rect.right()),
                        min(max(scene_pt.y(), slot.rect.top()), slot.rect.bottom()))
        if self._poly_points and (point - self._poly_points[-1]).manhattanLength() < 4:
            return   # the second click of a double-click
        self._poly_page = idx
        self._poly_points.append(point)
        self._draw_temp_poly()

    def _draw_temp_poly(self, cursor: QPointF | None = None) -> None:
        from PyQt6.QtGui import QPainterPath
        self._clear_temp()
        if not self._poly_points:
            return
        path = QPainterPath(self._poly_points[0])
        for p in self._poly_points[1:] + ([cursor] if cursor is not None else []):
            path.lineTo(p)
        if self.tool != Tool.POLYLINE and len(self._poly_points) > 1:
            path.lineTo(self._poly_points[0])
        pen = self._mark_pen()
        if self.tool == Tool.CLOUD:
            pen.setStyle(Qt.PenStyle.DashLine)
        self._temp_item = self._scene.addPath(path, pen)
        self._temp_item.setZValue(10)

    def finish_poly(self) -> bool:
        """Turn the clicked corners into a polygon, polyline or cloud comment."""
        points, idx, tool = self._poly_points, self._poly_page, self.tool
        self.cancel_poly()
        if idx is None or idx not in self._slots or tool not in _POLY_TOOLS:
            return False
        if len(points) < (2 if tool == Tool.POLYLINE else 3):
            self.measured.emit("Click at least " + ("two points." if tool == Tool.POLYLINE
                                                    else "three corners."))
            return False
        page = self.state.doc[idx]
        pts = [self._to_pdf(idx, p) * page.derotation_matrix for p in points]
        self.state.begin_edit()
        annot.add_poly(page, tool, pts, self.annot_color, self.annot_width, self.annot_opacity)
        self.state.mark_modified()
        self.selection_made.emit()
        return True

    def cancel_poly(self) -> None:
        self._poly_points, self._poly_page = [], None
        self._clear_temp()

    # ------------------------------------------ marking text by dragging
    def _markup_words(self, idx: int, end: QPointF):
        """Words from the drag's anchor to *end*, in unrotated page space."""
        page = self.state.doc[idx]
        words = self._page_words(idx)
        anchor = self._markup_drag[1]
        rng = textsel.span(words, anchor, self._to_pdf(idx, end) * page.derotation_matrix)
        return words[rng[0]:rng[1] + 1] if rng else []

    def _begin_markup_drag(self, idx: int, scene_pt: QPointF) -> bool:
        """Start marking words when the press lands on text (else drag a box)."""
        page = self.state.doc[idx]
        point = self._to_pdf(idx, scene_pt) * page.derotation_matrix
        words = self._page_words(idx)
        if textsel.word_at(words, point) is None:
            return False
        self._markup_drag = (idx, point)
        self._extend_markup_drag(scene_pt)
        return True

    def _extend_markup_drag(self, scene_pt: QPointF) -> None:
        from PyQt6.QtGui import QPainterPath
        idx = self._markup_drag[0]
        self._clear_temp()
        slot, page = self._slots.get(idx), self.state.doc[idx]
        if slot is None:
            return
        path = QPainterPath()
        for rect in textsel.line_rects(self._markup_words(idx, scene_pt)):
            shown = rect * page.rotation_matrix
            shown.normalize()
            path.addRect(QRectF(slot.rect.left() + shown.x0 * self._zoom,
                                slot.rect.top() + shown.y0 * self._zoom,
                                shown.width * self._zoom, shown.height * self._zoom))
        fill = QColor(self.annot_color)
        fill.setAlpha(80)
        self._temp_item = self._scene.addPath(path, QPen(Qt.PenStyle.NoPen), fill)
        self._temp_item.setZValue(10)

    def _finish_markup_drag(self, scene_pt: QPointF) -> None:
        idx = self._markup_drag[0]
        selected = self._markup_words(idx, scene_pt) if idx in self._slots else []
        self._markup_drag = None
        self._clear_temp()
        if selected:
            self._mark_words(idx, selected)

    def _mark_words(self, idx: int, selected: list) -> None:
        rects = textsel.line_rects(selected)
        if self.tool == Tool.REPLACE_TEXT:
            self.replace_text_requested.emit(idx, rects, textsel.text_of(selected))
            return
        self.state.begin_edit()
        annot.add_text_markup(self.state.doc[idx], self.tool, rects, self.annot_color,
                              self.annot_opacity)
        self.state.mark_modified()
        self.selection_made.emit()

    # ----------------------------------------------- select-tool move/grab
    def _begin_move(self, idx: int, scene_pt: QPointF) -> bool:
        return self.begin_object_drag(idx, scene_pt)

    def _overlay_scene_rect(self) -> QRectF:
        slot = self._slots[self._move_idx]
        original = self._move_rect0
        rect = fitz.Rect(original.x(), original.y(), original.right(), original.bottom()) * self._move_page.rotation_matrix
        r = QRectF(rect.x0, rect.y0, rect.width, rect.height)
        return QRectF(slot.rect.left() + r.x() * self._zoom,
                      slot.rect.top() + r.y() * self._zoom,
                      r.width() * self._zoom, r.height() * self._zoom)

    def _draw_move_overlay(self, delta: QPointF) -> None:
        self.preview_object_drag(delta)

    def _update_hover_cursor(self, scene_pt: QPointF) -> None:
        """Select tool: move cursor over a movable annotation, I-beam over
        selectable text, plain arrow elsewhere."""
        cursor = Qt.CursorShape.ArrowCursor
        field = self._field_at(scene_pt) if self.tool in (Tool.SELECT, Tool.HAND) else None
        if field is not None:
            from app.viewer import field_fill
            self.viewport().setCursor(Qt.CursorShape.IBeamCursor if field.field_type == field_fill.TEXT
                                      else Qt.CursorShape.PointingHandCursor)
            # The field's own label (its tooltip in Acrobat); internal names
            # such as topmostSubform[0].f1_01[0] mean nothing to people.
            self.viewport().setToolTip(field.field_label or "")
            return
        link = self._link_at(scene_pt)
        if link is not None:
            self.viewport().setCursor(Qt.CursorShape.PointingHandCursor)
            self.viewport().setToolTip(link.get("uri") or f"Go to page {link.get('page', 0)+1}")
            return
        self.viewport().setToolTip("")
        idx = self._page_at(scene_pt)
        if idx is not None and self.state and self.state.is_open:
            page = self.state.doc[idx]
            pdf_pt = self._to_pdf(idx, scene_pt)
            if annot.annot_at(page, pdf_pt * page.derotation_matrix) is not None:
                cursor = Qt.CursorShape.SizeAllCursor
            elif textsel.word_at(self._page_words(idx), pdf_pt) is not None:
                cursor = Qt.CursorShape.IBeamCursor
            elif self.tool == Tool.SELECT:
                from app.editor.content_editor import image_at
                try:
                    candidate = image_at(page, pdf_pt * page.derotation_matrix)
                    if fitz.Rect(candidate["bbox"]).get_area() <= page.rect.get_area() * .9:
                        cursor = Qt.CursorShape.SizeAllCursor
                except ValueError:
                    pass
        self.viewport().setCursor(cursor)

    # ------------------------------------------------------ form filling
    def pdf_rect_to_scene(self, idx: int, rect) -> QRectF:
        """Scene rectangle of *rect* (unrotated PDF coordinates) on page *idx*."""
        if idx not in self._slots:
            return QRectF()
        visual = fitz.Rect(rect) * self.state.doc[idx].rotation_matrix
        visual.normalize()
        slot = self._slots[idx]
        return QRectF(slot.rect.x() + visual.x0 * self._zoom, slot.rect.y() + visual.y0 * self._zoom,
                      visual.width * self._zoom, visual.height * self._zoom)

    def _field_at(self, scene_pt):
        from app.viewer import field_fill
        idx = self._page_at(scene_pt)
        if idx is None or not field_fill.can_fill(self.state) or not self.state.doc.is_form_pdf:
            return None
        page = self.state.doc[idx]
        field = field_fill.field_at(page, self._to_pdf(idx, scene_pt) * page.derotation_matrix)
        if field is None or field.field_type not in field_fill.FILLABLE \
                or field_fill.is_read_only(self.state, field):
            return None
        return field

    def begin_field_fill(self, scene_pt) -> bool:
        """Click on a form field: type in a text field, tick a check box,
        choose a radio option or open a list. True when a field took the click."""
        from app.viewer import field_fill
        field = self._field_at(scene_pt)
        if field is None:
            return False
        idx = self._page_at(scene_pt)
        self.clear_selection()
        self.clear_object_selection()
        if field.field_type in (field_fill.CHECKBOX, field_fill.RADIO):
            field_fill.toggle_field(self.state, idx, field.xref, self)
            return True
        self.open_field(idx, field.xref, by_click=True)
        return True

    def begin_text_box(self, page_index: int, rect, kind: str = "comment", *,
                       text: str = "", xref: int | None = None, style: dict | None = None,
                       callout=None):
        """Type a text box in place ("comment" or real "page" text). With
        *callout* (an unrotated point) the comment is a Callout pointing there."""
        from app.viewer.text_box_typing import TextBoxSession
        if self.field_editor:
            if not self.field_editor.finish():
                return None
        if page_index not in self._slots:
            self.go_to_page(page_index)
        if page_index not in self._slots:
            return None
        self.clear_selection()
        self.clear_object_selection()
        self.field_editor = TextBoxSession(self, page_index, rect, kind, text=text,
                                           xref=xref, style=style, callout=callout)
        return self.field_editor

    def open_field(self, page_index: int, xref: int, by_click: bool = False):
        """Open the on-page editor for one field (also used by Tab)."""
        from app.viewer import field_fill
        if self.field_editor:
            self.field_editor.discard()
        if page_index not in self._slots:
            return None
        self.field_editor = field_fill.FieldSession(self, page_index, xref, by_click=by_click)
        return self.field_editor

    def _link_at(self, scene_pt):
        idx = self._page_at(scene_pt)
        if idx is None or not self.state or not self.state.is_open:
            return None
        point = self._to_pdf(idx, scene_pt)
        for link in self.state.doc[idx].get_links():
            if fitz.Rect(link["from"]).contains(point):
                return link
        return None

    def _finish_move(self, scene_pt: QPointF) -> None:
        self.finish_object_drag(scene_pt)

    # ------------------------------------------------------- text selection
    def _page_words(self, idx: int) -> list:
        """Word boxes for page *idx*, cached until the document content changes."""
        words = self._words_cache.get(idx)
        if words is None:
            words = []
            if self.state is not None and self.state.is_open and idx < self.state.page_count:
                words = textsel.page_words(self.state.doc[idx])
            self._words_cache[idx] = words
        return words

    def _begin_text_selection(self, idx: int, scene_pt: QPointF) -> None:
        self._selecting = True
        self._sel_page = idx
        self._sel_anchor = self._to_pdf(idx, scene_pt)
        self.viewport().setCursor(Qt.CursorShape.IBeamCursor)

    def _extend_text_selection(self, scene_pt: QPointF) -> None:
        if self._sel_page is None or self._sel_anchor is None:
            return
        # Map into the anchor page even when the cursor drifts off it, so the
        # selection tracks the drag past the page edges.
        p1 = self._to_pdf(self._sel_page, scene_pt)
        words = self._page_words(self._sel_page)
        rng = textsel.span(words, self._sel_anchor, p1)
        self._set_selection(words[rng[0]:rng[1] + 1] if rng else [])

    def _finish_text_selection(self) -> None:
        self._selecting = False
        self._sel_anchor = None
        self.viewport().setCursor(Qt.CursorShape.ArrowCursor)

    def _set_selection(self, selected: list) -> None:
        had = bool(self._sel_words)
        self._sel_words = selected
        self._draw_selection_overlays()
        if bool(selected) != had:
            self.text_selection_changed.emit(bool(selected))

    def _remove_sel_items(self) -> None:
        for item in self._sel_items:
            try:
                if item.scene():
                    self._scene.removeItem(item)
            except RuntimeError:
                pass   # the scene already deleted it (refresh)
        self._sel_items = []

    def _draw_selection_overlays(self) -> None:
        self._remove_sel_items()
        if not self._sel_words or self._sel_page is None:
            return
        slot = self._slots.get(self._sel_page)
        if slot is None:            # page layout changed under the selection
            self._sel_words = []
            return
        fill = QColor("#3D7BD9")
        fill.setAlpha(85)
        for rect in textsel.line_rects(self._sel_words):
            scene_rect = QRectF(
                slot.rect.left() + rect.x0 * self._zoom,
                slot.rect.top() + rect.y0 * self._zoom,
                rect.width * self._zoom,
                rect.height * self._zoom,
            )
            item = self._scene.addRect(scene_rect, QPen(Qt.PenStyle.NoPen), fill)
            item.setZValue(6)
            self._sel_items.append(item)

    # Public selection API ---------------------------------------------------
    def has_selection(self) -> bool:
        return bool(self._sel_words)

    def selected_text(self) -> str:
        return textsel.text_of(self._sel_words)

    def clear_selection(self) -> None:
        if not self._sel_words and not self._sel_items:
            return
        self._sel_words = []
        self._remove_sel_items()
        self.text_selection_changed.emit(False)

    def copy_selection(self) -> bool:
        """Copy the selected text (via the secure clipboard). True if copied."""
        text = self.selected_text().strip()
        if not text:
            return False
        from app.security import permissions
        if self.state is not None and not self.state.allows(permissions.COPY):
            self.operation_failed.emit(permissions.LOCKED_MESSAGE)
            return False
        clipboard.copy_text(text)
        return True

    def select_all_page(self) -> None:
        """Select every word on the current page."""
        words = self._page_words(self._current_page)
        if words:
            self._sel_page = self._current_page
            self._set_selection(list(words))

    def annotate_selection(self, kind: str) -> bool:
        """Apply highlight/underline/strike/squiggly markup to the text
        selection, or ask for replacement text (Replace text)."""
        if (not self._sel_words or self._sel_page is None
                or not (self.state and self.state.is_open)):
            return False
        rects = textsel.line_rects(self._sel_words)
        if kind == Tool.REPLACE_TEXT:
            self.replace_text_requested.emit(self._sel_page, rects, self.selected_text())
            return True
        page = self.state.doc[self._sel_page]
        self.state.begin_edit()
        annot.add_text_markup(page, kind, rects, self.annot_color, self.annot_opacity)
        self.state.mark_modified()   # → changed → refresh (clears the selection)
        self.selection_made.emit()
        return True

    def contextMenuEvent(self, event) -> None:
        if self.inline_editor and self.inline_editor.contains(self.mapToScene(event.pos())):
            super().contextMenuEvent(event)
            return
        if not (self.state and self.state.is_open):
            return
        has = self.has_selection()
        menu = QMenu(self)
        point = self.mapToScene(event.pos())
        idx = self._page_at(point)
        if idx is not None and self.state.allows(fitz.PDF_PERM_MODIFY) and not self.inline_editor:
            block = self.paragraph_at(idx, point)
            page_point = self._to_pdf(idx, point) * self.state.doc[idx].derotation_matrix
            if block is not None or self.is_scanned_page(idx):
                act_edit = menu.addAction("Edit this text" if block is not None else "Make this text editable…")
                act_edit.triggered.connect(lambda: self.content_edit_requested.emit(idx, page_point, "text"))
                menu.addSeparator()
        obj = self.select_object_at(idx, point, include_links=True) if idx is not None else None
        if obj is not None and obj["kind"] == "annotation":
            # The comment menu Acrobat and Foxit users expect.
            self._add_comment_menu(menu, obj)
            menu.addSeparator()
        elif obj is not None:
            edit_object = menu.addAction("Edit selected " + obj["kind"] + "…")
            edit_object.triggered.connect(self.edit_selected_object)
            delete_object = menu.addAction(f"Delete {obj['kind']}\tDel")
            delete_object.triggered.connect(self.delete_selected_object)
            menu.addSeparator()
        act_copy = menu.addAction("Copy")
        act_copy.setEnabled(has)
        menu.addSeparator()
        act_hl = menu.addAction("Highlight selection")
        act_ul = menu.addAction("Underline selection")
        act_st = menu.addAction("Strike through selection")
        for a in (act_hl, act_ul, act_st):
            a.setEnabled(has)
        menu.addSeparator()
        act_all = menu.addAction("Select All on Page")
        chosen = menu.exec(event.globalPos())
        if chosen is act_copy:
            self.copy_selection()
        elif chosen is act_hl:
            self.annotate_selection(Tool.HIGHLIGHT)
        elif chosen is act_ul:
            self.annotate_selection(Tool.UNDERLINE)
        elif chosen is act_st:
            self.annotate_selection(Tool.STRIKE)
        elif chosen is act_all:
            self.select_all_page()

    def _add_comment_menu(self, menu: QMenu, obj: dict) -> None:
        page, xref = obj["page"], obj["xref"]

        def request(action):
            return lambda _=False: self.comment_action_requested.emit(action, page, xref)
        is_text_box = obj.get("name") == "FreeText"
        menu.addAction("Edit text box…" if is_text_box else "Open note…").triggered.connect(
            request("note"))
        if obj.get("name") == "FileAttachment":
            menu.addAction("Save attached file…").triggered.connect(request("save_file"))
        menu.addAction("Reply…").triggered.connect(request("reply"))
        from app.ui.review_panel import REVIEW_STATUSES
        status_menu = menu.addMenu("Set status")
        for status in REVIEW_STATUSES:
            status_menu.addAction(status).triggered.connect(request("status:" + status))
        menu.addSeparator()
        menu.addAction("Delete\tDel").triggered.connect(request("delete"))
        menu.addAction("Properties…").triggered.connect(request("properties"))

    # ------------------------------------------------------------- commits
    def _commit_rect(self, idx: int, rect: QRectF) -> None:
        if self.tool in _TEXT_TOOLS and (rect.width() < 12 or rect.height() < 8):
            # A click (not a drag) starts a comfortable box that grows as you type.
            slot = self._slots[idx].rect
            width = min(240 * self._zoom, slot.right() - rect.left())
            height = (self.text_size * 1.4 + 6) * self._zoom
            rect = QRectF(rect.left(), max(slot.top(), rect.top() - height / 2), width, height) & slot
        elif self.tool == Tool.SIGN and (rect.width() < 12 or rect.height() < 8):
            # A click places a signature- or initials-sized box there.
            slot = self._slots[idx].rect
            w, h = (70, 36) if self.sign_kind == "initials" else (180, 50)
            rect = QRectF(rect.left(), rect.top() - h * self._zoom / 2,
                          w * self._zoom, h * self._zoom) & slot
        if rect.width() < 3 or rect.height() < 3:
            return
        if self.tool == Tool.ZOOM:
            # Must return before begin_edit() below: marquee zoom is a view
            # change, and falling through would push an undo snapshot and mark
            # the document dirty for a drag that changes no content.
            self._zoom_to_rect(idx, rect)
            return
        page = self.state.doc[idx]
        p0 = self._to_pdf(idx, rect.topLeft())
        p1 = self._to_pdf(idx, rect.bottomRight())
        if self.tool == Tool.SNAPSHOT:
            # get_pixmap(clip=...) wants visual page coordinates — the space
            # _to_pdf returns — so no derotation here.
            visual = fitz.Rect(p0, p1)
            visual.normalize()
            self.snapshot_requested.emit(idx, visual)
            return
        pdf_rect = fitz.Rect(p0, p1) * page.derotation_matrix
        pdf_rect.normalize()
        pdf_rect &= page.rect * page.derotation_matrix
        if pdf_rect.is_empty:
            return
        if self.tool == Tool.CROP:
            self._emit_crop_request(idx, pdf_rect)
            return
        if self.tool == Tool.REDACT:
            self._pending_redactions.setdefault(idx, []).append(pdf_rect)
            self.state.begin_edit()
            annot.add_redaction(page, pdf_rect)
            self.state.mark_modified()
            return
        if self.tool == Tool.LINK:
            self._emit_link_request(idx, pdf_rect)
            return
        if self.tool == Tool.TEXTBOX:
            self._emit_textbox_request(idx, pdf_rect)
            return
        if self.tool == Tool.ADD_TEXT:
            self.add_text_requested.emit(idx, pdf_rect)
            return
        if self.tool == Tool.SIGN:
            # The box is the placement area; the window prompts for the
            # signature and bakes it into this rect.
            self.signature_area_requested.emit(idx, pdf_rect)
            return
        if self.tool == Tool.REPLACE_TEXT:
            # A box dragged from beside the text: the words inside it.
            words = [w for w in self._page_words(idx) if fitz.Rect(w[:4]).intersects(pdf_rect)]
            if words:
                self._mark_words(idx, words)
            else:
                self.measured.emit("Drag across the text you want to replace.")
            return
        if self.tool == Tool.MEASURE_AREA:
            self._commit_measure_area(idx, pdf_rect)
            return
        if self.tool == Tool.FORMFIELD:
            self.formfield_requested.emit(idx, pdf_rect)
            return
        self.state.begin_edit()
        annot.add_rect_tool(page, self.tool, pdf_rect, self.annot_color, self.annot_width,
                            self.annot_opacity)
        self.state.mark_modified()

    def _commit_line(self, idx: int, a: QPointF, b: QPointF) -> None:
        page = self.state.doc[idx]
        pa = self._to_pdf(idx, a) * page.derotation_matrix
        pb = self._to_pdf(idx, b) * page.derotation_matrix
        if self.tool == Tool.MEASURE:
            self._commit_measure_line(idx, pa, pb)
            return
        if self.tool == Tool.CALLOUT:
            # From the point being called out to where the text box goes.
            self.callout_requested.emit(idx, pa, pb)
            return
        self.state.begin_edit()
        annot.add_line(page, pa, pb, self.tool == Tool.ARROW, self.annot_color,
                       self.annot_width, self.annot_opacity)
        self.state.mark_modified()

    @staticmethod
    def _smooth_points(points: list[QPointF], iterations: int = 2) -> list[QPointF]:
        """Chaikin corner-cutting — turns jittery hand strokes into a clean
        curve while keeping the endpoints anchored."""
        pts = points
        for _ in range(iterations):
            if len(pts) < 3:
                break
            out = [pts[0]]
            for i in range(len(pts) - 1):
                p, q = pts[i], pts[i + 1]
                out.append(QPointF(p.x() * 0.75 + q.x() * 0.25,
                                   p.y() * 0.75 + q.y() * 0.25))
                out.append(QPointF(p.x() * 0.25 + q.x() * 0.75,
                                   p.y() * 0.25 + q.y() * 0.75))
            out.append(pts[-1])
            pts = out
        return pts

    def _commit_ink(self, idx: int) -> None:
        if len(self._ink_points) < 2:
            self._ink_pressures = []
            return
        page = self.state.doc[idx]
        smoothed = self._smooth_points(self._ink_points)
        pts = [self._to_pdf(idx, p) * page.derotation_matrix for p in smoothed]
        width = self.annot_width
        if self._ink_pressures:
            avg = sum(self._ink_pressures) / len(self._ink_pressures)
            width = max(0.5, self.annot_width * (0.4 + 1.2 * avg))
        self.state.begin_edit()
        annot.add_ink(page, [pts], self.annot_color, width, self.annot_opacity)
        self.state.mark_modified()
        self._ink_points = []
        self._ink_pressures = []

    # -------------------------------------------------------- measurements
    def _drag_pdf_points(self, scene_end: QPointF):
        idx = self._page_at(self._drag_start)
        if idx is None or not (self.state and self.state.is_open):
            return None
        return (self._to_pdf(idx, self._drag_start), self._to_pdf(idx, scene_end))

    def _emit_live_distance(self, scene_end: QPointF) -> None:
        pts = self._drag_pdf_points(scene_end)
        if pts:
            self.measured.emit(
                "Distance: " + measure.format_distance(measure.distance_pts(*pts)))

    def _emit_live_area(self, scene_end: QPointF) -> None:
        pts = self._drag_pdf_points(scene_end)
        if pts:
            w, h = abs(pts[1].x - pts[0].x), abs(pts[1].y - pts[0].y)
            self.measured.emit(
                "Area: " + measure.format_area(measure.rect_area_pts(w, h))
                + "  ·  Perimeter: "
                + measure.format_distance(measure.rect_perimeter_pts(w, h)))

    def _commit_measure_line(self, idx: int, pa: fitz.Point, pb: fitz.Point) -> None:
        dist = measure.distance_pts(pa, pb)
        if dist < 2:
            return
        label = measure.format_distance(dist)
        page = self.state.doc[idx]
        self.state.begin_edit()
        annot.add_line(page, pa, pb, False, self.annot_color,
                       max(1.0, self.annot_width), 1.0)
        # Up and to the right of the midpoint, as the page is displayed.
        mid = (pa + pb) / 2 * page.rotation_matrix
        annot.add_freetext(page, annot.label_box(page, mid + (5, -20), label, 9),
                           label, 9, self.text_color)
        self.state.mark_modified()
        self.measured.emit("Distance: " + label)
        self.selection_made.emit()

    def _commit_measure_area(self, idx: int, pdf_rect: fitz.Rect) -> None:
        if pdf_rect.width < 2 or pdf_rect.height < 2:
            return
        area_label = measure.format_area(
            measure.rect_area_pts(pdf_rect.width, pdf_rect.height))
        perim = measure.format_distance(
            measure.rect_perimeter_pts(pdf_rect.width, pdf_rect.height))
        page = self.state.doc[idx]
        self.state.begin_edit()
        annot.add_rect_tool(page, Tool.RECT, pdf_rect, self.annot_color, 1.5, 1.0)
        shown = pdf_rect * page.rotation_matrix
        shown.normalize()
        annot.add_freetext(page, annot.label_box(page, shown.tl + (3, 3), area_label, 9),
                           area_label, 9, self.text_color)
        self.state.mark_modified()
        self.measured.emit(f"Area: {area_label}  ·  Perimeter: {perim}")
        self.selection_made.emit()

    def _handle_click_tool(self, idx: int, scene_pt: QPointF) -> None:
        page = self.state.doc[idx]
        pt = self._to_pdf(idx, scene_pt) * page.derotation_matrix
        if self.tool == Tool.NOTE:
            self._emit_note_request(idx, pt)
        elif self.tool == Tool.STAMP:
            self._emit_stamp_request(idx, pt)
        elif self.tool == Tool.INSERT_TEXT:
            self.insert_text_requested.emit(idx, pt)
        elif self.tool == Tool.ATTACH_FILE:
            self.attach_file_requested.emit(idx, pt)
        elif self.tool == Tool.ERASER:
            if annot.annot_at(page, pt) is not None:
                self.state.begin_edit()
                annot.erase_at(page, pt)
                self.state.mark_modified()

    # ------------------------------------------------ requests to the window
    # These are connected by MainWindow to show prompts where text is needed.
    content_edit_requested = pyqtSignal(int, object, str)
    note_requested = pyqtSignal(int, object)        # page, fitz.Point
    stamp_requested = pyqtSignal(int, object)
    textbox_requested = pyqtSignal(int, object)     # page, fitz.Rect
    link_requested = pyqtSignal(int, object)
    link_activated = pyqtSignal(object)
    operation_failed = pyqtSignal(str)
    crop_requested = pyqtSignal(int, object)
    signature_area_requested = pyqtSignal(int, object)  # page, fitz.Rect (placement area)
    formfield_requested = pyqtSignal(int, object)   # page, fitz.Rect (new field area)
    snapshot_requested = pyqtSignal(int, object)    # page, fitz.Rect (visual coords)
    textbox_edit_requested = pyqtSignal(int, int)   # page index, annot xref
    note_edit_requested = pyqtSignal(int, int)      # page index, sticky-note xref
    # "note" | "reply" | "delete" | "properties" | "status:<name>", page, xref
    comment_action_requested = pyqtSignal(str, int, int)
    add_text_requested = pyqtSignal(int, object)    # page, fitz.Rect for new page text
    insert_text_requested = pyqtSignal(int, object)  # page, fitz.Point (unrotated)
    replace_text_requested = pyqtSignal(int, object, str)  # page, line rects, old text
    callout_requested = pyqtSignal(int, object, object)    # page, tip, box point
    attach_file_requested = pyqtSignal(int, object)  # page, fitz.Point (unrotated)

    def _emit_note_request(self, idx, pt): self.note_requested.emit(idx, pt)
    def _emit_stamp_request(self, idx, pt): self.stamp_requested.emit(idx, pt)
    def _emit_textbox_request(self, idx, rect): self.textbox_requested.emit(idx, rect)
    def _emit_link_request(self, idx, rect): self.link_requested.emit(idx, rect)
    def _emit_crop_request(self, idx, rect): self.crop_requested.emit(idx, rect)

    # ---------------------------------------------------------- redactions
    def has_pending_redactions(self) -> bool:
        if not self.state or not self.state.is_open:
            return False
        for page in self.state.doc:
            for _ in page.annots(types=(fitz.PDF_ANNOT_REDACT,)):
                return True
        return False
