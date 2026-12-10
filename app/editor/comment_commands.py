"""Comment actions people expect from Acrobat and Foxit: delete, reply, edit
the note, set a status and show properties.

The page's right-click menu, the object inspector and the Comments panel all
call these, so each action behaves the same wherever it is started. Every
change is a single undoable edit.
"""
from __future__ import annotations

import fitz
from PyQt6.QtCore import QObject
from PyQt6.QtWidgets import QInputDialog, QMessageBox

from app.editor import annotation_tools as annot
from app.security import permissions

#: Personal review states, as in the Comments panel.
from app.ui.review_panel import REVIEW_STATUSES  # noqa: E402  (re-exported)
from app.ui import messages


def annotation_id(page: fitz.Page, annotation: fitz.Annot) -> str:
    """The Comments panel's id for *annotation* (see ``list_annotations``)."""
    stable = annotation.info.get("id") or ""
    return stable if stable.startswith("bmo-") else f"xref-{annotation.xref}"


def find(state, wanted_id: str) -> tuple[int, int] | None:
    """(page index, xref) of the annotation the Comments panel calls *wanted_id*."""
    if not state or not state.is_open:
        return None
    for entry in annot.list_annotations(state.doc):
        if entry["annotation_id"] == str(wanted_id):
            return entry["page"], entry["xref"]
    return None


def delete(state, page_index: int, xref: int) -> bool:
    """Delete one annotation (with its pop-up and replies) as one undoable edit."""
    page = state.doc[page_index]
    target = page.load_annot(xref)
    if target is None:
        return False
    state.begin_edit()
    page.delete_annot(target)
    state.mark_modified()
    return True


def reply(state, page_index: int, xref: int, text: str) -> bool:
    """Add a reply that Acrobat and Foxit show in the same comment thread."""
    page = state.doc[page_index]
    parent = page.load_annot(xref)
    if parent is None or not text.strip():
        return False
    state.begin_edit()
    annot.add_reply(page, parent, text)
    state.mark_modified()
    return True


def set_note(state, page_index: int, xref: int, text: str) -> bool:
    """Set the note (pop-up text) of any comment, including highlights."""
    page = state.doc[page_index]
    target = page.load_annot(xref)
    if target is None:
        return False
    state.begin_edit()
    target.set_info(content=text)
    target.update()
    state.mark_modified()
    return True


class CommentCommands(QObject):
    """Window-level comment actions with prompts and permission checks."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window

    # ------------------------------------------------------------ helpers
    def _state(self):
        state = self.window.current_state()
        return state if state and state.is_open else None

    def _allowed(self, state) -> bool:
        if state.allows(permissions.ANNOTATE):
            return True
        QMessageBox.information(self.window, "Comments", permissions.LOCKED_MESSAGE)
        return False

    def _annotation(self, state, page_index: int, xref: int):
        """The annotation, bound to its page (PyMuPDF needs the page alive)."""
        try:
            self._page = state.doc[page_index]
            return self._page.load_annot(xref)
        except (IndexError, ValueError, RuntimeError):
            return None

    # ------------------------------------------------------------ actions
    def run(self, action: str, page_index: int, xref: int) -> None:
        """Dispatch *action* ("delete", "reply", "note", "properties" or
        "status:<name>") for the annotation at (*page_index*, *xref*)."""
        if action.startswith("status:"):
            self.set_status(page_index, xref, action.split(":", 1)[1])
        else:
            getattr(self, action)(page_index, xref)

    def run_by_id(self, action: str, ids) -> None:
        """Run *action* from the Comments panel, which knows comments by id.

        Delete applies to every id given, as one undoable edit; the other
        actions apply to the first.
        """
        ids = [ids] if isinstance(ids, str) else list(ids)
        if action == "delete" and len(ids) > 1:
            self.delete_many(ids)
            return
        location = find(self._state(), ids[0]) if ids else None
        if location is None:
            self.window.status.showMessage("That comment is no longer in the document.", 3000)
            return
        self.run(action, *location)

    def delete_many(self, ids) -> None:
        state = self._state()
        if not state or not self._allowed(state):
            return
        wanted = {str(i) for i in ids}
        targets = [(e["page"], e["xref"]) for e in annot.list_annotations(state.doc)
                   if e["annotation_id"] in wanted]
        if not targets:
            return
        canvas = self.window.current_canvas()
        if canvas is not None:
            canvas.clear_object_selection()
        state.begin_edit()
        deleted = 0
        for page_index, xref in targets:
            page = state.doc[page_index]
            target = page.load_annot(xref)
            if target is not None:  # a reply may already be gone with its parent
                page.delete_annot(target)
                deleted += 1
        state.mark_modified()
        self.window.status.showMessage(
            f"{deleted} comment{'s' if deleted != 1 else ''} deleted. Undo (Ctrl+Z) restores them.", 3000)

    def delete(self, page_index: int, xref: int) -> None:
        state = self._state()
        if not state or not self._allowed(state):
            return
        canvas = self.window.current_canvas()
        if canvas is not None:
            canvas.clear_object_selection()
        if delete(state, page_index, xref):
            self.window.status.showMessage("Comment deleted. Undo (Ctrl+Z) restores it.", 3000)

    def reply(self, page_index: int, xref: int) -> None:
        state = self._state()
        if not state or not self._allowed(state):
            return
        target = self._annotation(state, page_index, xref)
        if target is None:
            return
        quoted = (target.info.get("content") or "").strip()
        prompt = (f"Your reply to \u201c{quoted[:80]}\u201d:" if quoted
                  else "Your reply to this comment:")
        text, ok = QInputDialog.getMultiLineText(self.window, "Reply", prompt, "")
        if ok and reply(state, page_index, xref, text):
            self.window.status.showMessage("Reply added", 2500)

    def note(self, page_index: int, xref: int) -> None:
        state = self._state()
        if not state or not self._allowed(state):
            return
        target = self._annotation(state, page_index, xref)
        if target is None:
            return
        if target.type[0] == fitz.PDF_ANNOT_FREE_TEXT:
            self.window.on_textbox_edit_requested(page_index, xref)
            return
        if target.type[0] == fitz.PDF_ANNOT_TEXT:
            self.window.on_note_edit_requested(page_index, xref)
            return
        current = target.info.get("content", "")
        text, ok = QInputDialog.getMultiLineText(
            self.window, "Note", f"Note shown when someone opens this {target.type[1].lower()}:", current)
        if ok and text != current:
            set_note(state, page_index, xref, text)

    def save_file(self, page_index: int, xref: int) -> None:
        """Save the file an Attach file comment holds."""
        state = self._state()
        target = self._annotation(state, page_index, xref) if state else None
        if target is None or target.type[0] != fitz.PDF_ANNOT_FILE_ATTACHMENT:
            return
        from pathlib import Path
        from PyQt6.QtWidgets import QFileDialog
        info = target.file_info or {}
        name = Path(str(info.get("filename") or "attachment")).name
        path, _ = QFileDialog.getSaveFileName(self.window, "Save attached file", name)
        if not path:
            return
        try:
            Path(path).write_bytes(target.get_file())
        except (OSError, RuntimeError, ValueError) as exc:
            messages.report(self.window, "Save attached file", "Couldn't save the file.", exc)
            return
        self.window.status.showMessage(f"Saved {Path(path).name}", 3000)

    def set_status(self, page_index: int, xref: int, status: str) -> None:
        state = self._state()
        target = self._annotation(state, page_index, xref) if state else None
        if target is None or status not in REVIEW_STATUSES:
            return
        # The panel persists through its status_changed signal.
        self.window.sidebar.annotations.set_status(
            annotation_id(state.doc[page_index], target), status, notify=True)

    def properties(self, page_index: int, xref: int) -> None:
        """Select the comment and show its position, size and actions."""
        state = self._state()
        canvas = self.window.current_canvas()
        target = self._annotation(state, page_index, xref) if state else None
        if target is None or canvas is None:
            return
        from app.editor.object_editor import object_at
        from app.viewer.pdf_canvas import Tool
        self.window.set_tool(Tool.SELECT)
        rect = target.rect
        obj = object_at(state.doc[page_index], (rect.tl + rect.br) / 2)
        if obj is not None:
            canvas.select_object(obj)
