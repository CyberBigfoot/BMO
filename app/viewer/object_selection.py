"""Persistent selection, resizing and transactional movement on the PDF canvas."""
import fitz
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPen
from app.editor.object_editor import object_at, transform_object


class ObjectSelectionMixin:
    def init_object_selection(self):
        self.selected_object = None
        self._object_items = []
        self._object_revision = None
        self._resize_corner = None
        self._resize_target = None

    def clear_object_selection(self):
        for item in self._object_items:
            if item.scene(): self._scene.removeItem(item)
        self._object_items = []
        self.selected_object = None
        self._resize_corner = None
        self.object_selected.emit(None)

    def cancel_interaction(self):
        self._moving = self._dragging = self._selecting = False
        self._pressed_link = None
        self._move_annot = self._move_image = self._move_page = None
        self._ink_points = []
        self._poly_points, self._poly_page = [], None
        self._markup_drag = None
        self._clear_temp()
        self.clear_object_selection()

    def select_object_at(self, idx, point, *, include_links=False):
        page = self.state.doc[idx]
        obj = object_at(page, self._to_pdf(idx, point) * page.derotation_matrix, include_links=include_links)
        self.clear_object_selection()
        if obj:
            self.selected_object = obj
            self._object_revision = self.state.revision
            self.draw_object_selection()
            if not self._moving:
                self.object_selected.emit(dict(obj))
        return obj

    def select_object(self, obj):
        """Select a known object (from ``object_at``) and show its handles."""
        self.clear_object_selection()
        if obj:
            self.selected_object = obj
            self._object_revision = self.state.revision
            self.draw_object_selection()
            self.object_selected.emit(dict(obj))
        return obj

    def delete_selected_object(self):
        """Delete the selected comment, link or image (the Delete key).

        Each deletion is one undoable edit. True when something was deleted.
        """
        obj = self.selected_object
        if not obj or not self.state or not self.state.is_open:
            return False
        from app.security import permissions
        need = permissions.ANNOTATE if obj["kind"] == "annotation" else permissions.MODIFY
        if not self.state.allows(need):
            self.operation_failed.emit(permissions.LOCKED_MESSAGE)
            return False
        if obj["kind"] == "image":
            revision = self.state.revision
            self.image_quick_action("delete")
            return self.state.revision != revision
        if self.state.revision != self._object_revision:
            self.operation_failed.emit("The document changed. Select the object again.")
            return False
        page = self.state.doc[obj["page"]]
        if obj["kind"] == "link":
            target = next((l for l in page.get_links() if l.get("xref") == obj["xref"]), None)
        else:
            target = page.load_annot(obj["xref"])
        if target is None:
            self.clear_object_selection()
            return False
        self.state.begin_edit()
        if obj["kind"] == "link":
            page.delete_link(target)
        else:
            page.delete_annot(target)  # also removes its pop-up and replies
        self.clear_object_selection()
        self.state.mark_modified()
        return True

    def object_scene_rect(self, target=None):
        obj = self.selected_object
        if not obj or obj["page"] not in self._slots: return QRectF()
        rect = fitz.Rect(target or obj["rect"]) * self.state.doc[obj["page"]].rotation_matrix
        slot = self._slots[obj["page"]]
        return QRectF(slot.rect.x()+rect.x0*self._zoom, slot.rect.y()+rect.y0*self._zoom,
                      rect.width*self._zoom, rect.height*self._zoom)

    def draw_object_selection(self, target=None):
        for item in self._object_items:
            if item.scene(): self._scene.removeItem(item)
        self._object_items = []
        if not self.selected_object: return
        rect = self.object_scene_rect(target)
        color = QColor("#2785F5")
        outline = self._scene.addRect(rect, QPen(color, 1.5))
        outline.setZValue(24); self._object_items.append(outline)
        for corner in (rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft()):
            handle = self._scene.addRect(QRectF(corner.x()-4, corner.y()-4, 8, 8), QPen(color,1), QColor("white"))
            handle.setZValue(25); self._object_items.append(handle)
        for item in self._object_items:
            item.setAcceptedMouseButtons(Qt.MouseButton.NoButton)

    def begin_object_drag(self, idx, point, *, include_links=False):
        self._moving = True
        obj = self.select_object_at(idx, point, include_links=include_links)
        if not obj:
            self._moving = False
            return False
        self._move_idx = idx
        self._move_start = point
        self._move_page = self.state.doc[idx]
        self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
        return True

    def _translated_rect(self, delta):
        obj = self.selected_object
        page = self.state.doc[obj["page"]]
        p0 = fitz.Point(0, 0) * page.derotation_matrix
        p1 = fitz.Point(delta.x()/self._zoom, delta.y()/self._zoom) * page.derotation_matrix
        dx, dy = p1.x-p0.x, p1.y-p0.y
        r = fitz.Rect(obj["rect"])
        bounds = page.rect * page.derotation_matrix
        dx = max(bounds.x0-r.x0, min(dx, bounds.x1-r.x1))
        dy = max(bounds.y0-r.y0, min(dy, bounds.y1-r.y1))
        return r + (dx, dy, dx, dy)

    def preview_object_drag(self, delta):
        if self.selected_object:
            self.draw_object_selection(self._translated_rect(delta))

    def finish_object_drag(self, point):
        self._moving = False
        self._move_page = None
        self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
        if not self.selected_object: return
        target = self._translated_rect(point-self._move_start)
        self.apply_object_rect(target)

    def begin_object_resize(self, point):
        if not self.selected_object: return False
        rect = self.object_scene_rect()
        for index, corner in enumerate((rect.topLeft(), rect.topRight(), rect.bottomRight(), rect.bottomLeft())):
            if (point-corner).manhattanLength() <= 10:
                self._resize_corner = index
                self._resize_start = rect
                self._resize_target = fitz.Rect(self.selected_object["rect"])
                return True
        return False

    def preview_object_resize(self, point, keep_ratio=False):
        rect = QRectF(self._resize_start)
        corner = self._resize_corner
        bounds = self._slots[self.selected_object["page"]].rect
        x = max(bounds.left(), min(point.x(), bounds.right()))
        y = max(bounds.top(), min(point.y(), bounds.bottom()))
        if corner in (0,3): rect.setLeft(min(x, rect.right()-6))
        else: rect.setRight(max(x, rect.left()+6))
        if corner in (0,1): rect.setTop(min(y, rect.bottom()-6))
        else: rect.setBottom(max(y, rect.top()+6))
        if keep_ratio:
            height = rect.width()*self._resize_start.height()/self._resize_start.width()
            if corner in (0,1): rect.setTop(rect.bottom()-height)
            else: rect.setBottom(rect.top()+height)
            if not bounds.contains(rect): return
        idx = self.selected_object["page"]
        a, b = self._to_pdf(idx, rect.topLeft()), self._to_pdf(idx, rect.bottomRight())
        self._resize_target = fitz.Rect(a,b) * self.state.doc[idx].derotation_matrix
        self.draw_object_selection(self._resize_target)

    def finish_object_resize(self):
        target = self._resize_target
        self._resize_corner = None
        if target is not None: self.apply_object_rect(target)

    def apply_object_rect(self, target):
        obj = self.selected_object
        if not obj: return
        if max(abs(a-b) for a,b in zip(target, obj["rect"])) < .05:
            self.draw_object_selection()
            self.object_selected.emit(dict(obj))
            return
        try:
            if self.state.revision != self._object_revision:
                raise ValueError("The document changed. Select the object again.")
            data = transform_object(self.state.snapshot(), obj, target)
            self.state.begin_edit(); self.state.swap_doc_bytes(data); self.state.mark_modified()
            # A full rewrite can renumber objects. Resolve the new selection
            # from the changed page rather than reusing its previous xref.
            page = self.state.doc[obj["page"]]
            center = (fitz.Rect(target).tl+fitz.Rect(target).br)/2
            self.selected_object = object_at(page, center, include_links=obj["kind"] == "link")
            self._object_revision = self.state.revision
            self.draw_object_selection()
            self.object_selected.emit(self.selected_object)
            self.selection_made.emit()
        except Exception as exc:
            self.draw_object_selection()
            self.operation_failed.emit(str(exc))

    def edit_selected_object(self):
        obj = self.selected_object
        if not obj: return
        if obj["kind"] == "image":
            r = fitz.Rect(obj["rect"])
            self.content_edit_requested.emit(obj["page"], (r.tl+r.br)/2, "image")
        elif obj["kind"] == "link":
            self.link_edit_requested.emit(obj)
        elif obj.get("name") == "FreeText":
            self.textbox_edit_requested.emit(obj["page"], obj["xref"])
        elif obj.get("name") == "Text":
            self.note_edit_requested.emit(obj["page"], obj["xref"])

    def image_quick_action(self, operation):
        from app.editor.object_editor import image_quick_action
        obj = self.selected_object
        if not obj or obj["kind"] != "image":
            return
        try:
            if self.state.revision != self._object_revision:
                raise ValueError("The document changed. Select the image again.")
            data = image_quick_action(self.state.snapshot(), obj, operation)
            self.state.begin_edit()
            self.state.swap_doc_bytes(data)
            self.state.mark_modified()
            if operation == "delete":
                self.clear_object_selection()
            else:
                r = fitz.Rect(obj["rect"])
                self.selected_object = object_at(self.state.doc[obj["page"]], (r.tl+r.br)/2)
                self._object_revision = self.state.revision
                self.draw_object_selection()
                self.object_selected.emit(self.selected_object)
        except Exception as exc:
            self.operation_failed.emit(str(exc))
