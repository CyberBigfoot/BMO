"""One-step text recognition: notice scans, run OCR, and say what happened."""
from __future__ import annotations

from functools import partial

from PyQt6.QtCore import QObject, QTimer

from app.editor import scans
from app.security import permissions
from app.state.document_job import JobResult, apply_document_bytes
from app.state.settings import get_settings
from app.tools import ocr as ocr_tool


def _work(doc, report, cancelled, *, language, dpi, pages, skip_text_pages=False):
    data, count = ocr_tool.ocr_to_bytes(
        doc, language=language, dpi=dpi, pages=pages, skip_text_pages=skip_text_pages,
        progress=lambda done, total: report(done, total, f"Reading page {done} of {total}…"))
    return JobResult(ok=data is not None, payload=(data, count), cancelled=data is None)


def count_pages(number):
    return f"{number} page" + ("" if number == 1 else "s")


class OcrController(QObject):
    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self._running = False

    # ------------------------------------------------------------- language
    def language(self):
        from app.tools.ocr_languages import installed
        chosen = get_settings().get("ocr_language", "eng")
        present = installed()
        return chosen if chosen in present else ("eng" if "eng" in present else next(iter(sorted(present)), "eng"))

    # -------------------------------------------------------------- notices
    def _tab(self, state):
        return self.window._tab_for_state(state) if state is not None else None

    def _may_change(self, tab):
        return (tab is not None and not tab.secondary_view and tab.state.is_open
                and tab.state.allows(permissions.MODIFY))

    def check_page(self):
        """Suggest recognition when the page on screen is a scan."""
        tab = self.window.current_tab()
        if tab is None or not tab.state.is_open or not hasattr(tab, "notice"):
            return
        index = tab.canvas.current_page
        key = (tab.state.revision, index)
        if getattr(tab, "_scan_checked", None) == key:
            return
        tab._scan_checked = key
        scanned = False
        if not tab.scan_notice_dismissed and self._may_change(tab) and index < tab.state.page_count:
            try:
                scanned = scans.is_scanned(tab.state.doc[index])
            except Exception:
                scanned = False
        if tab.canvas.tool == "edit_text" and not tab.canvas.inline_editor and self.window.right_panel.isVisible():
            self.window.right_panel.show_for_tool("edit_text")
        if not scanned:
            tab.notice.clear("scan")
            return
        if tab.notice.isVisible() and tab.notice.kind not in ("", "scan"):
            return
        self.suggest(tab)

    def suggest(self, tab=None):
        """Show the bar that offers to recognize a scanned document."""
        tab = tab or self.window.current_tab()
        if tab is None or not self._may_change(tab):
            return
        page = tab.canvas.current_page
        actions = [("Recognize text", lambda: self.recognize())]
        if tab.state.page_count > 1:
            actions.append(("This page only", lambda: self.recognize([page])))

        def dismissed():
            tab.scan_notice_dismissed = True
        tab.notice.show_notice("This page is a scan. Recognize its text to search, copy or edit it.",
                               actions, kind="scan", icon="search", on_dismiss=dismissed)

    def offer_at(self, canvas, page_index, point):
        """Someone tried to edit words that are only a picture."""
        scene = canvas.scene_point(page_index, point)
        again = partial(self._edit_at, canvas.state, page_index, point)
        actions = [("Make text editable", lambda: self.recognize([page_index], then=again))]
        canvas.show_click_hint(scene, "This is part of a picture. BMO can read the words in it so you can edit them here.",
                               actions)

    def _edit_at(self, state, page_index, point):
        if self.window.current_state() is not state:
            return
        from app.viewer.pdf_canvas import Tool
        if self.window.current_canvas().tool != Tool.EDIT_TEXT:
            self.window.set_tool(Tool.EDIT_TEXT)
        self.window.editing.edit_at(page_index, point, "text", recognized=True)

    # ------------------------------------------------------------ commands
    def open_dialog(self):
        state = self.window.current_state()
        if not self.window._require(state):
            return
        from PyQt6.QtWidgets import QMessageBox
        if not ocr_tool.is_available():
            QMessageBox.information(self.window, "Recognize text", ocr_tool.unavailable_message())
            return
        if not self.window.editing.finish(state):
            return
        from app.ui.dialogs.ocr_dialog import OcrDialog
        dialog = OcrDialog(self.window, state=state)
        if not dialog.exec():
            return
        values = dialog.values()
        self.recognize(values["pages"], language=values["language"], dpi=values["dpi"])

    def recognize(self, pages=None, *, language=None, dpi=ocr_tool.DEFAULT_DPI, then=None):
        """Recognize *pages* (default: every scanned page) of the open document."""
        window, state = self.window, self.window.current_state()
        if self._running or not window._require(state) or not window._permitted(state, permissions.MODIFY):
            return
        from PyQt6.QtWidgets import QMessageBox
        if not ocr_tool.is_available():
            QMessageBox.information(window, "Recognize text", ocr_tool.unavailable_message())
            return
        if not window.editing.finish(state):
            return
        if language:
            get_settings().set("ocr_language", language)
        if pages is None:
            pages = ocr_tool.scanned_pages(state.doc) or list(range(state.page_count))
        work = partial(_work, language=language or self.language(), dpi=dpi, pages=list(pages))
        self._running = True
        state.current_page = window.current_canvas().current_page
        window._run_job("Recognizing text", work, state=state, label="Reading the page…",
                        on_done=lambda revision, result: self._done(state, revision, result, list(pages), then))

    def _done(self, state, revision, result, pages, then):
        self._running = False
        window, tab = self.window, self._tab(state)
        if result.cancelled:
            window.status.showMessage("Text recognition cancelled. Nothing was changed.", 4000)
            return
        if tab is None or not state.is_open:
            return
        notice = tab.notice
        retry = ("Try again", lambda: self.recognize(pages, then=then))
        options = ("Options…", self.open_dialog)
        if not result.ok:
            notice.show_notice("The text couldn't be recognized. " + (result.message or ""), [retry, options],
                               kind="ocr", icon="info")
            return
        data, count = result.payload
        if not data or not count:
            where = "this page" if len(pages) == 1 else "these pages"
            notice.show_notice(f"No new text was found on {where}. If the scan is faint or in another language, "
                               "change the options and try again.", [options], kind="ocr", icon="info")
            return
        page = tab.canvas.current_page
        if not apply_document_bytes(state, revision, data):
            # Applying now would discard edits made in the meantime.
            notice.show_notice("The document changed while its text was being read, so nothing was applied.",
                               [retry], kind="ocr", icon="info")
            return
        if tab.canvas.current_page != page:
            tab.canvas.go_to_page(page)
        if tab is window.current_tab() and tab.canvas.tool == "edit_text":
            window.right_panel.show_for_tool("edit_text")
        if then is not None:
            notice.clear("scan", "ocr")
            window.status.showMessage("Text recognized. Click any words to edit them.", 6000)
            QTimer.singleShot(0, then)
            return
        from app.viewer.pdf_canvas import Tool
        notice.show_notice(f"Text recognized on {count_pages(count)}. You can now search, copy and edit it.",
                           [("Edit text", lambda: window.set_tool(Tool.EDIT_TEXT)), ("Undo", window.undo)],
                           kind="ocr", icon="check")
        window.status.showMessage(f"Text recognized on {count_pages(count)}", 5000)

    def correct_searchable_text(self):
        """Edit the hidden recognized words and leave the picture alone."""
        window, canvas = self.window, self.window.current_canvas()
        if not window._require(window.current_state()):
            return
        from app.viewer.pdf_canvas import Tool
        window.set_tool(Tool.EDIT_TEXT)
        if canvas.tool == Tool.EDIT_TEXT:
            canvas.searchable_only = True
            window.status.showMessage("Click recognized words to correct what search and copy find. "
                                      "The picture stays as it is.", 8000)
