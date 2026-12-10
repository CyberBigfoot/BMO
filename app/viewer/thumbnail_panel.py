"""Left-sidebar page thumbnails (and the Organize pages grid).

Lazy-renders only the thumbnails currently in view (a few per timer tick) so a
500-page document does not stall on open. Supports multi-select, drag-and-drop
reordering (mapped back onto the PDF), auto-scroll to the current page, and a
right-click context menu that drives the page tools.

Dragging is handled here rather than by QListView: in icon mode Qt either
refuses the drop (static items) or just slides the picture to a new spot
without changing the order. Here a blue bar shows where the pages will land,
as in Acrobat, and the drop reorders the PDF.
"""
from __future__ import annotations

import json

import fitz
from PyQt6.QtCore import (QByteArray, QItemSelectionModel, QLine, QMimeData, QPoint, QRect, QSize,
                          Qt, QTimer, pyqtSignal)
from PyQt6.QtGui import QColor, QDrag, QFont, QIcon, QImage, QPainter, QPalette, QPen, QPixmap
from PyQt6.QtWidgets import QAbstractItemView, QListWidget, QListWidgetItem, QMenu

from app.state.document_state import DocumentState
from app.tools.page_manager import format_page_range, order_after_move

_THUMB_W = 132
_PAGE_MIME = "application/x-bmo-pages"
_EDGE = 36            # px from the top/bottom edge where a drag scrolls the list


class ThumbnailPanel(QListWidget):
    page_activated = pyqtSignal(int)              # navigate to page
    pages_reordered = pyqtSignal(list)            # new order of original indices
    context_action = pyqtSignal(str, list)        # action name, page indices
    files_dropped = pyqtSignal(list, int)         # PDF paths, gap to insert them at

    def __init__(self, parent=None, thumb_width: int = _THUMB_W,
                 accept_files: bool = False) -> None:
        super().__init__(parent)
        self.setObjectName("PageThumbnails")
        self.thumb_width = thumb_width
        self.accept_files = accept_files
        self.setViewMode(QListWidget.ViewMode.IconMode)
        self.setIconSize(QSize(thumb_width, int(thumb_width * 1.4)))
        self.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.setMovement(QListWidget.Movement.Static)   # pictures stay in the grid
        self.setSpacing(8)
        self.setUniformItemSizes(False)
        self.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDropMode.DragDrop)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        # Static movement switches drops off on the viewport, where Qt
        # delivers them; without this every drag was silently refused.
        self.viewport().setAcceptDrops(True)
        self.setDropIndicatorShown(False)               # the bar is drawn in paintEvent
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.setWordWrap(True)

        self.state: DocumentState | None = None
        self._rendered: set[int] = set()
        self._suppress_activate = False
        self._drop_line: QLine | None = None
        self._drag_pos: QPoint | None = None

        self.customContextMenuRequested.connect(self._show_menu)
        self.itemClicked.connect(self._on_clicked)
        self.verticalScrollBar().valueChanged.connect(self._queue_render)

        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._render_tick)
        self._scroll_timer = QTimer(self)
        self._scroll_timer.setInterval(40)
        self._scroll_timer.timeout.connect(self._auto_scroll)

    # ------------------------------------------------------------- document
    def set_document(self, state: DocumentState | None) -> None:
        if self.state is not None:
            try:
                self.state.changed.disconnect(self.rebuild)
                self.state.page_changed.disconnect(self.highlight_page)
            except Exception:
                pass
        self.state = state
        if state is not None:
            state.changed.connect(self.rebuild)
            state.page_changed.connect(self.highlight_page)
        self.rebuild()

    def rebuild(self) -> None:
        self.clear()
        self._rendered.clear()
        if not self.state or not self.state.is_open:
            return
        placeholder = self._placeholder_icon()
        for i in range(self.state.page_count):
            item = QListWidgetItem(placeholder, f"  {i + 1}")
            item.setData(Qt.ItemDataRole.UserRole, i)
            item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignBottom)
            item.setToolTip(f"Page {i + 1}")
            self.addItem(item)
        self._timer.start()

    # ------------------------------------------------------------ rendering
    def set_thumb_width(self, width: int) -> None:
        """Larger or smaller thumbnails (Organize pages has a size slider)."""
        if width == self.thumb_width:
            return
        selected = self.selected_pages()
        self.thumb_width = width
        self.setIconSize(QSize(width, int(width * 1.4)))
        self.rebuild()
        self.select_pages(selected)

    def select_pages(self, pages, scroll: bool = False) -> None:
        wanted = set(pages)
        first = None
        for row in range(self.count()):
            item = self.item(row)
            chosen = item.data(Qt.ItemDataRole.UserRole) in wanted
            item.setSelected(chosen)
            if chosen and first is None:
                first = item
        if scroll and first is not None:
            self.setCurrentItem(first, QItemSelectionModel.SelectionFlag.NoUpdate)
            self.scrollToItem(first, QAbstractItemView.ScrollHint.EnsureVisible)

    def _placeholder_icon(self) -> QIcon:
        pm = QPixmap(self.thumb_width, int(self.thumb_width * 1.4))
        pm.fill(Qt.GlobalColor.white)
        return QIcon(pm)

    def _queue_render(self) -> None:
        if self.state and self.state.is_open and not self._timer.isActive():
            self._timer.start()

    def _render_tick(self) -> None:
        if not self.state or not self.state.is_open:
            self._timer.stop()
            return
        vp = self.viewport().rect()
        rendered_any = False
        budget = 4
        for row in range(self.count()):
            item = self.item(row)
            idx = item.data(Qt.ItemDataRole.UserRole)
            if idx in self._rendered:
                continue
            rect = self.visualItemRect(item)
            if not rect.intersects(vp.adjusted(0, -vp.height(), 0, vp.height())):
                continue
            self._render_thumb(item, idx)
            self._rendered.add(idx)
            rendered_any = True
            budget -= 1
            if budget <= 0:
                return
        if not rendered_any:
            self._timer.stop()

    def _render_thumb(self, item: QListWidgetItem, idx: int) -> None:
        try:
            page = self.state.doc[idx]
            scale = self.thumb_width / page.rect.width if page.rect.width else 0.2
            pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
            img = QImage(pix.samples, pix.width, pix.height, pix.stride,
                         QImage.Format.Format_RGB888).copy()
            pixmap = QPixmap.fromImage(img)
            icon = QIcon(pixmap)
            icon.addPixmap(pixmap, QIcon.Mode.Selected)
            item.setIcon(icon)
        except Exception:
            pass

    # ------------------------------------------------------------ selection
    def selected_pages(self) -> list[int]:
        return sorted(i.data(Qt.ItemDataRole.UserRole) for i in self.selectedItems())

    def highlight_page(self, index: int) -> None:
        for row in range(self.count()):
            if self.item(row).data(Qt.ItemDataRole.UserRole) == index:
                self._suppress_activate = True
                self.setCurrentRow(row)
                self.scrollToItem(self.item(row), QAbstractItemView.ScrollHint.EnsureVisible)
                self._suppress_activate = False
                break

    def _on_clicked(self, item: QListWidgetItem) -> None:
        if not self._suppress_activate:
            self.page_activated.emit(item.data(Qt.ItemDataRole.UserRole))

    # ------------------------------------------------------- drag reordering
    def startDrag(self, actions) -> None:
        pages = self.selected_pages()
        if not pages or not self.state or not self.state.is_open:
            return
        drag = QDrag(self)
        drag.setMimeData(self.page_mime(pages))
        picture = self._drag_picture(pages)
        drag.setPixmap(picture)
        drag.setHotSpot(QPoint(picture.width() // 2, picture.height() // 3))
        try:
            drag.exec(Qt.DropAction.MoveAction, Qt.DropAction.MoveAction)
        finally:
            self._end_drag()

    def _drag_picture(self, pages: list[int]) -> QPixmap:
        """The first dragged page, stacked when there are several, with a count."""
        width = max(60, min(self.thumb_width, 110))
        height = int(width * 1.4)
        item = self._item_for(pages[0])
        page = item.icon().pixmap(QSize(width, height)) if item else QPixmap()
        stacked = len(pages) > 1
        out = QPixmap(width + 14, height + 14)
        out.fill(Qt.GlobalColor.transparent)
        painter = QPainter(out)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(0.9)
        frame = QPen(QColor("#8A94A6"), 1)
        if stacked:
            painter.setPen(frame)
            painter.setBrush(QColor("white"))
            painter.drawRect(QRect(8, 8, width - 1, height - 1))
        if not page.isNull():
            painter.drawPixmap(QPoint(2, 2), page)
        painter.setPen(frame)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(QRect(2, 2, width - 1, height - 1))
        if stacked:
            painter.setOpacity(1.0)
            badge = QRect(out.width() - 34, 0, 34, 22)
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(self.palette().color(QPalette.ColorRole.Highlight))
            painter.drawRoundedRect(badge, 11, 11)
            font = QFont(self.font())
            font.setBold(True)
            painter.setFont(font)
            painter.setPen(self.palette().color(QPalette.ColorRole.HighlightedText))
            painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(len(pages)))
        painter.end()
        return out

    def page_mime(self, pages) -> QMimeData:
        """Drag data naming *pages* of this list; other lists ignore it."""
        mime = QMimeData()
        mime.setData(_PAGE_MIME, QByteArray(json.dumps(
            {"panel": id(self), "pages": sorted(pages)}).encode("utf-8")))
        return mime

    def _item_for(self, page: int) -> QListWidgetItem | None:
        for row in range(self.count()):
            item = self.item(row)
            if item.data(Qt.ItemDataRole.UserRole) == page:
                return item
        return None

    def _dragged_pages(self, mime: QMimeData) -> list[int] | None:
        """The pages carried by a drag that started in this list, else None."""
        if not mime.hasFormat(_PAGE_MIME):
            return None
        try:
            data = json.loads(bytes(mime.data(_PAGE_MIME)).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None
        if data.get("panel") != id(self):
            return None
        return [int(p) for p in data.get("pages", [])]

    def _dropped_files(self, mime: QMimeData) -> list[str]:
        if not self.accept_files or not mime.hasUrls():
            return []
        return [url.toLocalFile() for url in mime.urls()
                if url.isLocalFile() and url.toLocalFile().lower().endswith(".pdf")]

    def _accepts(self, event) -> bool:
        if not self.state or not self.state.is_open:
            return False
        mime = event.mimeData()
        return self._dragged_pages(mime) is not None or bool(self._dropped_files(mime))

    def dragEnterEvent(self, event) -> None:
        if not self._accepts(event):
            event.ignore()
            return
        self._track_drag(event)
        event.accept()

    def dragMoveEvent(self, event) -> None:
        if not self._accepts(event):
            event.ignore()
            return
        self._track_drag(event)
        event.accept()

    def dragLeaveEvent(self, event) -> None:
        self._end_drag()
        event.accept()

    def dropEvent(self, event) -> None:
        if not self._accepts(event):
            event.ignore()
            return
        pos = event.position().toPoint()
        gap = self.gap_at(pos)
        mime = event.mimeData()
        pages = self._dragged_pages(mime)
        self._end_drag()
        if pages is not None:
            event.setDropAction(Qt.DropAction.MoveAction)
            event.accept()
            self.move_pages_to_gap(pages, gap)
        else:
            event.setDropAction(Qt.DropAction.CopyAction)
            event.accept()
            self.files_dropped.emit(self._dropped_files(mime), gap)

    def move_pages_to_gap(self, pages, gap: int) -> None:
        """Reorder so *pages* sit together in the gap before page index *gap*."""
        if not self.state or not self.state.is_open:
            return
        order, placed = order_after_move(self.state.page_count, pages, gap)
        if order == list(range(self.state.page_count)):
            return
        self.pages_reordered.emit(order)
        self.select_pages(placed, scroll=True)   # the moved pages stay selected where they landed

    def _track_drag(self, event) -> None:
        self._drag_pos = event.position().toPoint()
        line = self._indicator_for(self._drag_pos)
        if line != self._drop_line:
            self._drop_line = line
            self.viewport().update()
        near_edge = (self._drag_pos.y() < _EDGE
                     or self._drag_pos.y() > self.viewport().height() - _EDGE)
        if near_edge and not self._scroll_timer.isActive():
            self._scroll_timer.start()

    def _end_drag(self) -> None:
        self._scroll_timer.stop()
        self._drag_pos = None
        if self._drop_line is not None:
            self._drop_line = None
            self.viewport().update()

    def _auto_scroll(self) -> None:
        pos = self._drag_pos
        if pos is None:
            self._scroll_timer.stop()
            return
        bar = self.verticalScrollBar()
        height = self.viewport().height()
        if pos.y() < _EDGE:
            step = -max(4, (_EDGE - pos.y()) // 2)
        elif pos.y() > height - _EDGE:
            step = max(4, (pos.y() - (height - _EDGE)) // 2)
        else:
            self._scroll_timer.stop()
            return
        bar.setValue(bar.value() + step)
        self._drop_line = self._indicator_for(pos)
        self.viewport().update()

    # Where a drop lands ---------------------------------------------------
    def _columns(self) -> int:
        if self.count() < 2:
            return 1
        top = self.visualItemRect(self.item(0)).top()
        columns = 1
        while columns < self.count() and self.visualItemRect(self.item(columns)).top() == top:
            columns += 1
        return columns

    def _target_at(self, pos: QPoint) -> tuple[int, bool] | None:
        """(row, after) for the thumbnail nearest *pos* and the side it is on."""
        if self.count() == 0:
            return None
        item = self.itemAt(pos)
        if item is not None:
            row = self.row(item)
        else:
            best = None
            for r in range(self.count()):
                rect = self.visualItemRect(self.item(r))
                dy = max(rect.top() - pos.y(), 0, pos.y() - rect.bottom())
                dx = max(rect.left() - pos.x(), 0, pos.x() - rect.right())
                key = (dy, dx)
                if best is None or key < best[0]:
                    best = (key, r)
            row = best[1]
        rect = self.visualItemRect(self.item(row))
        if self._columns() > 1:
            after = pos.x() > rect.center().x()
        else:
            after = pos.y() > rect.center().y()
        return row, after

    def gap_at(self, pos: QPoint) -> int:
        """The gap a drop at *pos* fills: 0 before the first page, count after the last."""
        target = self._target_at(pos)
        if target is None:
            return 0
        row, after = target
        return row + (1 if after else 0)

    def _indicator_for(self, pos: QPoint) -> QLine | None:
        target = self._target_at(pos)
        if target is None:
            return None
        row, after = target
        rect = self.visualItemRect(self.item(row))
        half = max(2, self.spacing() // 2)
        if self._columns() > 1:
            x = rect.right() + half if after else rect.left() - half
            return QLine(x, rect.top() + 2, x, rect.bottom() - 2)
        y = rect.bottom() + half if after else rect.top() - half
        return QLine(rect.left() + 4, y, rect.right() - 4, y)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if self._drop_line is None:
            return
        painter = QPainter(self.viewport())
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen = QPen(self.palette().color(QPalette.ColorRole.Highlight), 4)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(pen)
        painter.drawLine(self._drop_line)
        painter.end()

    # --------------------------------------------------------- context menu
    def _show_menu(self, pos) -> None:
        if not self.state or not self.state.is_open:
            return
        pages = self.selected_pages()
        item = self.itemAt(pos)
        if item and item.data(Qt.ItemDataRole.UserRole) not in pages:
            pages = [item.data(Qt.ItemDataRole.UserRole)]
            self.select_pages(pages)        # show which page the menu is about
        if not pages:
            return
        menu = QMenu(self)
        label = (f"page {pages[0] + 1}" if len(pages) == 1
                 else f"pages {format_page_range(pages)}" if len(pages) <= 4
                 else f"{len(pages)} pages")

        def act(text, name, enabled=True):
            a = menu.addAction(text)
            a.setEnabled(enabled)
            a.triggered.connect(lambda: self.context_action.emit(name, pages))

        count = self.state.page_count
        act(f"Delete {label}", "delete", len(pages) < count)
        act(f"Extract {label} to a new PDF…", "extract")
        menu.addSeparator()
        act("Rotate right (clockwise)", "rotate_cw")
        act("Rotate left (counter-clockwise)", "rotate_ccw")
        act("Rotate 180°", "rotate_180")
        menu.addSeparator()
        act("Move one place earlier", "move_up", pages != list(range(len(pages))))
        act("Move one place later", "move_down", pages != list(range(count - len(pages), count)))
        act("Move to page number…", "move_to", len(pages) < count)
        menu.addSeparator()
        act("Insert blank page after", "insert_blank")
        act("Duplicate", "duplicate")
        menu.addSeparator()
        act("Split document here…", "split_here")
        menu.exec(self.viewport().mapToGlobal(pos))
