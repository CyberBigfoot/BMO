"""Reusable, local-first home workspace for BMO.

The widget is deliberately independent from :mod:`app.main_window`: it owns
only presentation and recent-file management, then tells its host what the
user wants to do through Qt signals.  A host typically wires it as follows::

    home.open_requested.connect(window.open_file_dialog)
    home.new_pdf_requested.connect(window.create_blank_pdf)
    home.file_open_requested.connect(window.open_path)
    home.files_dropped.connect(lambda paths: [window.open_path(path) for path in paths])

Call :meth:`refresh` after another part of the application opens, saves, or
otherwise changes the recent-files store.  The component uses the existing
``RecentFiles`` state by default, remains entirely local, and has no document
model dependency.
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QMimeData, Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.state.recent_files import RecentFiles, get_recent_files
from app.state.settings import get_settings
from app.ui import icons, theme as theme_mod

_SYSTEM = "Windows" if sys.platform == "win32" else "desktop's"


def pdf_paths_from_mime_data(mime_data: QMimeData) -> list[str]:
    """Return distinct local PDF paths carried by a drag/drop payload.

    Existence is intentionally not checked here.  A document host may have a
    different filesystem boundary (or want to surface its own missing-file
    message), while this view's responsibility is only recognizing valid PDF
    drops.
    """
    if not mime_data.hasUrls():
        return []
    paths: list[str] = []
    seen: set[str] = set()
    for url in mime_data.urls():
        if not url.isLocalFile():
            continue
        path = url.toLocalFile()
        if not path or Path(path).suffix.lower() != ".pdf":
            continue
        key = str(Path(path))
        if key not in seen:
            seen.add(key)
            paths.append(key)
    return paths


def resume_hint(entry: dict[str, Any]) -> str:
    """Format BMO's zero-based stored view state as human-facing text."""
    view = entry.get("view")
    if not isinstance(view, dict):
        return "Start at page 1"

    try:
        page = max(0, int(view.get("page", 0)))
    except (TypeError, ValueError):
        page = 0
    parts = [f"Resume at page {page + 1}"]

    zoom_mode = view.get("zoom_mode")
    if zoom_mode == "fit_width":
        parts.append("Fit width")
    elif zoom_mode == "fit_page":
        parts.append("Fit page")
    elif zoom_mode == "custom":
        try:
            parts.append(f"{round(float(view.get('zoom', 1)) * 100)}%")
        except (TypeError, ValueError):
            pass
    return " · ".join(parts)


def compact_location(path: Path) -> str:
    """Shorten a deep folder path to ``drive\\…\\folder`` for the recent list.

    The full path stays available through the row's tooltip; the list itself
    only needs enough to tell same-named files apart without dominating a row.
    """
    parts = path.parts
    if len(parts) <= 3:
        return str(path)
    return str(Path(parts[0]) / "…" / parts[-1])


def opened_hint(entry: dict[str, Any]) -> str:
    """Give a compact, non-intrusive indication of recency when available."""
    try:
        timestamp = float(entry.get("ts", 0))
    except (TypeError, ValueError, OSError, OverflowError):
        return ""
    if timestamp <= 0:
        return ""
    try:
        opened = datetime.fromtimestamp(timestamp)
    except (OSError, OverflowError):
        return ""
    now = datetime.now()
    if opened.date() == now.date():
        return f"Opened {opened.strftime('%I:%M %p').lstrip('0')}"
    if opened.year == now.year:
        return f"Opened {opened.strftime('%b')} {opened.day}"
    return f"Opened {opened.strftime('%b')} {opened.day}, {opened.year}"


class DropTarget(QFrame):
    """A keyboard-accessible PDF drop affordance.

    ``files_dropped`` contains local PDF paths.  ``open_requested`` is emitted
    for a click, Enter, or Space so hosts can re-use their normal file picker.
    """

    files_dropped = pyqtSignal(list)
    open_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("HomeDropTarget")
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAccessibleName("Open a PDF or drop PDF files")
        self.setAccessibleDescription(
            "Click to choose a PDF, or drop one or more PDF files here."
        )
        self.setMinimumHeight(116)
        self._dragging = False

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 12)
        layout.setSpacing(3)
        layout.addStretch(1)

        title = QLabel("Drop PDFs here to open")
        title.setObjectName("HomeDropTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(title)

        detail = QLabel("Your files stay on this device.")
        detail.setObjectName("HomeDropDetail")
        detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        detail.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        layout.addWidget(detail)
        layout.addStretch(1)

    @staticmethod
    def pdf_paths(mime_data: QMimeData) -> list[str]:
        """Compatibility-friendly public wrapper for drop parsing."""
        return pdf_paths_from_mime_data(mime_data)

    def set_dragging(self, dragging: bool) -> None:
        if self._dragging == dragging:
            return
        self._dragging = dragging
        self.setProperty("dragging", dragging)
        # Re-polish so the dynamic-property stylesheet applies immediately.
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def dragEnterEvent(self, event) -> None:  # type: ignore[override]
        if self.pdf_paths(event.mimeData()):
            self.set_dragging(True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # type: ignore[override]
        self.set_dragging(False)
        event.accept()

    def dropEvent(self, event) -> None:  # type: ignore[override]
        paths = self.pdf_paths(event.mimeData())
        self.set_dragging(False)
        if paths:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)
        else:
            event.ignore()

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.open_requested.emit()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:  # type: ignore[override]
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.open_requested.emit()
            event.accept()
            return
        super().keyPressEvent(event)


from PyQt6.QtCore import QSize
from PyQt6.QtWidgets import QLineEdit, QMenu, QGridLayout, QButtonGroup


class _FileName(QLabel):
    """Keep long filenames from enlarging the library beyond the window."""
    def __init__(self, text):
        super().__init__(text)
        self.full_text = text
        self.setMinimumWidth(0)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setToolTip(text)

    def resizeEvent(self, event):
        self.setText(self.fontMetrics().elidedText(self.full_text, Qt.TextElideMode.ElideMiddle, self.width()))
        super().resizeEvent(event)


class _RecentFileRow(QFrame):
    open_requested = pyqtSignal(str)
    pin_requested = pyqtSignal(str)
    remove_requested = pyqtSignal(str)

    def __init__(self, entry, parent=None):
        super().__init__(parent)
        self.entry = dict(entry)
        self.path = str(entry.get("path", ""))
        self.setObjectName("HomeRecentRow")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 6, 0, 6)
        layout.setSpacing(12)
        self.open_button = QPushButton()
        self.open_button.setObjectName("HomeRecentOpen")
        self.open_button.setAccessibleName(f"Open {Path(self.path).name}")
        self.open_button.setToolTip(self.path)
        self.open_button.setMinimumWidth(120)
        self.open_button.clicked.connect(lambda: self.open_requested.emit(self.path))
        content = QHBoxLayout(self.open_button)
        content.setContentsMargins(6, 5, 8, 5)
        content.setSpacing(14)
        file_icon = QLabel()
        self.preview = file_icon
        file_icon.setPixmap(icons.pixmap("lock" if entry.get("encrypted") else "document", 34,
                                         "muted" if entry.get("encrypted") else "accent"))
        file_icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        content.addWidget(file_icon)
        text = QWidget()
        text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        text_layout = QVBoxLayout(text)
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(4)
        name = _FileName(Path(self.path).name or self.path)
        name.setObjectName("HomeRecentName")
        text_layout.addWidget(name)
        hint = _FileName(compact_location(Path(self.path).parent))
        hint.setObjectName("HomeRecentHint")
        text_layout.addWidget(hint)
        # Full resume context is also available to assistive technology/tooltips.
        resume = resume_hint(entry)
        self.setAccessibleDescription(resume)
        self.resume_detail = QLabel(resume, self)
        self.resume_detail.hide()
        content.addWidget(text, 1)
        self.open_button.setMinimumHeight(60)
        layout.addWidget(self.open_button, 1)
        self.opened_label = QLabel(opened_hint(entry).removeprefix("Opened ") or "—")
        self.opened_label.setObjectName("HomeRecentHint")
        self.opened_label.setFixedWidth(140)
        layout.addWidget(self.opened_label)
        self.resume_button = QPushButton()
        view = entry.get("view") or {}
        try:
            page = max(0, int(view.get("page", 0))) + 1
        except (ValueError, TypeError):
            page = 1
        self.resume_button.setText(f"Page {page}" if view else "Open")
        self.resume_button.setObjectName("HomeLink")
        self.resume_button.setToolTip(resume or "Open this PDF")
        self.resume_button.setAccessibleName(f"{self.resume_button.text()} — {Path(self.path).name}")
        self.resume_button.setFixedWidth(90)
        self.resume_button.clicked.connect(lambda: self.open_requested.emit(self.path))
        layout.addWidget(self.resume_button)
        self.pin_button = QToolButton()
        pinned = bool(entry.get("pinned"))
        self.pin_button.setIcon(icons.icon("pin", 19, "accent" if pinned else "muted"))
        self.pin_button.setToolTip("Unpin this file" if pinned else "Keep this file pinned")
        self.pin_button.setAccessibleName(self.pin_button.toolTip())
        self.pin_button.clicked.connect(lambda: self.pin_requested.emit(self.path))
        layout.addWidget(self.pin_button)
        self.remove_button = QToolButton()
        self.remove_button.setIcon(icons.icon("more", 19, "muted"))
        self.remove_button.setAccessibleName(f"Options for {Path(self.path).name}")
        self.remove_button.setToolTip("File options")
        menu = QMenu(self)
        menu.addAction("Open", lambda: self.open_requested.emit(self.path))
        menu.addAction("Unpin" if pinned else "Pin", lambda: self.pin_requested.emit(self.path))
        menu.addSeparator()
        menu.addAction("Remove from recent files", lambda: self.remove_requested.emit(self.path))
        self.remove_button.setMenu(menu)
        self.remove_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        layout.addWidget(self.remove_button)

    def set_compact(self, compact):
        self.opened_label.setVisible(not compact)
        self.resume_button.setVisible(not compact)


class HomeWorkspace(QWidget):
    """Local document library, with the same signals as the original Home."""
    open_requested = pyqtSignal()
    new_pdf_requested = pyqtSignal()
    images_pdf_requested = pyqtSignal()
    office_pdf_requested = pyqtSignal()
    scan_requested = pyqtSignal()
    merge_requested = pyqtSignal()
    packet_requested = pyqtSignal()
    folder_search_requested = pyqtSignal()
    file_open_requested = pyqtSignal(str)
    files_dropped = pyqtSignal(list)
    restore_session_requested = pyqtSignal()
    settings_requested = pyqtSignal()
    theme_requested = pyqtSignal(str)
    recent_files_changed = pyqtSignal()

    def __init__(self, parent=None, *, recent_files=None):
        super().__init__(parent)
        self.setObjectName("HomeWorkspace")
        self.setAcceptDrops(True)
        self._recent_files = recent_files if recent_files is not None else get_recent_files()
        self._rows = []
        self._filter = "Home"
        self._sort_name = False
        self._build_ui()
        from app.ui.home_previews import HomePreviews
        self.previews = HomePreviews(self)
        self.previews.ready.connect(self._preview_ready)
        self.refresh_theme()

    @property
    def recent_files(self):
        return self._recent_files

    def set_recent_files(self, recent_files):
        self._recent_files = recent_files
        self.refresh()

    def _button(self, text, icon, signal=None, primary=False):
        button = QPushButton(text)
        button.setObjectName("HomePrimary" if primary else "HomeSecondary")
        icons.themed(button.setIcon, icon, 20, "primary_text" if primary else "text")
        button.setIconSize(QSize(20, 20))
        button.setAccessibleName(text)
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        if signal is not None:
            button.clicked.connect(signal.emit)
        return button

    def _build_ui(self):
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.navigation = QFrame()
        self.navigation.setObjectName("HomeNavigation")
        self.navigation.setFixedWidth(212)
        nav = QVBoxLayout(self.navigation)
        nav.setContentsMargins(12, 24, 12, 16)
        nav.setSpacing(6)
        eyebrow = QLabel("WORKSPACE")
        eyebrow.setObjectName("HomeListHeading")
        nav.addWidget(eyebrow)
        nav.addSpacing(10)
        self.nav_buttons = {}
        group = QButtonGroup(self)
        group.setExclusive(True)
        for name, icon in (("Home", "home"), ("Recent", "history"), ("Pinned", "pin")):
            button = QToolButton()
            button.setText(name)
            button.setObjectName("HomeNavigationButton")
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            button.setIconSize(QSize(22, 22))
            button.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            icons.themed(button.setIcon, icon, 22)
            button.setCheckable(True)
            button.setChecked(name == "Home")
            button.setAccessibleName(name)
            button.clicked.connect(lambda _=False, n=name: self.set_filter(n))
            group.addButton(button)
            nav.addWidget(button)
            self.nav_buttons[name] = button
        nav.addStretch(1)
        nav.addWidget(self._button("Settings", "settings", self.settings_requested))
        self.help_button = self._button("Help", "help")
        nav.addWidget(self.help_button)
        self.theme_control = QToolButton()
        self.theme_control.setObjectName("HomeNavigationButton")
        self.theme_control.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.theme_control.setAccessibleName("Appearance")
        self.theme_control.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.theme_control.setToolTip("Choose light, dark, or system appearance")
        menu = QMenu(self)
        for label, value in (("Light", "light"), ("Dark", "dark"), ("Use system setting", "system")):
            action = menu.addAction(label, lambda _=False, v=value: self.theme_requested.emit(v))
            # Findable with Find a tool (Ctrl+K) from anywhere in the window.
            action.setProperty("command_label", "Use system theme" if value == "system" else f"{label} theme")
            action.setProperty("command_path", "Appearance")
            action.setProperty("keywords", "appearance color mode dark light")
            action.setProperty("description", f"Follow your {_SYSTEM} light or dark setting." if value == "system"
                               else f"Use BMO's {label.lower()} colors.")
        self.theme_control.setMenu(menu)
        self.theme_control.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        nav.addSpacing(12)
        nav.addWidget(self.theme_control)
        foot = QLabel("BMO PDF Suite")
        foot.setObjectName("HomeRecentHint")
        nav.addWidget(foot)
        root.addWidget(self.navigation)

        self.scroll = QScrollArea()
        self.scroll.setObjectName("HomeScroll")
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        body = QWidget()
        body.setObjectName("HomeMain")
        self.main_layout = QVBoxLayout(body)
        self.main_layout.setContentsMargins(44, 34, 36, 24)
        self.main_layout.setSpacing(14)
        top = QHBoxLayout()
        headings = QVBoxLayout()
        self.heading = QLabel("Your documents")
        self.heading.setObjectName("HomeHeading")
        headings.addWidget(self.heading)
        self.subtitle = QLabel("Open a PDF or pick up where you left off.")
        self.subtitle.setObjectName("HomeBody")
        self.subtitle.setWordWrap(True)
        headings.addWidget(self.subtitle)
        top.addLayout(headings, 1)
        self.restore_session_button = self._button("Restore session", "history", self.restore_session_requested)
        top.addWidget(self.restore_session_button, alignment=Qt.AlignmentFlag.AlignTop)
        self.main_layout.addLayout(top)
        self.main_layout.addSpacing(6)
        self.actions = QGridLayout()
        self.actions.setSpacing(10)
        # First row: open and start documents. Second row: turn other files
        # into a PDF. These are the start screen's only route to each command
        # (the ribbon appears once a document is open), so every "create"
        # command on the ribbon's Home tab has a button here.
        self.open_button = self._button("Open PDF", "open", self.open_requested, True)
        self.open_button.setToolTip("Open PDF (Ctrl+O)")
        self.folder_search_button = self._button("Search my PDF folders", "search", self.folder_search_requested)
        self.folder_search_button.setToolTip("Find a phrase in the PDFs in your folders")
        self.new_pdf_button = self._button("New PDF", "document", self.new_pdf_requested)
        self.new_pdf_button.setToolTip("Start a new, empty PDF")
        self.merge_button = self._button("Combine files", "merge", self.merge_requested)
        self.merge_button.setToolTip("Combine PDFs, Word documents and pictures into one new PDF")
        self.images_pdf_button = self._button("Images to PDF", "image", self.images_pdf_requested)
        self.images_pdf_button.setToolTip("Turn pictures into a PDF, one picture per page")
        self.office_pdf_button = self._button("Office to PDF", "office", self.office_pdf_requested)
        self.office_pdf_button.setToolTip("Convert a Word, Excel or PowerPoint file into a PDF")
        self.scan_button = self._button("Scan to PDF", "scan", self.scan_requested)
        self.scan_button.setToolTip("Scan a page with a connected scanner")
        self.packet_button = self._button("Build a Packet", "packet", self.packet_requested)
        self.packet_button.setToolTip("Combine files into one PDF with a linked contents page")
        self.action_buttons = [self.open_button, self.folder_search_button, self.new_pdf_button,
                               self.merge_button, self.images_pdf_button, self.office_pdf_button,
                               self.scan_button, self.packet_button]
        self.main_layout.addLayout(self.actions)
        self.drop_hint = QLabel("You can also drag PDFs into this window.")
        self.drop_hint.setObjectName("HomeRecentHint")
        self.main_layout.addWidget(self.drop_hint)
        self.main_layout.addSpacing(18)
        header = QHBoxLayout()
        self.list_title = QLabel("Recent files")
        self.list_title.setObjectName("HomeSectionTitle")
        header.addWidget(self.list_title, 1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search recent files")
        self.search.setAccessibleName("Search recent files")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(300)
        self.search.setMinimumWidth(240)
        self.search.textChanged.connect(self.refresh)
        header.addWidget(self.search)
        sort = QToolButton()
        icons.themed(sort.setIcon, "sort", 20, "muted")
        sort.setToolTip("Sort files")
        sort.setAccessibleName("Sort files")
        menu = QMenu(sort)
        menu.addAction("Last opened", lambda: self.set_sort(False))
        menu.addAction("Name", lambda: self.set_sort(True))
        sort.setMenu(menu)
        sort.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        header.addWidget(sort)
        self.main_layout.addLayout(header)
        columns = QHBoxLayout()
        columns.setContentsMargins(6, 0, 0, 0)
        columns.addWidget(QLabel("Name"), 1)
        self.opened_heading = QLabel("Last opened")
        self.opened_heading.setFixedWidth(140)
        columns.addWidget(self.opened_heading)
        self.resume_heading = QLabel("Resume")
        self.resume_heading.setFixedWidth(90)
        columns.addWidget(self.resume_heading)
        columns.addSpacing(88)
        self.main_layout.addLayout(columns)
        self._recent_layout = QVBoxLayout()
        self._recent_layout.setSpacing(0)
        self.main_layout.addLayout(self._recent_layout)
        self.main_layout.addStretch(1)
        self.drop_target = DropTarget()
        self.drop_target.setMinimumHeight(76)
        self.drop_target.open_requested.connect(self.open_requested.emit)
        self.drop_target.files_dropped.connect(self.files_dropped.emit)
        self.main_layout.addWidget(self.drop_target)
        footer = QHBoxLayout()
        self._recent_count = QLabel()
        self._recent_count.setObjectName("HomeRecentHint")
        footer.addWidget(self._recent_count, 1)
        self._clear_button = QPushButton("Clear recent history")
        self._clear_button.setObjectName("HomeLink")
        self._clear_button.setToolTip("Remove unpinned history entries. Files on disk and pinned entries are kept.")
        self._clear_button.clicked.connect(self._clear_recent)
        footer.addWidget(self._clear_button)
        self.main_layout.addLayout(footer)
        self.scroll.setWidget(body)
        root.addWidget(self.scroll, 1)
        self._relayout()
        if hasattr(self, "previews") and self.isVisible():
            self.previews.request([row.entry for row in self._rows])

    def set_filter(self, name):
        self._filter = name
        self.nav_buttons[name].setChecked(True)
        self.heading.setText("Pinned files" if name == "Pinned" else "Recent files" if name == "Recent" else "Your documents")
        self.list_title.setText("Pinned files" if name == "Pinned" else "Recent files")
        self.refresh()

    def set_sort(self, by_name):
        self._sort_name = by_name
        self.refresh()

    def refresh(self, *_args):
        entries = [e for e in self._recent_files.items() if isinstance(e, dict) and e.get("path")]
        self._clear_button.setEnabled(any(not e.get("pinned") for e in entries))
        query = self.search.text().strip().casefold()
        filtered = [e for e in entries if (self._filter != "Pinned" or e.get("pinned")) and query in str(e["path"]).casefold()]
        key = (lambda e: Path(e["path"]).name.casefold()) if self._sort_name else (lambda e: -float(e.get("ts", 0) or 0))
        filtered.sort(key=key)
        self._clear_layout(self._recent_layout)
        self._rows.clear()
        for pinned, title in ((True, "PINNED"), (False, "RECENT")):
            group = [e for e in filtered if bool(e.get("pinned")) == pinned]
            if not group:
                continue
            label = QLabel(title)
            label.setObjectName("HomeListHeading")
            self._recent_layout.addWidget(label)
            for entry in group:
                row = _RecentFileRow(entry)
                row.open_requested.connect(self.file_open_requested.emit)
                row.pin_requested.connect(self._toggle_pin)
                row.remove_requested.connect(self._remove_recent)
                self._rows.append(row)
                self._recent_layout.addWidget(row)
        if not filtered:
            message = QLabel("No matching files" if query else "No pinned files yet" if self._filter == "Pinned" else "No recent PDFs yet")
            message.setObjectName("HomeSectionTitle")
            message.setMinimumHeight(100)
            message.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._recent_layout.addWidget(message)
        self._recent_count.setText(f"{len(filtered)} file{'s' if len(filtered) != 1 else ''}")
        session = get_settings().get("last_session", []) or []
        available = [p for p in session if isinstance(p, str) and Path(p).exists()]
        self.restore_session_button.setVisible(bool(available))
        self.restore_session_button.setToolTip(f"Reopen {len(available)} PDFs from your last session")
        self._relayout()
        if hasattr(self, "previews") and self.isVisible():
            self.previews.request([row.entry for row in self._rows])

    refresh_recent_files = refresh

    def _relayout(self):
        scale = max(1, float(get_settings().get("ui_scale", 100))/100)
        compact = self.width() < 1050 * min(scale, 1.4)
        narrow = self.width() < 800
        self.navigation.setFixedWidth(round((164 if narrow else 212) * min(scale, 1.45)))
        self.main_layout.setContentsMargins(20 if compact else 44, 28, 20 if compact else 36, 20)
        columns = 2 if compact else 4
        for i, button in enumerate(self.action_buttons):
            self.actions.addWidget(button, i // columns, i % columns)
        self.actions.setColumnStretch(4, 1 if not compact else 0)
        self.search.setMinimumWidth(170 if compact else 260)
        self.opened_heading.setVisible(not compact)
        self.resume_heading.setVisible(not compact)
        for row in self._rows:
            row.set_compact(compact)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "action_buttons"):
            self._relayout()

    def refresh_theme(self):
        c = theme_mod.palette(get_settings().get("theme", "dark"))
        sheet = f'''
            QWidget#HomeWorkspace, QWidget#HomeMain {{ background: {c['surface']}; }}
            QFrame#HomeNavigation {{ background: {c['bg']}; border-right: 1px solid {c['border']}; }}
            QScrollArea#HomeScroll {{ border: none; background: {c['surface']}; }}
            QLabel#HomeHeading {{ font-size: 26px; font-weight: 700; color: {c['text']}; }}
            QLabel#HomeBody {{ color: {c['muted']}; }}
            QLabel#HomeSectionTitle {{ font-size: 18px; font-weight: 600; }}
            QLabel#HomeListHeading {{ color: {c['muted']}; font-size: 11px; font-weight: 600; padding: 10px 4px 4px; }}
            QLabel#HomeRecentHint, QLabel#HomeDropDetail {{ color: {c['muted']}; font-size: 12px; }}
            QLabel#HomeRecentName {{ font-weight: 600; }}
            QToolButton#HomeNavigationButton {{ text-align: left; padding: 11px 12px; border: none; }}
            QToolButton#HomeNavigationButton:checked {{ background: {c['selection']}; color: {c['accent']}; }}
            QFrame#HomeNavigation QPushButton {{ text-align: left; border: none; padding: 10px 6px; }}
            QPushButton#HomePrimary {{ background: {c['primary']}; color: white; border: none; padding: 10px 16px; }}
            QPushButton#HomeSecondary {{ padding: 10px 14px; }}
            QFrame#HomeRecentRow {{ border-bottom: 1px solid {c['border']}; }}
            QPushButton#HomeRecentOpen {{ border: none; padding: 0; text-align: left; }}
            QPushButton#HomeRecentOpen:hover {{ background: {c['surface_alt']}; }}
            QPushButton#HomeLink {{ color: {c['accent']}; border: none; background: transparent; padding: 5px 4px; }}
            QFrame#HomeDropTarget {{ background: {c['bg']}; border: 1px dashed {c['border']}; border-radius: 6px; }}
            QFrame#HomeDropTarget:hover, QFrame#HomeDropTarget[dragging="true"] {{ border-color: {c['accent']}; background: {c['selection']}; }}
        '''
        import re
        scale = max(.8, min(2, float(get_settings().get("ui_scale", 100))/100))
        self.setStyleSheet(re.sub(r"font-size: (\d+)px", lambda m: f"font-size: {round(int(m[1])*scale)}px", sheet))
        resolved = theme_mod.resolve_theme(get_settings().get("theme", "dark"))
        self.theme_control.setText("System" if get_settings().get("theme") == "system" else resolved.title())
        self.theme_control.setIcon(icons.icon("moon" if resolved == "dark" else "sun", 20))
        self.refresh()

    def _preview_ready(self, path, png):
        from PyQt6.QtGui import QPixmap
        pixmap = QPixmap()
        if not pixmap.loadFromData(png):
            return
        for row in self._rows:
            if row.path == path:
                row.preview.setPixmap(pixmap.scaled(38, 50, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def showEvent(self, event):
        super().showEvent(event)
        if hasattr(self, "previews"):
            self.previews.request([row.entry for row in self._rows])

    def closeEvent(self, event):
        self.previews.shutdown()
        super().closeEvent(event)

    def _toggle_pin(self, path):
        self._recent_files.toggle_pin(path)
        self.refresh()
        self.recent_files_changed.emit()

    def _remove_recent(self, path):
        self._recent_files.remove(path)
        self.refresh()
        self.recent_files_changed.emit()

    def _clear_recent(self):
        self._recent_files.clear()
        self.refresh()
        self.recent_files_changed.emit()

    @staticmethod
    def _clear_layout(layout):
        while layout.count():
            item = layout.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()

    def dragEnterEvent(self, event):
        if pdf_paths_from_mime_data(event.mimeData()):
            self.drop_target.set_dragging(True)
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event):
        self.drop_target.set_dragging(False)
        event.accept()

    def dropEvent(self, event):
        paths = pdf_paths_from_mime_data(event.mimeData())
        self.drop_target.set_dragging(False)
        if paths:
            self.files_dropped.emit(paths)
            event.acceptProposedAction()
        else:
            event.ignore()
