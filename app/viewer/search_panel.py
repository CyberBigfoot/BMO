"""Responsive full-text document search (Ctrl+F).

Search work opens a private PyMuPDF document in a worker thread, so extracting
text from a long PDF cannot stall the document canvas.  The panel keeps the
existing attach(canvas, state) API and continues to send simple page/rect hits
to the canvas overlay.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

import fitz
from PyQt6.QtCore import QEvent, QThread, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QApplication,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QToolButton,
    QVBoxLayout,
)

from app.ui import icons


_DEBOUNCE_MS = 250
_SNIPPET_CONTEXT = 52


@dataclass(frozen=True)
class _SearchResult:
    page: int                 # zero-based
    rect: fitz.Rect
    snippet: str


def _compact(text: str) -> str:
    return " ".join(text.split())


def _snippet(text: str, start: int, end: int) -> str:
    """Return a single-line, bounded bit of context around a match."""
    left = max(0, start - _SNIPPET_CONTEXT)
    right = min(len(text), end + _SNIPPET_CONTEXT)
    prefix = _compact(text[left:start])
    match = _compact(text[start:end])
    suffix = _compact(text[end:right])
    beginning = "…" if left else ""
    ending = "…" if right < len(text) else ""
    return f"{beginning}{prefix} {match} {suffix}{ending}".strip()


def _rect_matches_case(page: fitz.Page, rect: fitz.Rect, needle: str) -> bool:
    """Filter PyMuPDF's ASCII case-insensitive search results when requested."""
    return _compact(page.get_textbox(rect)) == _compact(needle)


def _plain_results(
    page: fitz.Page,
    page_number: int,
    needle: str,
    case_sensitive: bool,
) -> list[_SearchResult]:
    text = page.get_text("text")
    flags = 0 if case_sensitive else re.IGNORECASE
    positions = [match.span() for match in re.finditer(re.escape(needle), text, flags)]
    rects = page.search_for(needle)
    if case_sensitive:
        rects = [rect for rect in rects if _rect_matches_case(page, rect, needle)]
    results: list[_SearchResult] = []
    for index, rect in enumerate(rects):
        if positions:
            start, end = positions[min(index, len(positions) - 1)]
        else:
            start, end = 0, min(len(text), len(needle))
        results.append(_SearchResult(page_number, rect, _snippet(text, start, end)))
    return results


def _regex_results(
    page: fitz.Page,
    page_number: int,
    pattern: re.Pattern[str],
    case_sensitive: bool,
    interrupted: Callable[[], bool],
) -> list[_SearchResult]:
    """Map regex matches back to the corresponding page rectangles."""
    text = page.get_text("text")
    candidates: dict[str, list[fitz.Rect]] = {}
    used: dict[str, int] = {}
    results: list[_SearchResult] = []

    for match in pattern.finditer(text):
        if interrupted():
            return results
        token = match.group(0)
        if not token.strip():
            continue
        if token not in candidates:
            rects = page.search_for(token)
            if case_sensitive:
                rects = [rect for rect in rects if _rect_matches_case(page, rect, token)]
            candidates[token] = rects
            used[token] = 0
        position = used[token]
        rects = candidates[token]
        if position >= len(rects):
            continue
        used[token] += 1
        results.append(_SearchResult(
            page_number, rects[position], _snippet(text, match.start(), match.end())))
    return results


def _comment_results(
    page: fitz.Page,
    page_number: int,
    needle: str,
    pattern: re.Pattern[str] | None,
    case_sensitive: bool,
) -> list[_SearchResult]:
    """Match a document's own annotation text, not just its body text.

    Notes and replies are content the user wrote; not being able to search back
    for them is a common complaint. The result points at the annotation's rect
    so activating it navigates to the comment.
    """
    out: list[_SearchResult] = []
    for a in page.annots():
        info = a.info
        haystacks = (info.get("content") or "", info.get("title") or "")
        for text in haystacks:
            if not text:
                continue
            if pattern is not None:
                hit = pattern.search(text)
                span = hit.span() if hit else None
            else:
                source = text if case_sensitive else text.lower()
                target = needle if case_sensitive else needle.lower()
                index = source.find(target)
                span = (index, index + len(target)) if index >= 0 else None
            if span is not None:
                out.append(_SearchResult(
                    page_number, a.rect,
                    "[Comment] " + _snippet(text, span[0], span[1])))
                break        # one hit per annotation is enough to find it
    return out


def _search_document(
    doc: fitz.Document,
    needle: str,
    *,
    case_sensitive: bool,
    regex: bool,
    page_numbers: tuple[int, ...],
    interrupted: Callable[[], bool],
    include_comments: bool = False,
) -> list[_SearchResult]:
    """Search an independently opened document, checking cancellation per page."""
    pattern = re.compile(needle, 0 if case_sensitive else re.IGNORECASE) if regex else None
    results: list[_SearchResult] = []
    for page_number in page_numbers:
        if interrupted():
            break
        page = doc[page_number]
        if pattern is not None:
            results.extend(_regex_results(
                page, page_number, pattern, case_sensitive, interrupted))
        else:
            results.extend(_plain_results(page, page_number, needle, case_sensitive))
        if include_comments:
            results.extend(_comment_results(
                page, page_number, needle, pattern, case_sensitive))
    return results


class _SearchWorker(QThread):
    """One cancellable, isolated search request."""

    results_ready = pyqtSignal(int, object, str)

    def __init__(
        self,
        generation: int,
        source: str | bytes,
        password: str | None,
        needle: str,
        case_sensitive: bool,
        regex: bool,
        page_numbers: tuple[int, ...],
        parent=None,
        include_comments: bool = False,
    ) -> None:
        super().__init__(parent)
        self._generation = generation
        self._source = source
        self._password = password
        self._needle = needle
        self._case_sensitive = case_sensitive
        self._regex = regex
        self._page_numbers = page_numbers
        self._include_comments = include_comments

    def run(self) -> None:  # noqa: D401 - QThread entry point
        from functools import partial
        from app.state.process_worker import isolated_document
        work = partial(_search_work, needle=self._needle,
                       case_sensitive=self._case_sensitive, regex=self._regex,
                       page_numbers=self._page_numbers, include_comments=self._include_comments)
        try:
            results = isolated_document(work, self._source, self._password,
                                        cancelled=self.isInterruptionRequested)
            if not self.isInterruptionRequested():
                self.results_ready.emit(self._generation, results, "")
        except Exception as exc:
            if not self.isInterruptionRequested():
                error = "bad regex" if "error:" in str(exc).lower() or "unterminated" in str(exc) else "Search unavailable"
                self.results_ready.emit(self._generation, [], error)


def _search_work(doc, report, cancelled, **options):
    return _search_document(doc, interrupted=cancelled, **options)


class SearchPanel(QFrame):
    """A debounced search bar with navigable, contextual result snippets."""

    closed = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Panel")
        self.canvas = None
        self.state = None
        self._attached_state = None
        self._hits: list[tuple[int, fitz.Rect]] = []
        self._results: list[_SearchResult] = []
        self._active = -1
        self._generation = 0
        self._searching = False
        self._workers: list[_SearchWorker] = []

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(_DEBOUNCE_MS)
        self._debounce.timeout.connect(self.run_search)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self._shutdown_workers)

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 6, 8, 6)
        root.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(6)

        self.input = QLineEdit()
        self.input.setObjectName("SearchBar")
        self.input.setPlaceholderText("Find in document…")
        self.input.setAccessibleName("Find in document")
        self.input.returnPressed.connect(self.find_next)
        self.input.textChanged.connect(self._on_text_changed)
        self.input.installEventFilter(self)

        self.case_cb = QCheckBox("Aa")
        self.case_cb.setToolTip("Case sensitive")
        self.case_cb.setAccessibleName("Case sensitive")
        self.regex_cb = QCheckBox(".*")
        self.regex_cb.setToolTip("Regular expression")
        self.regex_cb.setAccessibleName("Regular expression")
        self.comments_cb = QCheckBox("💬")
        self.comments_cb.setToolTip("Also search notes, comments and replies")
        self.comments_cb.setAccessibleName("Include comments")
        self.case_cb.stateChanged.connect(self._on_options_changed)
        self.regex_cb.stateChanged.connect(self._on_options_changed)
        self.comments_cb.stateChanged.connect(self._on_options_changed)

        self.scope = QComboBox()
        self.scope.addItem("All pages", "all")
        self.scope.addItem("This page", "current")
        self.scope.setToolTip("Search all pages or the current page")
        self.scope.setAccessibleName("Search scope")
        self.scope.currentIndexChanged.connect(self._on_options_changed)

        self.count = QLabel("")
        self.count.setObjectName("Muted")
        self.count.setMinimumWidth(72)
        self.count.setAlignment(Qt.AlignmentFlag.AlignCenter)

        self.prev_btn = QToolButton()
        self.prev_btn.setIcon(icons.icon("prev"))
        self.prev_btn.setToolTip("Previous match (Shift+Enter)")
        self.prev_btn.setAccessibleName("Previous match")
        self.prev_btn.clicked.connect(self.find_prev)
        self.next_btn = QToolButton()
        self.next_btn.setIcon(icons.icon("next"))
        self.next_btn.setToolTip("Next match (Enter)")
        self.next_btn.setAccessibleName("Next match")
        self.next_btn.clicked.connect(self.find_next)
        self.close_btn = QToolButton()
        self.close_btn.setIcon(icons.icon("close"))
        self.close_btn.setToolTip("Close search (Esc)")
        self.close_btn.setAccessibleName("Close search")
        self.close_btn.clicked.connect(self._close)

        for widget in (
            self.input,
            self.case_cb,
            self.regex_cb,
            self.comments_cb,
            self.scope,
            self.count,
            self.prev_btn,
            self.next_btn,
            self.close_btn,
        ):
            row.addWidget(widget)
        row.setStretch(0, 1)
        root.addLayout(row)

        self.results_list = QListWidget()
        self.results_list.setObjectName("SearchResults")
        self.results_list.setMaximumHeight(176)
        self.results_list.setUniformItemSizes(True)
        self.results_list.setToolTip("Search results. Choose a result to navigate to it.")
        self.results_list.setAccessibleName("Search results")
        self.results_list.itemActivated.connect(self._activate_result)
        self.results_list.itemClicked.connect(self._activate_result)
        self.results_list.installEventFilter(self)
        self.results_list.hide()
        root.addWidget(self.results_list)

        self._update_navigation_enabled()

    # ------------------------------------------------------------- wiring
    def attach(self, canvas, state) -> None:
        """Attach the panel to a new canvas/document without changing callers."""
        if self.canvas is not None and self.canvas is not canvas:
            self.canvas.clear_search_hits()
        self._disconnect_state()
        self._cancel_workers()
        self.canvas = canvas
        self.state = state
        self._clear_results(clear_canvas=False)
        self._attached_state = state
        if state is not None:
            state.changed.connect(self._on_document_changed)
            state.page_changed.connect(self._on_page_changed)
        if self.isVisible() and self.input.text().strip():
            self.run_search()

    def focus_input(self) -> None:
        self.input.setFocus()
        self.input.selectAll()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.input.text().strip() and not self._searching:
            self.run_search()

    def closeEvent(self, event) -> None:
        self._shutdown_workers()
        self._disconnect_state()
        super().closeEvent(event)

    def eventFilter(self, watched, event) -> bool:
        if event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Escape:
                self._close()
                return True
            if (watched is self.input and
                    event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and
                    event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
                self.find_prev()
                return True
            if (watched is self.results_list and
                    event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter)):
                item = self.results_list.currentItem()
                if item is not None:
                    self._activate_result(item)
                return True
        return super().eventFilter(watched, event)

    # ------------------------------------------------------------- search
    def _on_text_changed(self, _text: str) -> None:
        self._invalidate_and_schedule()

    def _on_options_changed(self, _value=None) -> None:
        if self.input.text().strip():
            self.run_search()

    def _on_page_changed(self, _page: int) -> None:
        if self.scope.currentData() == "current" and self.input.text().strip():
            self._invalidate_and_schedule()

    def _on_document_changed(self) -> None:
        if self.isVisible() and self.input.text().strip():
            self._invalidate_and_schedule()

    def _invalidate_and_schedule(self) -> None:
        self._generation += 1
        self._cancel_workers()
        self._clear_results()
        needle = self.input.text().strip()
        if needle and self.state and self.state.is_open:
            self.count.setText("Waiting…")
            self._debounce.start()

    def run_search(self) -> None:
        """Start a search now; typed input reaches here after the debounce."""
        self._debounce.stop()
        self._generation += 1
        generation = self._generation
        self._cancel_workers()
        self._clear_results()

        needle = self.input.text().strip()
        if not needle or not self.state or not self.state.is_open:
            self.count.setText("")
            return
        if self.regex_cb.isChecked():
            try:
                re.compile(needle, 0 if self.case_cb.isChecked() else re.IGNORECASE)
            except re.error:
                self.count.setText("Bad regex")
                return

        try:
            source = self._source_for_search()
        except Exception:
            self.count.setText("Search unavailable")
            return
        if source is None:
            self.count.setText("Search unavailable")
            return

        if self.scope.currentData() == "current":
            page_numbers = (self.state.current_page,)
        else:
            page_numbers = tuple(range(self.state.page_count))
        self._searching = True
        self.count.setText("Searching…")
        self._update_navigation_enabled()

        worker = _SearchWorker(
            generation,
            source,
            getattr(self.state, "password", None),
            needle,
            self.case_cb.isChecked(),
            self.regex_cb.isChecked(),
            page_numbers,
            self,
            self.comments_cb.isChecked(),
        )
        worker.results_ready.connect(self._on_results_ready)
        worker.finished.connect(self._worker_finished)
        self._workers.append(worker)
        worker.start()

    def _source_for_search(self) -> str | bytes | None:
        """Use disk for saved documents and a byte snapshot for unsaved edits."""
        if not self.state or not self.state.doc:
            return None
        if self.state.path and not self.state.is_modified:
            return str(self.state.path)
        data = self.state.snapshot()
        if data is not None:
            return data
        return str(self.state.path) if self.state.path else None

    # Compatibility helpers retained for code that used the old panel methods.
    def _plain_search(self, needle: str) -> list[tuple[int, fitz.Rect]]:
        if not self.state or not self.state.is_open:
            return []
        records = _search_document(
            self.state.doc,
            needle,
            case_sensitive=self.case_cb.isChecked(),
            regex=False,
            page_numbers=tuple(range(self.state.page_count)),
            interrupted=lambda: False,
        )
        return [(record.page, record.rect) for record in records]

    def _regex_search(self, pattern: str) -> list[tuple[int, fitz.Rect]]:
        if not self.state or not self.state.is_open:
            return []
        records = _search_document(
            self.state.doc,
            pattern,
            case_sensitive=self.case_cb.isChecked(),
            regex=True,
            page_numbers=tuple(range(self.state.page_count)),
            interrupted=lambda: False,
        )
        return [(record.page, record.rect) for record in records]

    def _on_results_ready(
        self,
        generation: int,
        records: list[_SearchResult],
        error: str,
    ) -> None:
        if generation != self._generation:
            return
        self._searching = False
        if error:
            self.count.setText(error)
            self._update_navigation_enabled()
            return
        self._results = records
        self._hits = [(record.page, record.rect) for record in records]
        if not self._hits:
            self.count.setText("0 results")
            self._update_navigation_enabled()
            return
        self._active = 0
        self._populate_results()
        self._refresh()

    def _worker_finished(self) -> None:
        worker = self.sender()
        if worker in self._workers:
            self._workers.remove(worker)
            worker.deleteLater()

    def _cancel_workers(self) -> None:
        for worker in tuple(self._workers):
            worker.requestInterruption()
        self._searching = False

    def _shutdown_workers(self) -> None:
        """Avoid destroying a live QThread if the application exits mid-search."""
        self._debounce.stop()
        self._cancel_workers()
        for worker in tuple(self._workers):
            worker.wait(1500)

    def _disconnect_state(self) -> None:
        if self._attached_state is None:
            return
        for signal, slot in (
            (self._attached_state.changed, self._on_document_changed),
            (self._attached_state.page_changed, self._on_page_changed),
        ):
            try:
                signal.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._attached_state = None

    def _clear_results(self, *, clear_canvas: bool = True) -> None:
        self._hits = []
        self._results = []
        self._active = -1
        self.results_list.clear()
        self.results_list.hide()
        if clear_canvas and self.canvas:
            self.canvas.clear_search_hits()
        self._update_navigation_enabled()

    def _populate_results(self) -> None:
        self.results_list.clear()
        for index, result in enumerate(self._results):
            item = QListWidgetItem(f"Page {result.page + 1}  ·  {result.snippet}")
            item.setData(Qt.ItemDataRole.UserRole, index)
            item.setToolTip(result.snippet)
            self.results_list.addItem(item)
        self.results_list.setVisible(bool(self._results))

    # ----------------------------------------------------------- navigate
    def find_next(self) -> None:
        if self._searching:
            return
        if not self._hits:
            self.run_search()
            return
        self._active = (self._active + 1) % len(self._hits)
        self._refresh()

    def find_prev(self) -> None:
        if self._searching or not self._hits:
            return
        self._active = (self._active - 1) % len(self._hits)
        self._refresh()

    def _activate_result(self, item: QListWidgetItem) -> None:
        index = item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(index, int) or not 0 <= index < len(self._hits):
            return
        self._active = index
        self._refresh()

    def _refresh(self) -> None:
        if not self._hits or not 0 <= self._active < len(self._hits):
            self._update_navigation_enabled()
            return
        self.count.setText(f"{self._active + 1} / {len(self._hits)}")
        self._update_navigation_enabled()
        self.results_list.setCurrentRow(self._active)
        page, rect = self._hits[self._active]
        if self.canvas:
            self.canvas.set_search_hits(self._hits, self._active)
        if self.state:
            self.state.set_current_page(page)
        if self.canvas:
            self.canvas.center_on_hit(page, rect)

    def _update_navigation_enabled(self) -> None:
        enabled = bool(self._hits) and not self._searching
        self.prev_btn.setEnabled(enabled)
        self.next_btn.setEnabled(enabled)

    def _close(self) -> None:
        self._debounce.stop()
        self._generation += 1
        self._cancel_workers()
        self._clear_results()
        self.hide()
        self.closed.emit()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape:
            self._close()
        elif (event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and
                event.modifiers() & Qt.KeyboardModifier.ShiftModifier):
            self.find_prev()
        else:
            super().keyPressEvent(event)
