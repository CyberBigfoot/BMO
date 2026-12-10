"""Content-edit commands kept separate from the main window controller."""
from PyQt6.QtCore import QObject
from PyQt6.QtWidgets import QDialog, QMessageBox, QInputDialog
import fitz
from app.editor import content_editor
from app.ui.dialogs.content_edit_dialog import ContentEditDialog
from app.ui import messages


class EditingController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window

    def edit_at(self, page_index, point, kind, recognized=False):
        state = self.window.current_state()
        if not state or not state.is_open:
            return
        try:
            canvas = self.window.current_canvas()
            if canvas.inline_editor and not canvas.inline_editor.finish():
                return
            if kind == "text":
                self._edit_text(state, canvas, page_index, point, recognized)
                return
            page = state.doc[page_index]
            content = content_editor.image_at(page, point)
            revision = state.revision
            dialog = ContentEditDialog(state.snapshot(), page_index, content, kind, self.window)
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.output:
                if state.revision != revision:
                    raise ValueError("The document changed while the editor was open. Select the content again.")
                state.begin_edit()
                state.swap_doc_bytes(dialog.output)
                state.mark_modified()
        except Exception as exc:
            if kind == "text":
                canvas.show_click_hint(canvas.scene_point(page_index, point), str(exc))
            else:
                messages.report(self.window, "Edit PDF", "", exc)

    def _edit_text(self, state, canvas, page_index, point, recognized):
        from app.editor import scans
        from app.editor.inline_text_editor import InlineTextSession
        from app.viewer.pdf_canvas import Tool
        # The context menu and prompts can start an edit from any tool.
        if canvas.tool != Tool.EDIT_TEXT:
            self.window.set_tool(Tool.EDIT_TEXT)
            if canvas.tool != Tool.EDIT_TEXT:
                return
        page = state.doc[page_index]
        from app.editor import annotation_tools
        hit = annotation_tools.annot_at(page, fitz.Point(point))
        if hit is not None and hit.type[0] == fitz.PDF_ANNOT_FREE_TEXT:
            self.window.on_textbox_edit_requested(page_index, hit.xref)
            return
        try:
            content = content_editor.text_at(page, point)
        except content_editor.NoTextHere:
            where = canvas.scene_point(page_index, point)
            if any(w.rect.contains(fitz.Point(point)) for w in page.widgets()):
                canvas.show_click_hint(where, "This is a form field. Fill it in instead.",
                                       [("Fill form", self.window.form_commands.fill)])
            elif scans.scanned_at(page, point) and not recognized:
                self.window.ocr.offer_at(canvas, page_index, point)
            elif recognized:
                canvas.show_click_hint(where, "No words were recognized here. Click any outlined text to edit it.")
            else:
                actions = [("Add text here", lambda: self._add_text(page_index, point))]
                message = "There is no text here."
                if any(r.contains(fitz.Point(point)) for r in scans.picture_areas(page)) and scans.has_hidden_text(page):
                    message = "No text was recognized here."
                canvas.show_click_hint(where, message, actions)
            return
        InlineTextSession(canvas, self.window, page_index, content, searchable_only=canvas.searchable_only)
        canvas.refresh_edit_hints()

    def _add_text(self, page_index, point):
        state = self.window.current_state()
        if not state or not state.is_open:
            return
        page = state.doc[page_index]
        # A comfortable box beside the click, upright as the page is displayed.
        corner = fitz.Point(point) * page.rotation_matrix
        box = fitz.Rect(corner.x, corner.y - 10, corner.x + 240, corner.y + 40) & page.rect
        if box.width < 60 or box.height < 20:
            box = fitz.Rect(max(0, page.rect.x1 - 240), max(0, corner.y - 40), page.rect.x1, corner.y) & page.rect
        rect = box * page.derotation_matrix
        rect.normalize()
        # Real page text, typed in place, as Acrobat's Edit PDF ▸ Add Text.
        self.window.on_add_text_requested(page_index, rect)

    def finish(self, state=None):
        """Flush live text and a half-filled form field before saving or
        leaving its document."""
        for i in range(self.window.tabs.count()):
            canvas = getattr(self.window.tabs.widget(i), "canvas", None)
            if canvas and canvas.inline_editor and (state is None or canvas.state is state):
                if not canvas.inline_editor.finish():
                    self.window.tabs.setCurrentIndex(i)
                    return False
            if canvas and canvas.field_editor and (state is None or canvas.state is state):
                if not canvas.field_editor.finish():
                    self.window.tabs.setCurrentIndex(i)
                    return False
        return True

    def edit_link(self, obj):
        from app.security.links import normalize_uri
        state = self.window.current_state()
        if not state or not state.is_open: return
        revision = state.revision
        link = obj["link"]
        previous = link.get("uri") or f"#{link.get('page', 0)+1}"
        target, ok = QInputDialog.getText(
            self.window, "Edit link",
            "Where should this link go?\nType a web address (https://\u2026), an email address, "
            "or # and a page number, such as #5 for page 5.", text=previous)
        if not ok: return
        try:
            if revision != state.revision: raise ValueError("The document changed. Select the link again.")
            with fitz.open(stream=state.snapshot(), filetype="pdf") as doc:
                updated = {"xref":obj["xref"], "from":fitz.Rect(obj["rect"])}
                if target.strip().startswith("#"):
                    page = int(target.strip()[1:])-1
                    if not 0 <= page < len(doc): raise ValueError("The destination page is outside this PDF.")
                    updated.update(kind=fitz.LINK_GOTO, page=page)
                else:
                    updated.update(kind=fitz.LINK_URI, uri=normalize_uri(target))
                doc[obj["page"]].update_link(updated)
                data = doc.tobytes(garbage=4, deflate=True)
            state.begin_edit(); state.swap_doc_bytes(data); state.mark_modified()
        except Exception as exc:
            messages.report(self.window, "Edit link", "", exc)
