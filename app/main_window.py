"""BMO main window — frameless chrome, multi-tab documents, and all handlers.

This module wires the UI components (title bar, menus, toolbar, sidebar, right
panel, status bar) to the document model and the tool/security/editor modules.
Each open PDF lives in its own :class:`DocumentTab` (own ``DocumentState`` +
``PdfCanvas``); the shared panels are re-pointed at the active tab on switch.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import time
import uuid
from pathlib import Path

import fitz
from PyQt6.QtCore import (
    QByteArray,
    QEvent,
    QFileSystemWatcher,
    QPoint,
    QSize,
    Qt,
    QThread,
    QTimer,
    QUrl,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QDesktopServices,
    QGuiApplication,
    QIcon,
    QImage,
    QKeySequence,
    QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QProgressDialog,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QHBoxLayout,
    QWidget,
)

from app import __product_name__, __version__
from app.editor import annotation_tools as annot
from app.editor import form_handler, text_editor
from app.security import (
    audit_log,
    digital_signatures as digsig,
    encryption,
    integrity,
    permissions,
    redaction,
    redaction_patterns,
    signatures,
)
from app.state.document_state import DocumentState, PasswordRequired, SignedDocumentError
from app.state.recent_files import get_recent_files
from app.state.settings import get_settings
from app.state import crash_recovery
from app.state.recovery_writer import RecoveryWriter
from app.state.document_job import DocumentJob, JobResult, apply_document_bytes
from app.editor import form_designer
from app.tools import (
    attachments as att_tool,
    batch as batch_tool,
    bates as bates_tool,
    compress as compress_tool,
    convert as convert_tool,
    crop as crop_tool,
    docx_import,
    flatten as flatten_tool,
    header_footer as hf_tool,
    image_pdf,
    imposition as imposition_tool,
    merge_files,
    metadata as metadata_tool,
    ocr as ocr_tool,
    page_manager as pm,
    preflight,
    review_export,
    snapshot as snapshot_tool,
    tables as tables_tool,
    watermark as wm_tool,
    xfdf as xfdf_tool,
)
from app.ui import icons, read_aloud as read_aloud_mod, ribbon, theme as theme_mod
from app.ui.command_palette import CommandPalette
from app.ui.job_progress import JobProgressDialog
from app.ui.dialogs.attachments_dialog import AttachmentsDialog
from app.ui.dialogs.cert_sign_dialog import CertSignDialog
from app.ui.dialogs.bates_dialog import BatesDialog
from app.ui.dialogs.batch_dialog import BatchDialog
from app.ui.dialogs.compare_dialog import CompareDialog
from app.ui.dialogs.encrypt_dialog import EncryptDialog
from app.ui.dialogs.properties_dialog import PropertiesDialog
from app.ui.dialogs.goto_dialog import GoToDialog
from app.ui.dialogs.header_footer_dialog import HeaderFooterDialog
from app.ui.dialogs.imposition_dialog import ImpositionDialog
from app.ui.dialogs.merge_files_dialog import MergeFilesDialog
from app.ui.dialogs.password_dialog import PasswordDialog
from app.ui.dialogs.preflight_dialog import PreflightDialog
from app.ui.dialogs.print_dialog import print_document as do_print
from app.ui.dialogs.redact_scan_dialog import RedactFindingsDialog, RedactPatternDialog, coverage_note
from app.ui.dialogs.sanitize_dialog import SanitizeDialog
from app.ui.dialogs.settings_dialog import SettingsDialog
from app.ui.dialogs.signature_dialog import SignatureDialog
from app.ui.dialogs.table_export_dialog import TableExportDialog
from app.ui.dialogs.watermark_dialog import WatermarkDialog
from app.ui.dialogs.welcome_dialog import WelcomeDialog
from app.ui.notices import NoticeBar
from app.ui.right_panel import RightPanel
from app.ui.sidebar import Sidebar
from app.ui.status_bar import StatusBar
from app.ui.title_bar import TitleBar
from app.ui.home_workspace import HomeWorkspace
from app.ui.forms_workspace import FormsWorkspace
from app.utils import clipboard, file_association, shell_merge, sidecar
from app.ui.dialogs.default_app_dialog import DefaultAppDialog
from app.utils.file_utils import unique_path
from app.utils.paths import asset_path
from app.viewer.pdf_canvas import PdfCanvas, Tool
from app.ui import messages
from app.utils.plain_errors import plain

_RESIZE_MARGIN = 8
_PDF_FILTER = "PDF documents (*.pdf);;All files (*.*)"
_MAX_DOWNLOAD_BYTES = 200 * 1024 * 1024   # cap for Open URL
# Floors for the restored splitter layout. A panel must never come back at a
# width that makes its controls unreachable.
_MIN_SIDEBAR_WIDTH = 180
_MIN_RIGHT_PANEL_WIDTH = 220

# Re-check for updates at most once a day on startup (manual checks ignore this).
_UPDATE_CHECK_INTERVAL = 24 * 60 * 60


class _UpdateCheckThread(QThread):
    """Runs the (blocking) network update check off the UI thread."""

    result_ready = pyqtSignal(object)  # updates.UpdateResult

    def run(self) -> None:  # noqa: D401 - QThread entry point
        from app.utils import updates
        self.result_ready.emit(updates.check_for_update())


class DocumentTab(QWidget):
    def __init__(self, state: DocumentState) -> None:
        super().__init__()
        self.state = state
        # Set once this tab has an unsaved copy parked for crash recovery.
        self.recovery_id: str | None = None
        self.recovery_revision = -1
        # A read-only companion view of a document already open elsewhere.
        self.secondary_view = False
        self.canvas = PdfCanvas(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.notice = NoticeBar(self)
        self.scan_notice_dismissed = False
        lay.addWidget(self.notice)
        lay.addWidget(self.canvas)
        # Apply current defaults from settings.
        s = get_settings()
        self.canvas.set_view_mode(s.get("default_view_mode", "continuous"))
        zoom = str(s.get("default_zoom", "fit_width"))
        if zoom in ("fit_page", "fit_width"):
            self.canvas.set_zoom_mode(zoom)
        else:
            try:
                self.canvas.set_zoom(int(zoom) / 100.0)
            except ValueError:
                self.canvas.set_zoom_mode("fit_width")
        self.canvas.set_document(state)


_UNSET = object()   # "argument not supplied", where None is itself meaningful


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setContentsMargins(_RESIZE_MARGIN, _RESIZE_MARGIN, _RESIZE_MARGIN, _RESIZE_MARGIN)
        self.setMouseTracking(True)
        self._resize_drag = None
        self.setWindowTitle(__product_name__)
        # Use the real brand icon (multi-size .ico) so the taskbar/alt-tab icon
        # matches the logo instead of the monochrome line glyph.
        icon_file = asset_path("bmo_icon.ico")
        if icon_file.exists():
            self.setWindowIcon(QIcon(str(icon_file)))
        else:
            self.setWindowIcon(icons.icon("logo", 32, "accent"))
        self.resize(1280, 820)
        self.setMinimumSize(640, 480)
        self.setAcceptDrops(True)
        self.crop_all_pages = lambda: False
        # In-flight background jobs, interrupted and joined on close.
        self._jobs: list[DocumentJob] = []
        self._recovery_writer = RecoveryWriter(self)
        self._recovery_writer.failed.connect(self._recovery_failed, Qt.ConnectionType.QueuedConnection)
        # Set by the pattern-scan flow: also scrub metadata/attachments when
        # the marks are applied.
        self._pending_sanitize_on_apply = False

        # Watch open files for external changes (offer to reload).
        self._fs_watcher = QFileSystemWatcher(self)
        self._fs_watcher.fileChanged.connect(self._on_file_changed_on_disk)
        self._reload_pending: set[str] = set()

        self.read_aloud = read_aloud_mod.ReadAloud(self)
        self._presenting = False
        self._pre_present: dict = {}
        self._focus_reading = False
        self._pre_focus: dict = {}
        self._unsaved_review_metadata: dict[int, dict[str, dict]] = {}

        # --- chrome ---
        self.title_bar = TitleBar(self)
        self.title_bar.minimize_requested.connect(self.showMinimized)
        self.title_bar.maximize_requested.connect(self._toggle_max_restore)
        self.title_bar.close_requested.connect(self.close)
        self.title_bar.search_submitted.connect(self._search_from_titlebar)

        from app.editor.editing_controller import EditingController
        from app.tools.ocr_controller import OcrController
        self.editing = EditingController(self)
        self.ocr = OcrController(self)
        from app.editor.forms_controller import FormsController
        self.form_commands = FormsController(self)
        from app.editor.comment_commands import CommentCommands
        self.comments = CommentCommands(self)
        from app.security.health_controller import HealthController
        self.health = HealthController(self)
        from app.tools.scan_controller import ScanController
        self.scans = ScanController(self)
        from app.tools.standards_controller import StandardsController
        self.standards = StandardsController(self)
        self.ribbon = ribbon.build_ribbon(self)
        ribbon.apply_tool_keys(self, bool(get_settings().get("single_key_tools", True)))

        # --- body ---
        self.sidebar = Sidebar(self)
        self.right_panel = RightPanel(self)
        self.home = HomeWorkspace(self)
        self.home.open_requested.connect(self.open_file_dialog)
        self.home.new_pdf_requested.connect(self.create_blank_pdf)
        self.home.images_pdf_requested.connect(self.create_pdf_from_images)
        self.home.office_pdf_requested.connect(self.import_docx)
        self.home.scan_requested.connect(self.scans.capture)
        self.home.merge_requested.connect(self.merge_files_into_pdf)
        self.home.packet_requested.connect(self.build_packet)
        self.home.folder_search_requested.connect(self.search_pdf_folders)
        self.home.settings_requested.connect(self.show_settings)
        self.home.help_button.setMenu(self.help_menu)
        self.home.theme_requested.connect(self.set_theme)
        self.home.restore_session_requested.connect(self.restore_previous_session)
        self.home.file_open_requested.connect(self.open_path)
        self.home.files_dropped.connect(self._open_dropped_paths)
        self.home.recent_files_changed.connect(self.rebuild_recent_menu)
        self.tabs = QTabWidget()
        self.tabs.setDocumentMode(True) if hasattr(self.tabs, "setDocumentMode") else None
        self.tabs.setTabsClosable(True)
        self.tabs.setMovable(True)
        # Keep the start of the name visible and elide the end (…) on long names;
        # the full name is always available as a tooltip.
        self.tabs.tabBar().setElideMode(Qt.TextElideMode.ElideRight)
        self.tabs.tabBar().setExpanding(False)
        self.tabs.tabCloseRequested.connect(self._close_tab_index)
        self.tabs.currentChanged.connect(self._on_tab_changed)
        self.tabs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tabs.customContextMenuRequested.connect(self._tab_context_menu)
        self.tabs.tabBar().hide()
        self.title_bar.bind_window(self)

        from app.viewer.search_panel import SearchPanel
        self.search_panel = SearchPanel()
        self.search_panel.hide()

        center = QWidget()
        cv = QVBoxLayout(center)
        cv.setContentsMargins(0, 0, 0, 0)
        cv.setSpacing(0)
        cv.addWidget(self.search_panel)
        cv.addWidget(self.tabs, 1)
        self.document_workspace = center

        self.workspace_stack = QStackedWidget()
        self.workspace_stack.addWidget(self.home)
        self.workspace_stack.addWidget(self.document_workspace)

        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.splitter.addWidget(self.sidebar)
        self.splitter.addWidget(self.workspace_stack)
        self.splitter.addWidget(self.right_panel)
        self.splitter.setStretchFactor(1, 1)
        # Without this a stored (or dragged) size of 0 collapses a panel
        # entirely, even one with a fixed width, and it can't be dragged back.
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setSizes([240, 800, 220])

        self.status = StatusBar(self)
        self.status.health_requested.connect(self.health.show)
        from app.ui.navigation_rail import NavigationRail
        self.navigation_rail = NavigationRail(self)
        body = QWidget()
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)
        body_layout.addWidget(self.navigation_rail)
        body_layout.addWidget(self.splitter, 1)

        container = QWidget()
        # Child controls inherit the normal content cursor when leaving the border.
        container.setCursor(Qt.CursorShape.ArrowCursor)
        root = QVBoxLayout(container)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.title_bar)
        root.addWidget(self.ribbon)
        root.addWidget(body, 1)
        root.addWidget(self.status)
        self.setCentralWidget(container)

        # --- sidebar wiring (shared across tabs) ---
        self.sidebar.navigate.connect(self.go_to_page)
        self.sidebar.pages_reordered.connect(self._on_pages_reordered)
        self.sidebar.thumb_context.connect(self.on_thumb_context)
        self.sidebar.annot_activated.connect(self._on_annot_activated)
        self.sidebar.annotations.status_changed.connect(self._save_review_status)
        self.sidebar.annotations.export_requested.connect(self.export_review_records)
        self.sidebar.annotations.comment_action.connect(self.comments.run_by_id)
        self.sidebar.tabs.currentChanged.connect(self._resize_sidebar_for_active_panel)

        self._extra_shortcuts()
        self._setup_timers()
        # Follow the Windows light/dark setting live when the theme is "system".
        try:
            QApplication.instance().styleHints().colorSchemeChanged.connect(
                self._on_system_color_scheme_changed)
        except Exception:
            pass  # older Qt without the signal: startup detection still applies
        QApplication.instance().installEventFilter(self)
        self.rebuild_recent_menu()
        self._update_chrome_state()
        self._show_home_workspace()
        self._update_document_command_state()
        self._restore_window_state()

    # ===================================================================
    #  Tab / document management
    # ===================================================================
    def open_from_shell(self, path: str) -> None:
        """Bring the existing editor forward for a file-manager request."""
        if self.isMinimized():
            self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        self.raise_()
        self.activateWindow()
        self.open_path(path)

    def open_path(self, path: str | Path) -> bool:
        path = Path(path)
        if not path.exists():
            QMessageBox.warning(self, "Open PDF", "BMO can't find this file. It may have been "
                                f"moved, renamed or deleted:\n\n{path}")
            return False
        # Already open? activate it.
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if tab.state.path and tab.state.path.absolute() == path.absolute():
                self.tabs.setCurrentIndex(i)
                self._show_document_workspace()
                self._update_document_command_state()
                return True
        state = DocumentState()
        password = None
        retry = False
        while True:
            try:
                state.open_path(path, password)
                break
            except PasswordRequired:
                password = PasswordDialog.get_password(path.name, retry, self)
                if password is None:
                    return False
                retry = True
            except Exception as exc:
                messages.report(self, "Open PDF", "Couldn't open the document.", exc, "critical")
                return False
        view = get_recent_files().view_state(str(path))
        tab = self._add_tab(state)
        get_recent_files().add(str(path), encrypted=state.is_encrypted)
        get_settings().set("last_file", str(path))
        self.rebuild_recent_menu()
        self._watch_file(path)
        file_association.add_to_recent_docs(path)   # Windows jump list
        self._audit(state).log("open", path=str(path))
        if view:
            # After the event loop has laid the pages out.
            QTimer.singleShot(0, lambda t=tab, v=view: self._restore_view_state(t, v))
        return True

    def _add_tab(self, state: DocumentState) -> DocumentTab:
        tab = DocumentTab(state)
        self._connect_canvas(tab.canvas)
        state.modified_changed.connect(lambda _=False, t=tab: self._refresh_tab_title(t))
        state.changed.connect(lambda t=tab: self._on_state_changed(t))
        idx = self.tabs.addTab(tab, "")
        self._install_tab_close_button(tab, idx)
        self._refresh_tab_title(tab)
        self.tabs.setCurrentIndex(idx)
        self._show_document_workspace()
        # Start with document actions; switching existing documents retains the tab.
        self.select_ribbon_tab("File")
        self._update_document_command_state()
        if state.has_signatures:
            self.health.validate(state, show=False)
        return tab

    def open_second_view(self) -> None:
        """Open a second, read-only view of the current document.

        ``open_path`` dedupes by path and just activates the existing tab, so
        there is otherwise no way to look at two places in one document at
        once. This is deliberately a *separate* DocumentState on the same file
        rather than a split pane: one canvas per tab is an assumption baked
        through the window, and two canvases over one state would also mean two
        render threads and two pixmap caches.
        """
        st = self.current_state()
        if not self._require(st):
            return
        if not st.path:
            QMessageBox.information(
                self, "BMO",
                "Save this document first — a second view reads it from disk.")
            return
        if st.is_modified and QMessageBox.question(
                self, "Open a second view",
                "The second view reads the last saved version, so unsaved "
                "changes won't appear in it.\n\nOpen it anyway?") != \
                QMessageBox.StandardButton.Yes:
            return
        state = DocumentState()
        try:
            state.open_path(st.path, st.password)
        except Exception as exc:
            messages.report(self, "Second view", "Couldn't open a second view.", exc, "critical")
            return
        tab = self._add_tab(state)
        tab.secondary_view = True
        self._refresh_tab_title(tab)
        self.status.showMessage(
            "Second view opened — it's read-only; edit in the original tab", 6000)

    def import_docx(self) -> None:
        """Open a Word document by converting it to PDF first.

        The result opens as an *unsaved* tab rather than being written next to
        the source, so BMO never drops a file into the user's folder without
        being asked — Save As decides where it lands.
        """
        src, _ = QFileDialog.getOpenFileName(
            self, "Open Office document", "",
            "Office documents (*.docx *.doc *.xlsx *.pptx);;All files (*.*)")
        if not src:
            return
        source = Path(src)
        engines = docx_import.available_engines()
        if source.suffix.lower() == ".doc" and engines[0].key == "builtin":
            QMessageBox.information(
                self, "Open Office document",
                "Legacy .doc files need Microsoft Word or LibreOffice "
                "installed.\n\nRe-save it as .docx and try again.")
            return

        def work(doc, report, cancelled):
            tmp_dir = tempfile.mkdtemp()
            target = Path(tmp_dir) / (source.stem + ".pdf")
            try:
                from app.tools.office_import import convert_to_pdf
                used = convert_to_pdf(
                    source, target, progress=lambda d, t, label: (
                        report(d, t, label) or cancelled()))
                return JobResult(ok=True, payload=(target.read_bytes(), used))
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)

        def done(_rev, result: JobResult) -> None:
            if result.cancelled:
                self.status.showMessage("Conversion cancelled", 3000)
                return
            if not result.ok:
                messages.report(self, "Open Office document", "The document couldn't be turned into a PDF.", result.message, "critical")
                return
            data, used = result.payload
            state = DocumentState()
            try:
                state.load_bytes(data)
            except Exception as exc:
                messages.report(self, "Open Office document", "The converted file wouldn't open.", exc, "critical")
                return
            self._add_tab(state)
            note = ("" if used != "Built-in converter" else
                    " — layout is approximate; install Word or LibreOffice "
                    "for improved layout fidelity")
            self.status.showMessage(
                f"Converted with {used}{note}. Save it when you're ready.",
                9000)

        self._run_job(f"Converting {source.name}", work, source=None, state=None,
                      label="Converting Office document…", on_done=done)

    def create_blank_pdf(self) -> None:
        """Create a local, unsaved one-page PDF from the Home workspace."""
        state = DocumentState()
        state.new_blank()
        self._add_tab(state)
        self.status.showMessage("New blank PDF — save it when you're ready", 3500)

    # Name used by the ribbon: keep the Home-facing API explicit while making
    # the command handler easy to discover in the File group.
    new_blank_document = create_blank_pdf

    def create_pdf_from_images(self) -> None:
        """Build a local PDF from one or more image files and open it unsaved."""
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Create PDF from images", "",
            "Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp *.gif *.webp);;All files (*.*)")
        if not paths:
            return
        paper, ok = QInputDialog.getItem(
            self, "Images to PDF", "How big should each page be?",
            ["The size of each picture", "Letter (8.5 \u00d7 11 in)", "A4 (210 \u00d7 297 mm)"], 0, False)
        if not ok:
            return
        page_size = {"The size of each picture": "auto", "Letter (8.5 \u00d7 11 in)": "letter",
                     "A4 (210 \u00d7 297 mm)": "a4"}[paper]
        try:
            with self._busy("Creating PDF…"):
                data = image_pdf.image_pdf_bytes(paths, page_size=page_size)
        except Exception as exc:
            messages.report(self, "Images to PDF", "Couldn't create the PDF.", exc, "critical")
            return
        state = DocumentState()
        state.load_bytes(data)
        self._add_tab(state)
        self.status.showMessage(
            f"Created {len(paths)}-page image PDF — save it when you're ready", 3500)

    def build_packet(self):
        from app.ui.dialogs.packet_dialog import build_packet
        build_packet(self)

    def fill_from_profile(self):
        from app.ui.dialogs.profile_fill_dialog import fill_from_profile
        fill_from_profile(self)

    def check_before_sharing(self):
        from app.ui.dialogs.sharing_check_dialog import check_before_sharing
        check_before_sharing(self)

    def search_pdf_folders(self):
        from app.ui.dialogs.folder_search_dialog import search_folders
        search_folders(self)

    def merge_files_into_pdf(self, paths: list[str] | None = None) -> None:
        """Combine loose PDFs, Word files and pictures into one new PDF.

        The same dialog Explorer's "Merge into PDF with BMO" verb opens — this
        is the in-app door to it. Needs no document open, so it's on the Open
        menu rather than the Pages tab (where ``merge_pdf`` merges *into* the
        document you're already reading).
        """
        dlg = MergeFilesDialog(paths or [], self)
        if not dlg.exec() or dlg.result_path is None:
            return
        if dlg.open_when_done:
            self.open_path(dlg.result_path)
        else:
            self.status.showMessage(f"Merged PDF saved to {dlg.result_path}", 6000)

    def _open_dropped_paths(self, paths: list[str]) -> None:
        for path in paths:
            self.open_path(path)

    def restore_previous_session(self) -> None:
        paths = get_settings().get("last_session", []) or []
        opened = 0
        for path in paths:
            if isinstance(path, str) and Path(path).exists() and self.open_path(path):
                opened += 1
        self.status.showMessage(
            f"Restored {opened} document{'s' if opened != 1 else ''}" if opened
            else "No previous documents are available to restore", 3000)

    def _show_home_workspace(self) -> None:
        if hasattr(self, "workspace_stack"):
            self.workspace_stack.setCurrentWidget(self.home)
        self.sidebar.hide()
        self.right_panel.hide()
        self.ribbon.hide()
        self.status.hide()
        self.navigation_rail.hide()
        self.title_bar.set_home(True)
        # Back at the start screen every document action is disabled, so the
        # File tab (Open, recent files, settings) is the only useful one.
        self.home.refresh()
        self._update_document_command_state()

    def select_ribbon_tab(self, name: str) -> None:
        """Activate a ribbon tab programmatically, mirroring a tab-strip click."""
        entry = getattr(self, "ribbon_tabs", {}).get(name)
        if entry:
            index, button = entry
            button.setChecked(True)
            self.ribbon_stack.setCurrentIndex(index)
            if hasattr(self, "ribbon_tab_scroll"):
                self.ribbon_tab_scroll.ensureWidgetVisible(button)

    def _show_document_workspace(self) -> None:
        if not self.current_state():
            return
        self.workspace_stack.setCurrentWidget(self.document_workspace)
        self.ribbon.show()
        self.status.show()
        self.navigation_rail.show()
        self.title_bar.set_home(False)
        self.sidebar.setVisible(bool(get_settings().get("sidebar_visible", True)))
        canvas = self.current_canvas()
        self._on_page_changed(canvas.current_page)
        self._on_zoom_changed(canvas.zoom)
        self._update_document_command_state()

    def _install_tab_close_button(self, tab: DocumentTab, idx: int) -> None:
        """Give each tab a themed close (×) button on its right side. The
        stylesheet hid the native close button, so we supply our own icon."""
        btn = QToolButton()
        btn.setObjectName("TabClose")
        icons.themed(btn.setIcon, "close", 12, "muted")
        btn.setIconSize(QSize(12, 12))
        btn.setToolTip("Close tab")
        btn.setAccessibleName("Close tab")
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setAutoRaise(True)
        btn.clicked.connect(lambda _=False, t=tab: self._close_tab_index(self.tabs.indexOf(t)))
        self.tabs.tabBar().setTabButton(idx, QTabBar.ButtonPosition.RightSide, btn)

    def _connect_canvas(self, canvas: PdfCanvas) -> None:
        canvas.set_canvas_color(
            theme_mod.palette(get_settings().get("theme", "dark"))["canvas"])
        canvas.page_changed.connect(self._on_page_changed)
        canvas.zoom_changed.connect(self._on_zoom_changed)
        canvas.content_edit_requested.connect(self.editing.edit_at)
        canvas.note_requested.connect(self.on_note_requested)
        canvas.stamp_requested.connect(self.on_stamp_requested)
        canvas.textbox_requested.connect(self.on_textbox_requested)
        canvas.add_text_requested.connect(self.on_add_text_requested)
        canvas.insert_text_requested.connect(self.on_insert_text_requested)
        canvas.replace_text_requested.connect(self.on_replace_text_requested)
        canvas.callout_requested.connect(self.on_callout_requested)
        canvas.attach_file_requested.connect(self.on_attach_file_requested)
        canvas.link_requested.connect(self.on_link_requested)
        canvas.link_activated.connect(self.open_document_link)
        canvas.link_edit_requested.connect(self.editing.edit_link)
        canvas.object_selected.connect(lambda obj, c=canvas: self.right_panel.show_object(obj) if c is self.current_canvas() else None)
        canvas.operation_failed.connect(lambda message: messages.report(self, "Edit object", "", message))
        canvas.crop_requested.connect(self.on_crop_requested)
        canvas.signature_area_requested.connect(self.on_signature_area_requested)
        canvas.textbox_edit_requested.connect(self.on_textbox_edit_requested)
        canvas.note_edit_requested.connect(self.on_note_edit_requested)
        canvas.comment_action_requested.connect(self.comments.run)
        canvas.text_selection_changed.connect(self._on_text_selection_changed)
        canvas.formfield_requested.connect(self.on_formfield_requested)
        canvas.snapshot_requested.connect(self.on_snapshot_requested)
        canvas.measured.connect(lambda text: self.status.showMessage(text, 6000))

    def current_tab(self) -> DocumentTab | None:
        w = self.tabs.currentWidget()
        return w if isinstance(w, DocumentTab) else None

    def current_state(self) -> DocumentState | None:
        tab = self.current_tab()
        return tab.state if tab else None

    def current_canvas(self) -> PdfCanvas | None:
        tab = self.current_tab()
        return tab.canvas if tab else None

    def _on_tab_changed(self, _index: int) -> None:
        if self.read_aloud.speaking:
            self.read_aloud.stop()
        tab = self.current_tab()
        state = tab.state if tab else None
        canvas = tab.canvas if tab else None
        self.sidebar.set_document(
            state, lambda: state.current_page if state else 0,
            self._review_metadata_for_state(state) if state else {})
        previous_canvas = self.right_panel.canvas
        if previous_canvas and previous_canvas is not canvas and previous_canvas.inline_editor:
            if not previous_canvas.inline_editor.finish():
                previous_tab = self._tab_for_state(previous_canvas.state)
                self.tabs.setCurrentWidget(previous_tab)
                return
        self.right_panel.set_canvas(canvas)
        self.search_panel.attach(canvas, state)
        if canvas:
            if canvas.inline_editor:
                self.right_panel.show()
            else:
                self.right_panel.hide()
                canvas.set_tool(Tool.SELECT)
            self._tool_actions[canvas.tool].setChecked(True)
            self.active_tool_label.setText("Active: Edit text" if canvas.inline_editor else "Active: Select")
            self._sync_view_actions(canvas)
            self._on_zoom_changed(canvas.zoom)
            self._on_page_changed(canvas.current_page)
        else:
            self.right_panel.hide()
        self.status.update_document(state, canvas)
        self._update_title()
        self._show_document_workspace() if state else self._show_home_workspace()
        self._update_document_command_state()

    def close_current_tab(self) -> None:
        idx = self.tabs.currentIndex()
        if idx >= 0:
            self._close_tab_index(idx)

    def _close_tab_index(self, index: int) -> None:
        tab = self.tabs.widget(index)
        if not isinstance(tab, DocumentTab):
            return
        if not self.editing.finish(tab.state):
            return
        if tab.state.is_modified and not self._confirm_discard(tab.state):
            return
        self._remember_view_state(tab)
        path = tab.state.path
        self._discard_recovery_for(tab.state)
        tab.canvas.shutdown()
        tab.state.close()
        self.tabs.removeTab(index)
        self.title_bar.sync_tabs()
        tab.deleteLater()
        if path:
            self._unwatch_file(path)
        if self.tabs.count() == 0:
            self.status.update_document(None)
            self._update_title()
            self._show_home_workspace()
        self._update_document_command_state()

    def _confirm_discard(self, state: DocumentState) -> bool:
        res = QMessageBox.question(
            self, "BMO",
            f"“{state.display_name}” has unsaved changes. Save before closing?",
            QMessageBox.StandardButton.Save | QMessageBox.StandardButton.Discard
            | QMessageBox.StandardButton.Cancel)
        if res == QMessageBox.StandardButton.Cancel:
            return False
        if res == QMessageBox.StandardButton.Save:
            return self._do_save(state)
        return True

    def _refresh_tab_title(self, tab: DocumentTab) -> None:
        idx = self.tabs.indexOf(tab)
        if idx < 0:
            return
        dot = " ●" if tab.state.is_modified else ""
        suffix = "  (view 2)" if getattr(tab, "secondary_view", False) else ""
        self.tabs.setTabText(idx, f"{tab.state.display_name}{suffix}{dot}")
        self.tabs.setTabToolTip(
            idx,
            f"{tab.state.display_name} — read-only second view"
            if suffix else tab.state.display_name)
        self.tabs.setTabIcon(idx, icons.icon("lock" if tab.state.is_encrypted else "logo", 14,
                                             "amber" if tab.state.is_encrypted else "muted"))
        self.title_bar.sync_tabs()
        if tab is self.current_tab():
            self._update_title()
            self.status.update_document(tab.state, tab.canvas)

    def _on_state_changed(self, tab: DocumentTab) -> None:
        if tab is self.current_tab():
            self.status.update_document(tab.state, tab.canvas)
            self.sidebar.page_count.setText(f"{tab.state.page_count} pages")
            self._on_page_changed(tab.canvas.current_page)
            self._refresh_review_panel(tab.state)
            self._update_document_command_state()

    def _tab_context_menu(self, pos: QPoint) -> None:
        from PyQt6.QtWidgets import QMenu
        idx = self.tabs.tabBar().tabAt(pos)
        if idx < 0:
            return
        menu = QMenu(self)
        menu.addAction("Close", lambda: self._close_tab_index(idx))
        menu.addAction("Close Other Tabs", lambda: self._close_others(idx))
        menu.exec(self.tabs.mapToGlobal(pos))

    def _close_others(self, keep: int) -> None:
        keep_widget = self.tabs.widget(keep)
        for i in reversed(range(self.tabs.count())):
            if self.tabs.widget(i) is not keep_widget:
                self._close_tab_index(i)

    # ===================================================================
    #  Reading-position memory (stored per file in recent.json)
    # ===================================================================
    def _remember_view_state(self, tab: DocumentTab) -> None:
        st, canvas = tab.state, tab.canvas
        if not st.path or not st.is_open:
            return
        get_recent_files().set_view_state(str(st.path), {
            "page": canvas.current_page,
            "zoom_mode": canvas.zoom_mode,
            "zoom": round(canvas.zoom, 4),
            "view_mode": canvas.view_mode,
        })

    def _restore_view_state(self, tab: DocumentTab, view: dict) -> None:
        if self.tabs.indexOf(tab) < 0 or not tab.state.is_open:
            return   # tab already closed again
        canvas = tab.canvas
        mode = view.get("view_mode")
        if mode in ("single", "continuous", "two_page") and mode != canvas.view_mode:
            canvas.set_view_mode(mode)
        zm = view.get("zoom_mode")
        if zm in ("fit_page", "fit_width"):
            if zm != canvas.zoom_mode:
                canvas.set_zoom_mode(zm)
        elif zm == "custom":
            try:
                canvas.set_zoom(float(view.get("zoom", 1.0)))
            except (TypeError, ValueError):
                pass
        try:
            page = int(view.get("page", 0) or 0)
        except (TypeError, ValueError):
            page = 0
        if 0 < page < tab.state.page_count:
            canvas.go_to_page(page)
            if tab is self.current_tab():
                self.status.showMessage(f"Resumed at page {page + 1}", 2500)
        if tab is self.current_tab():
            self._sync_view_actions(canvas)

    # ===================================================================
    #  Drag & drop — open PDFs dropped from Explorer
    # ===================================================================
    def dragEnterEvent(self, event) -> None:
        if self._dropped_pdfs(event.mimeData()):
            event.acceptProposedAction()
        else:
            super().dragEnterEvent(event)

    def dropEvent(self, event) -> None:
        paths = self._dropped_pdfs(event.mimeData())
        if not paths:
            super().dropEvent(event)
            return
        event.acceptProposedAction()
        for p in paths:
            self.open_path(p)

    @staticmethod
    def _dropped_pdfs(mime) -> list[str]:
        if mime is None or not mime.hasUrls():
            return []
        return [u.toLocalFile() for u in mime.urls()
                if u.isLocalFile() and u.toLocalFile().lower().endswith(".pdf")]

    # ===================================================================
    #  External-change watcher — offer to reload when the file changes
    # ===================================================================
    def _watch_file(self, path) -> None:
        p = str(path)
        if p and p not in self._fs_watcher.files():
            self._fs_watcher.addPath(p)

    def _unwatch_file(self, path) -> None:
        p = str(path)
        still_open = any(
            isinstance(self.tabs.widget(i), DocumentTab)
            and str(self.tabs.widget(i).state.path) == p
            for i in range(self.tabs.count()))
        if p and not still_open:
            self._fs_watcher.removePath(p)

    def _rewatch_file(self, path) -> None:
        # os.replace-style saves can drop the watch; re-arm it.
        p = str(path)
        self._fs_watcher.removePath(p)
        if Path(p).exists():
            self._fs_watcher.addPath(p)

    def _on_file_changed_on_disk(self, path: str) -> None:
        self.home.previews.invalidate(path)
        if path in self._reload_pending:
            return
        self._reload_pending.add(path)
        # Coalesce the burst of change events a single write produces.
        timer = QTimer(self)
        timer.setSingleShot(True)
        timer.timeout.connect(lambda p=path: self._maybe_prompt_reload(p))
        timer.timeout.connect(timer.deleteLater)
        timer.start(400)

    def _tab_for_path(self, path: str) -> DocumentTab | None:
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if isinstance(tab, DocumentTab) and str(tab.state.path) == path:
                return tab
        return None

    def _maybe_prompt_reload(self, path: str) -> None:
        self._reload_pending.discard(path)
        tab = self._tab_for_path(path)
        if tab is None:
            self._fs_watcher.removePath(path)
            return
        st = tab.state
        if not Path(path).exists():
            self.status.showMessage(
                f"“{st.display_name}” was deleted or moved on disk", 6000)
            return
        if not st.is_externally_modified():
            self._rewatch_file(path)     # our own save, or a metadata touch
            return
        warn = ("\n\nYou have unsaved changes in BMO that reloading will "
                "discard." if st.is_modified else "")
        res = QMessageBox.question(
            self, "File changed on disk",
            f"“{st.display_name}” was modified by another program.\n"
            f"Reload it to pick up those changes?{warn}",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if res == QMessageBox.StandardButton.Yes:
            page = st.current_page
            try:
                st.open_path(path, st.password)
            except PasswordRequired:
                password = PasswordDialog.get_password(Path(path).name, False, self)
                if password is None:
                    return
                try:
                    st.open_path(path, password)
                except Exception as exc:
                    messages.report(self, "Reload", "Couldn't reload the document.", exc, "critical")
                    return
            except Exception as exc:
                messages.report(self, "Reload", "Couldn't reload the document.", exc, "critical")
                return
            tab.canvas.go_to_page(min(page, st.page_count - 1))
            self._refresh_tab_title(tab)
            self.status.showMessage("Reloaded from disk", 2500)
        self._rewatch_file(path)

    # ===================================================================
    #  Export to Word
    # ===================================================================
    def export_word(self) -> None:
        st = self.current_state()
        if not self._require(st) or not self._permitted(st, permissions.COPY):
            return
        if not convert_tool.docx_available():
            QMessageBox.information(
                self, "BMO", "Word export needs the 'pdf2docx' package "
                "(pip install pdf2docx).")
            return
        suggested = (st.path.stem if st.path else "document") + ".docx"
        target, _ = QFileDialog.getSaveFileName(self, "Export to Word", suggested,
                                                "Word document (*.docx)")
        if not target:
            return
        def work(doc, report, cancelled):
            report(0, 0, "Converting to Word…")
            convert_tool.export_docx_bytes(doc.tobytes(), target)
            return JobResult(ok=True, payload=target)

        def done(_rev, result: JobResult) -> None:
            if result.cancelled:
                self.status.showMessage("Word export cancelled", 3000)
                return
            if not result.ok:
                messages.report(self, "Export to Word", "The PDF couldn't be turned into a Word document.", result.message, "critical")
                return
            self._audit(st).log("export_docx", path=target)
            self.status.showMessage("Word document exported", 2500)

        self._run_job("Exporting to Word", work, state=st,
                      label="Converting to Word…", on_done=done)

    # ===================================================================
    #  Annotation interchange (XFDF) + comment summary
    # ===================================================================
    def export_xfdf_file(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        count = len(annot.list_annotations(st.doc))
        if not count:
            QMessageBox.information(self, "Export comments", "This document has no comments to export.")
            return
        suggested = (st.path.stem if st.path else "document") + ".xfdf"
        target, _ = QFileDialog.getSaveFileName(self, "Export annotations",
                                                suggested, "XFDF (*.xfdf)")
        if not target:
            return
        xfdf_tool.save_xfdf(st.doc, target, st.display_name)
        self.status.showMessage(f"Exported {count} annotation(s)", 2500)

    def import_xfdf_file(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import annotations", "",
                                              "XFDF (*.xfdf);;All files (*.*)")
        if not path:
            return
        try:
            count = xfdf_tool.import_xfdf(st, path)
        except Exception as exc:
            messages.report(self, "Import comments", "Couldn't read the comments file.", exc, "critical")
            return
        self._audit(st).log("import_xfdf", count=count)
        self.status.showMessage(f"Imported {count} annotation(s)", 2500)

    def export_comment_summary(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        report = annot.summary_markdown(st.doc, st.display_name)
        suggested = (st.path.stem if st.path else "document") + "-comments.md"
        target, _ = QFileDialog.getSaveFileName(
            self, "Save comment summary", suggested,
            "Markdown (*.md);;Text (*.txt)")
        if not target:
            return
        Path(target).write_text(report, encoding="utf-8")
        self.status.showMessage("Comment summary saved", 2500)

    # ===================================================================
    #  Local Review List metadata + exports
    # ===================================================================
    def show_review_list(self) -> None:
        state = self.current_state()
        if not self._require(state):
            return
        self._refresh_review_panel(state)
        self.sidebar.show()
        get_settings().set("sidebar_visible", True)
        self.sidebar.tabs.setCurrentWidget(self.sidebar.annotations)
        self._resize_sidebar_for_active_panel()

    def _resize_sidebar_for_active_panel(self, _index: int | None = None) -> None:
        """Give the structured review table enough space without penalizing thumbnails."""
        reviewing = self.sidebar.tabs.currentWidget() is self.sidebar.annotations
        self.sidebar.setMinimumWidth(350 if reviewing else 150)
        if reviewing and self.sidebar.isVisible():
            sizes = self.splitter.sizes()
            if sizes and sizes[0] < 350:
                sizes[0] = 350
                self.splitter.setSizes(sizes)

    def _review_metadata_for_state(self, state: DocumentState | None) -> dict[str, dict]:
        if not state:
            return {}
        key = id(state)
        if not state.path:
            return self._unsaved_review_metadata.setdefault(key, {})
        metadata = sidecar.get_review_metadata(state.path)
        pending = self._unsaved_review_metadata.pop(key, None)
        if pending:
            metadata.update(pending)
            sidecar.set_review_metadata(state.path, metadata)
        return metadata

    def _refresh_review_panel(self, state: DocumentState | None = None) -> None:
        state = state or self.current_state()
        if not state or not state.is_open:
            self.sidebar.annotations.set_annotations([], {})
            return
        self.sidebar.annotations.set_annotations(
            annot.list_annotations(state.doc), self._review_metadata_for_state(state))

    def _save_review_status(self, annotation_id: str, status: str) -> None:
        state = self.current_state()
        if not state:
            return
        metadata = self._review_metadata_for_state(state)
        record = dict(metadata.get(str(annotation_id), {}))
        record["status"] = status
        metadata[str(annotation_id)] = record
        if state.path:
            sidecar.set_review_metadata(state.path, metadata)
        self.status.showMessage(f"Review status set to {status}", 1800)

    def export_review_records(self, export_format: str, records) -> None:
        state = self.current_state()
        if not self._require(state):
            return
        stem = state.path.stem if state.path else "document"
        choices = {
            "csv": (f"{stem}-review.csv", "CSV (*.csv)"),
            "markdown": (f"{stem}-review.md", "Markdown (*.md);;Text (*.txt)"),
            "pdf": (f"{stem}-review.pdf", "PDF (*.pdf)"),
        }
        suggested, file_filter = choices.get(export_format, choices["csv"])
        target, _ = QFileDialog.getSaveFileName(self, "Export review list", suggested, file_filter)
        if not target:
            return
        try:
            if export_format == "markdown":
                review_export.export_review_markdown(records, target, state.display_name)
            elif export_format == "pdf":
                review_export.export_review_pdf(records, target, state.display_name)
            else:
                review_export.export_review_csv(records, target)
        except Exception as exc:
            messages.report(self, "Comment list", "Couldn't save the comment list.", exc, "critical")
            return
        self._audit(state).log("export_review_list", format=export_format,
                               count=len(records), path=target)
        self.status.showMessage("Comment list exported", 2500)

    # ===================================================================
    #  Digital (PKI) signatures
    # ===================================================================
    def sign_with_certificate(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        if not digsig.is_available():
            QMessageBox.information(self, "Sign with certificate", digsig.unavailable_message())
            return
        if st.is_encrypted:
            QMessageBox.information(
                self, "BMO",
                "Digital signing of encrypted documents isn't supported yet. "
                "Remove the encryption (or save an unencrypted copy) first.")
            return
        if st.path is None or st.is_modified:
            if QMessageBox.question(
                    self, "Sign with Digital ID",
                    "The document must be saved before signing. Save now?"
            ) != QMessageBox.StandardButton.Yes or not self._do_save(st):
                return
        dlg = CertSignDialog(self)
        if not dlg.exec():
            return
        v = dlg.values()
        src = st.path
        tmp = src.with_suffix(src.suffix + ".bmo-signing")
        page = st.current_page
        try:
            with self._busy("Signing…"):
                field = digsig.sign_pdf(src, tmp, v["pfx"], v["password"],
                                        reason=v["reason"], location=v["location"])
                st.close()
                os.replace(tmp, src)
        except Exception as exc:
            tmp.unlink(missing_ok=True)
            if not st.is_open:
                st.open_path(src)
            messages.report(self, "Sign with certificate", "The document couldn't be signed.", exc, "critical")
            return
        st.open_path(src)
        tab = self.current_tab()
        if tab is not None:
            tab.canvas.go_to_page(min(page, st.page_count - 1))
            self._refresh_tab_title(tab)
        self._rewatch_file(src)
        self._audit(st).log("sign_certificate", field=field)
        self.status.showMessage(f"Digitally signed ({field})", 4000)

    def validate_signatures(self) -> None:
        self.health.validate()

    # ===================================================================
    #  Form field designer
    # ===================================================================
    def show_forms_workspace(self) -> None:
        """Open a focused local field navigator and inspector for this PDF."""
        st = self.current_state()
        if not self._require(st):
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Form fields")
        dlg.resize(980, 620)
        lay = QVBoxLayout(dlg)
        workspace = FormsWorkspace(st, dlg)
        workspace.navigate_requested.connect(self._on_annot_activated)
        workspace.alignment_requested.connect(self._align_form_fields)
        workspace.duplicate_requested.connect(self._duplicate_form_fields)
        workspace.template_requested.connect(
            lambda records: self._form_template_action(records, workspace))
        lay.addWidget(workspace, 1)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dlg.reject)
        buttons.accepted.connect(dlg.accept)
        lay.addWidget(buttons)
        dlg.exec()

    @staticmethod
    def _widget_for_form_record(state: DocumentState, record):
        """Resolve a detached FormsWorkspace record back to a live widget."""
        if not state.is_open or not 0 <= record.page < state.page_count:
            return None
        for widget in state.doc[record.page].widgets() or []:
            try:
                if record.widget_xref and int(widget.xref) == int(record.widget_xref):
                    return widget
                if not record.widget_xref and widget.field_name == record.name:
                    return widget
            except Exception:
                continue
        return None

    def _align_form_fields(self, operation: str, records) -> None:
        st = self.current_state()
        if not self._require(st) or len(records) < 2:
            return
        resolved = [(record, self._widget_for_form_record(st, record)) for record in records]
        resolved = [(record, widget) for record, widget in resolved if widget is not None]
        if len(resolved) < 2:
            self.status.showMessage("Some selected fields could not be found", 2500)
            return
        rects = [fitz.Rect(widget.rect) for _record, widget in resolved]
        left, right = min(r.x0 for r in rects), max(r.x1 for r in rects)
        top, bottom = min(r.y0 for r in rects), max(r.y1 for r in rects)
        target_x, target_y = (left + right) / 2, (top + bottom) / 2
        st.begin_edit()
        changed = 0
        try:
            for _record, widget in resolved:
                rect = fitz.Rect(widget.rect)
                if operation == "left":
                    rect.x1 += left - rect.x0
                    rect.x0 = left
                elif operation == "center":
                    delta = target_x - (rect.x0 + rect.x1) / 2
                    rect.x0 += delta; rect.x1 += delta
                elif operation == "right":
                    rect.x0 += right - rect.x1
                    rect.x1 = right
                elif operation == "top":
                    rect.y1 += top - rect.y0
                    rect.y0 = top
                elif operation == "middle":
                    delta = target_y - (rect.y0 + rect.y1) / 2
                    rect.y0 += delta; rect.y1 += delta
                elif operation == "bottom":
                    rect.y0 += bottom - rect.y1
                    rect.y1 = bottom
                widget.rect = rect
                widget.update()
                changed += 1
        except Exception as exc:
            messages.report(self, "Align fields", "Couldn't align fields.", exc)
            return
        if changed:
            st.mark_modified()
            self.status.showMessage(f"Aligned {changed} field(s)", 2500)

    def _duplicate_form_fields(self, records) -> None:
        st = self.current_state()
        if not self._require(st) or not records:
            return
        st.begin_edit()
        copied = 0
        try:
            for record in records:
                source = self._widget_for_form_record(st, record)
                if source is None:
                    continue
                page = st.doc[record.page]
                rect = fitz.Rect(source.rect)
                rect = fitz.Rect(rect.x0 + 14, rect.y0 + 14, rect.x1 + 14, rect.y1 + 14)
                if rect.x1 > page.rect.x1 or rect.y1 > page.rect.y1:
                    rect = fitz.Rect(rect.x0 - 28, rect.y0 - 28, rect.x1 - 28, rect.y1 - 28)
                clone = fitz.Widget()
                clone.field_name = form_designer.unique_name(
                    st.doc, f"{source.field_name or 'Field'}_copy")
                clone.field_type = source.field_type
                clone.field_value = source.field_value
                clone.rect = rect
                for attr in ("field_flags", "field_label", "choice_values", "border_color",
                             "fill_color", "text_color", "text_fontsize"):
                    try:
                        setattr(clone, attr, getattr(source, attr))
                    except Exception:
                        pass
                page.add_widget(clone)
                copied += 1
        except Exception as exc:
            messages.report(self, "Duplicate fields", "Couldn't duplicate fields.", exc)
            return
        if copied:
            st.mark_modified()
            self.status.showMessage(f"Duplicated {copied} field(s)", 2500)

    def _form_template_action(self, records, workspace: FormsWorkspace) -> None:
        """Save or apply small local templates for common BMO form fields."""
        st = self.current_state()
        if not self._require(st):
            return
        raw = get_settings().get("form_templates", [])
        templates = [item for item in raw if isinstance(item, dict) and item.get("name")]
        options = (["Save selected fields as template"] if records else [])
        options += [f"Add \u201c{item['name']}\u201d to this page" for item in templates]
        if not options:
            QMessageBox.information(self, "Form templates", "Select fields to save a template first.")
            return
        choice, ok = QInputDialog.getItem(
            self, "Form templates",
            "Save the selected fields for reuse, or add a saved set of fields to this page:",
            options, 0, False)
        if not ok:
            return
        kind_map = {"Text": "text", "Checkbox": "checkbox", "Dropdown": "dropdown",
                    "Signature": "signature"}
        if choice == "Save selected fields as template":
            specs = []
            supported = [record for record in records if record.field_type in kind_map]
            if not supported:
                QMessageBox.information(
                    self, "Form templates", "Only text, checkbox, dropdown, and signature fields can be templated.")
                return
            base_x = min(record.rect.x0 for record in supported)
            base_y = min(record.rect.y0 for record in supported)
            for record in supported:
                specs.append({
                    "kind": kind_map[record.field_type], "name": record.name or record.field_type,
                    "x": round(record.rect.x0 - base_x, 2), "y": round(record.rect.y0 - base_y, 2),
                    "width": round(record.rect.width, 2), "height": round(record.rect.height, 2),
                    "options": list(record.options),
                })
            name, ok = QInputDialog.getText(self, "Save form template",
                                            "Name this set of fields so you can find it later:")
            if not ok or not name.strip():
                return
            templates = [item for item in templates
                         if str(item.get("name", "")).casefold() != name.strip().casefold()]
            templates.append({"name": name.strip(), "fields": specs})
            get_settings().set("form_templates", templates[-20:])
            self.status.showMessage(f"Saved template “{name.strip()}”", 2500)
            return

        selected = next((item for item in templates if choice == f"Apply: {item['name']}"), None)
        if not selected:
            return
        created = 0
        page = st.current_page
        for spec in selected.get("fields", []):
            if not isinstance(spec, dict) or spec.get("kind") not in form_designer.FIELD_KINDS:
                continue
            try:
                rect = fitz.Rect(72 + float(spec.get("x", 0)), 72 + float(spec.get("y", 0)),
                                 72 + float(spec.get("x", 0)) + float(spec.get("width", 120)),
                                 72 + float(spec.get("y", 0)) + float(spec.get("height", 24)))
                form_designer.add_field(
                    st, page, rect, spec["kind"], str(spec.get("name", "Field")),
                    list(spec.get("options", [])))
                created += 1
            except Exception:
                continue
        workspace.refresh()
        self.status.showMessage(
            f"Applied {created} field(s) from “{selected['name']}”" if created
            else "The template could not be applied to this page", 3000)

    def start_add_field(self, kind: str) -> None:
        c = self.current_canvas()
        if not c:
            return
        c.form_field_kind = kind
        self.set_tool(Tool.FORMFIELD)
        self.status.showMessage(
            f"Drag a box where the {form_designer.KIND_LABELS.get(kind, kind)} "
            "should go", 6000)

    def on_formfield_requested(self, page: int, rect) -> None:
        st = self.current_state()
        c = self.current_canvas()
        if not st or not c:
            return
        kind = c.form_field_kind
        default = form_designer.unique_name(
            st.doc, form_designer.KIND_LABELS.get(kind, "Field").replace(" ", ""))
        name, ok = QInputDialog.getText(
            self, "New form field",
            "Field name (used when form data is exported; people filling the form don't see it):",
            text=default)
        if not ok or not name.strip():
            return
        options = None
        if kind in ("dropdown", "radio"):
            text, ok = QInputDialog.getText(
                self, "Field options",
                "Choices people can pick from, separated by commas (for example: Yes, No, Maybe):")
            if not ok:
                return
            options = [o.strip() for o in text.split(",") if o.strip()]
        try:
            if kind == "radio":
                from app.editor.form_automation import add_radio_group
                data = add_radio_group(st.snapshot(), page, name.strip(), options, rect)
                st.begin_edit()
                st.swap_doc_bytes(data)
                st.mark_modified()
                final = name.strip()
            else:
                final = form_designer.add_field(st, page, rect, kind, name.strip(), options)
        except ValueError as exc:
            messages.report(self, "Add field", "", exc)
            return
        self._audit(st).log("form_field_added", kind=kind, name=final, page=page)
        self.status.showMessage(f"Added {kind} field “{final}”", 3000)

    # ===================================================================
    #  Read aloud / command palette / presentation
    # ===================================================================
    def toggle_read_aloud(self) -> None:
        if not read_aloud_mod.is_available():
            QMessageBox.information(
                self, "BMO", "Text-to-speech is not available in this build.")
            return
        if not self.current_state():
            self.status.showMessage("Open a document first", 1500)
            return
        self.read_aloud.toggle()
        self.status.showMessage(
            "Reading aloud — press the button again to stop"
            if self.read_aloud.speaking else "Stopped reading", 3000)

    def show_command_palette(self) -> None:
        CommandPalette.popup(self)

    def toggle_presentation(self) -> None:
        if self._presenting:
            self._exit_presentation()
            return
        if self._focus_reading:
            self._exit_focus_reading()
        c = self.current_canvas()
        if not c:
            self.status.showMessage("Open a document first", 1500)
            return
        self._presenting = True
        self._pre_present = {
            "fullscreen": self.isFullScreen(),
            "maximized": self.isMaximized(),
            "sidebar": self.sidebar.isVisible(),
            "view_mode": c.view_mode,
            "zoom_mode": c.zoom_mode,
            "zoom": c.zoom,
        }
        for w in (self.title_bar, self.ribbon, self.status, self.navigation_rail,
                  self.sidebar, self.right_panel, self.search_panel):
            w.hide()
        self.tabs.tabBar().hide()
        self.showFullScreen()
        c.set_view_mode("single")
        c.set_zoom_mode("fit_page")

    def _exit_presentation(self) -> None:
        self._presenting = False
        prev = self._pre_present
        for w in (self.title_bar, self.ribbon, self.status, self.navigation_rail):
            w.show()
        self.tabs.tabBar().hide()
        self.sidebar.setVisible(bool(prev.get("sidebar", True)))
        if not prev.get("fullscreen"):
            self.showNormal()
            if prev.get("maximized"):
                self.showMaximized()
        c = self.current_canvas()
        if c:
            c.set_view_mode(prev.get("view_mode", "continuous"))
            if prev.get("zoom_mode") == "custom":
                c.set_zoom(prev.get("zoom", 1.0))
            else:
                c.set_zoom_mode(prev.get("zoom_mode", "fit_width"))

    def toggle_focus_reading(self) -> None:
        """Hide chrome without going full-screen, keeping a calm reading surface."""
        if self._focus_reading:
            self._exit_focus_reading()
            return
        if not self.current_canvas():
            self.status.showMessage("Open a document first", 1500)
            return
        self._focus_reading = True
        self._pre_focus = {
            "sidebar": self.sidebar.isVisible(),
            "right_panel": self.right_panel.isVisible(),
            "search": self.search_panel.isVisible(),
            "tabs": self.tabs.tabBar().isVisible(),
        }
        for widget in (self.title_bar, self.ribbon, self.status, self.navigation_rail,
                       self.sidebar, self.right_panel, self.search_panel):
            widget.hide()
        self.tabs.tabBar().hide()
        self.status.showMessage("Focus reading — press Esc to restore controls", 3000)

    def _exit_focus_reading(self) -> None:
        if not self._focus_reading:
            return
        self._focus_reading = False
        prev = self._pre_focus
        for widget in (self.title_bar, self.ribbon, self.status, self.navigation_rail):
            widget.show()
        self.tabs.tabBar().hide()
        if prev.get("sidebar", True):
            self.sidebar.show()
        if prev.get("right_panel", False):
            self.right_panel.show()
        if prev.get("search", False):
            self.search_panel.show()
        self.status.showMessage("Focus reading off", 1500)

    def _on_escape(self) -> None:
        canvas = self.current_canvas()
        if canvas and canvas.inline_editor:
            canvas.inline_editor.cancel()
        elif self._presenting:
            self._exit_presentation()
        elif self._focus_reading:
            self._exit_focus_reading()
        else:
            self.set_tool(Tool.SELECT)

    # ===================================================================
    #  Signal handlers from canvas
    # ===================================================================
    def _on_page_changed(self, index: int) -> None:
        source = self.sender()
        if isinstance(source, PdfCanvas) and source is not self.current_canvas():
            if source.state:
                source.state.current_page = index
            return
        st = self.current_state()
        if not st:
            return
        st.current_page = index
        if hasattr(self, "page_input"):
            self.page_input.blockSignals(True)
            self.page_input.setRange(1, max(1, st.page_count))
            self.page_input.setSuffix(f" / {st.page_count}")
            self.page_input.setValue(index + 1)
            self.page_input.blockSignals(False)
        self.status.update_page(index, st.page_count)
        self.sidebar.thumbnails.highlight_page(index)
        self.ocr.check_page()

    def _on_zoom_changed(self, zoom: float) -> None:
        source = self.sender()
        if isinstance(source, PdfCanvas) and source is not self.current_canvas():
            return
        if hasattr(self, "zoom_input"):
            label = f"{int(zoom * 100)}%"
            self.zoom_input.blockSignals(True)
            self.zoom_input.setCurrentText(label)
            if self.zoom_input.lineEdit() is not None:
                self.zoom_input.lineEdit().setText(label)
            self.zoom_input.blockSignals(False)
        self.status.update_zoom(zoom)
        canvas = self.current_canvas()
        if canvas is not None:
            self.status.update_fit(canvas.zoom_mode)

    # ===================================================================
    #  File menu
    # ===================================================================
    def open_file_dialog(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Open PDF", "", _PDF_FILTER)
        for p in paths:
            self.open_path(p)

    def open_url(self) -> None:
        if get_settings().get("block_open_url", False):
            QMessageBox.information(self, "Open URL", "Opening URLs is disabled by your organization.")
            return
        allowed_hosts = get_settings().get("allowed_url_hosts", [])
        url, ok = QInputDialog.getText(
            self, "Open from URL",
            "Web address of the PDF (it starts with https://). BMO downloads it and opens a copy:")
        if not ok or not url:
            return
        url = url.strip()
        # requests happily serves file:// and other schemes off the local disk;
        # "Open URL" means the network, so allow only http(s).
        from urllib.parse import urlparse
        if urlparse(url).scheme.lower() not in ("http", "https"):
            QMessageBox.warning(self, "Open URL",
                                "Only http:// and https:// addresses can be opened.")
            return

        def work(doc, report, cancelled):
            import requests
            report(0, 0, "Downloading…")
            from app.utils.network_policy import fetch
            with fetch(url, allowed_hosts=allowed_hosts) as resp:
                resp.raise_for_status()
                declared = int(resp.headers.get("Content-Length") or 0)
                if declared > _MAX_DOWNLOAD_BYTES:
                    raise ValueError("That file is larger than the 200 MB limit.")
                chunks, total = [], 0
                for chunk in resp.iter_content(1 << 18):
                    if cancelled():
                        return JobResult(ok=False, cancelled=True)
                    chunks.append(chunk)
                    total += len(chunk)
                    # Enforce the cap on the stream too — Content-Length is a
                    # hint from the server, not a promise.
                    if total > _MAX_DOWNLOAD_BYTES:
                        raise ValueError("That file is larger than the 200 MB limit.")
                    report(total, declared, "Downloading…")
            return JobResult(ok=True, payload=b"".join(chunks))

        def done(_rev, result: JobResult) -> None:
            if result.cancelled:
                self.status.showMessage("Download cancelled", 3000)
                return
            if not result.ok:
                messages.report(self, "Open from URL", "Couldn't download the PDF.", result.message, "critical")
                return
            try:
                state = DocumentState()
                state.load_bytes(result.payload)
                self._add_tab(state)
                self._audit(state).log("open_url", url=url)
            except Exception as exc:
                messages.report(self, "Open from URL", "The downloaded file didn't open as a PDF.", exc, "critical")

        self._run_job("Opening URL", work, source=None, state=None,
                      label="Downloading…", on_done=done)

    def save(self) -> bool:
        st = self.current_state()
        if not st:
            return False
        return self._do_save(st)

    def _do_save(self, st: DocumentState) -> bool:
        if not self.editing.finish(st):
            return False
        if self._is_secondary_view(st):
            return False
        if st.path is None:
            return self._do_save_as(st)
        try:
            with self._busy("Saving…"):
                st.save()
            self._review_metadata_for_state(st)
            self._rewatch_file(st.path)
            self._audit(st).log("save", path=str(st.path))
            self._refresh_tab_title(self.current_tab())
            self._discard_recovery_for(st)
            return True
        except SignedDocumentError:
            return self._do_save_as(st)
        except Exception as exc:
            messages.report(self, "Save", "Couldn't save the document.", exc, "critical")
            return False

    def save_as(self) -> bool:
        st = self.current_state()
        return self._do_save_as(st) if st else False

    def _do_save_as(self, st: DocumentState) -> bool:
        if not self.editing.finish(st):
            return False
        signature_copy = st.has_signatures and st.is_modified and not st.signatures_invalidated
        suggested = str(st.path.with_name(st.path.stem + "-edited.pdf")) if signature_copy and st.path else (str(st.path) if st.path else "Untitled.pdf")
        if signature_copy and QMessageBox.warning(
                self, "Signed document",
                "These edits invalidate the existing signatures. Save an edited copy and keep the signed original?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No) != QMessageBox.StandardButton.Yes:
            return False
        target, _ = QFileDialog.getSaveFileName(self, "Save As", suggested, _PDF_FILTER)
        if not target:
            return False
        # Forking a second view to a *new* file is fine; writing it back over
        # the original would discard whatever the first tab has been editing.
        tab = self._tab_for_state(st)
        if (tab is not None and getattr(tab, "secondary_view", False)
                and st.path and Path(target).resolve() == st.path.resolve()):
            QMessageBox.information(
                self, "Read-only view",
                "This is a second view of the document, so it can't be saved "
                "back over the original — that would discard the edits in the "
                "first tab.\n\nChoose a different filename, or save from the "
                "original tab.")
            return False
        try:
            with self._busy("Saving…"):
                st.save(target, allow_signature_invalidation=signature_copy)
            if tab is not None:
                tab.secondary_view = False
            self._review_metadata_for_state(st)
            get_recent_files().add(target, encrypted=st.is_encrypted)
            self.rebuild_recent_menu()
            self._watch_file(target)
            self._rewatch_file(target)
            self._audit(st).log("save_as", path=target)
            self._refresh_tab_title(self.current_tab())
            self._discard_recovery_for(st)
            return True
        except Exception as exc:
            messages.report(self, "Save as", "Couldn't save the document.", exc, "critical")
            return False

    def print_document(self) -> None:
        st = self.current_state()
        if not self.editing.finish(st):
            return
        if self._require(st) and self._permitted(st, permissions.PRINT):
            self._audit(st).log("print")
            do_print(self, st, self.sidebar.thumbnails.selected_pages())

    def show_settings(self) -> None:
        dlg = SettingsDialog(self)
        if dlg.exec():
            dlg.apply()
            self.apply_theme()
            self._apply_ribbon_density()
            ribbon.apply_tool_keys(self, bool(get_settings().get("single_key_tools", True)))
            self._setup_timers()
            self.rebuild_recent_menu()

    # ===================================================================
    #  Edit / view
    # ===================================================================
    def undo(self) -> None:
        st = self.current_state()
        c = self.current_canvas()
        if c and c.inline_editor:
            c.inline_editor.undo()
            return
        if st and st.can_undo:
            st.undo()
        elif st:
            self.status.showMessage("Nothing to undo", 1500)

    def redo(self) -> None:
        st = self.current_state()
        c = self.current_canvas()
        if c and c.inline_editor and c.inline_editor.editor.document().isRedoAvailable():
            c.inline_editor.redo()
            return
        if not self.editing.finish(st):
            return
        if st and st.can_redo:
            st.redo()

    def copy_page_text(self) -> None:
        """Ctrl+C: copy the text selection if there is one, else the whole page."""
        st = self.current_state()
        if not self._require(st) or not self._permitted(st, permissions.COPY):
            return
        c = self.current_canvas()
        try:
            selected = c.selected_text() if c is not None and c.has_selection() else ""
            # Copy is a reading action. Do not leave Edit Text / Redact active
            # when the user clicks the page to make their next selection.
            if c is not None and c.tool != Tool.SELECT:
                self.set_tool(Tool.SELECT)
            if not selected and c is not None:
                c.select_all_page()
                selected = c.selected_text()
            text = selected or st.doc[st.current_page].get_text("text", sort=True)
            if not text.strip():
                self.status.showMessage("This page has no text to copy yet.", 5000)
                if getattr(self, "ocr", None) and st.doc[st.current_page].get_image_info():
                    self.ocr.suggest()
                return
            clipboard.copy_text(text)
            self.status.showMessage("Text copied — drag to select a smaller passage, then press Ctrl+C", 5000)
        except Exception as exc:
            messages.report(self, "Copy text", "Couldn't copy the text.", exc)

    def show_search(self) -> None:
        if not self.current_state():
            return
        self.search_panel.attach(self.current_canvas(), self.current_state())
        self.search_panel.show()
        self.search_panel.focus_input()

    def _search_from_titlebar(self, text: str) -> None:
        if not self.current_state():
            return
        self.show_search()
        self.search_panel.input.setText(text)
        self.search_panel.run_search()

    def goto_page(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        page = GoToDialog.get_page(st.page_count, st.current_page, self)
        if page is not None:
            self.go_to_page(page)

    def insert_image(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        path, _ = QFileDialog.getOpenFileName(self, "Insert image", "",
                                              "Images (*.png *.jpg *.jpeg *.bmp *.gif)")
        if not path:
            return
        page = st.doc[st.current_page]
        rect = fitz.Rect(72, 72, 300, 250) & (page.rect * page.derotation_matrix)
        text_editor.insert_image(st, st.current_page, rect, path)
        self.set_tool(Tool.SELECT)
        self.status.showMessage("Image added — drag it with Select to move it. Edit image adjusts its size.", 7000)

    # ===================================================================
    #  Navigation / zoom / view
    # ===================================================================
    def go_to_page(self, index: int) -> None:
        c = self.current_canvas()
        if c:
            c.go_to_page(index)

    def go_to_page_from_input(self) -> None:
        st = self.current_state()
        if st and hasattr(self, "page_input"):
            self.go_to_page(self.page_input.value() - 1)

    def go_first(self) -> None:
        self.go_to_page(0)

    def go_last(self) -> None:
        st = self.current_state()
        if st:
            self.go_to_page(st.page_count - 1)

    def go_prev(self) -> None:
        c = self.current_canvas()
        if c:
            c.go_to_page(max(0, c.current_page - 1))

    def go_next(self) -> None:
        c = self.current_canvas()
        if c:
            c.go_to_page(c.current_page + 1)

    def zoom_in(self) -> None:
        c = self.current_canvas()
        if c:
            c.zoom_in()

    def zoom_out(self) -> None:
        c = self.current_canvas()
        if c:
            c.zoom_out()

    def set_zoom_from_input(self) -> None:
        """Apply the ribbon's typed zoom value without opening a dialog."""
        c = self.current_canvas()
        if not c or not hasattr(self, "zoom_input"):
            return
        text = self.zoom_input.currentText().strip().casefold()
        if text in ("fit width", "fit-width", "width"):
            c.set_zoom_mode("fit_width")
            return
        if text in ("fit page", "fit-page", "page"):
            c.set_zoom_mode("fit_page")
            return
        try:
            raw = text.rstrip("%").strip()
            value = float(raw) / 100.0
            if not 0.1 <= value <= 8.0:
                raise ValueError
        except ValueError:
            self.status.showMessage("Enter a zoom between 10% and 800%", 2500)
            self._on_zoom_changed(c.zoom)
            return
        c.set_zoom(value)

    def rotate_view_cw(self) -> None:
        c = self.current_canvas()
        if c:
            c.rotate_view(90)
            self.status.showMessage(f"View rotated to {c.view_rotation}°. The document is unchanged.", 2500)

    def rotate_view_ccw(self) -> None:
        c = self.current_canvas()
        if c:
            c.rotate_view(-90)
            self.status.showMessage(f"View rotated to {c.view_rotation}°. The document is unchanged.", 2500)

    def actual_size(self) -> None:
        """Ctrl+1: show the page at 100%, as Acrobat's Actual Size does."""
        c = self.current_canvas()
        if c:
            c.set_zoom(1.0)

    def fit_page(self) -> None:
        c = self.current_canvas()
        if c:
            c.set_zoom_mode("fit_page")

    def fit_width(self) -> None:
        c = self.current_canvas()
        if c:
            c.set_zoom_mode("fit_width")

    def toggle_fit(self) -> None:
        """The status bar's fit button: Fit page, or Fit width when already fitted."""
        c = self.current_canvas()
        if c:
            c.set_zoom_mode("fit_width" if c.zoom_mode == "fit_page" else "fit_page")

    def set_view_mode(self, mode: str) -> None:
        c = self.current_canvas()
        if c:
            c.set_view_mode(mode)
        if mode in self._view_actions:
            self._view_actions[mode].setChecked(True)

    def _sync_view_actions(self, canvas: PdfCanvas) -> None:
        if canvas.view_mode in self._view_actions:
            self._view_actions[canvas.view_mode].setChecked(True)
        self._reading_actions[canvas.reading_mode].setChecked(True)

    def set_reading_mode(self, mode: str) -> None:
        c = self.current_canvas()
        if c:
            c.set_reading_mode(mode)
            self._reading_actions[mode].setChecked(True)

    # ===================================================================
    #  Tool selection + canvas request handlers
    # ===================================================================
    def set_tool(self, tool: str) -> None:
        c = self.current_canvas()
        if not c:
            return
        needed = permissions.TOOL_PERMISSIONS.get(tool)
        if needed and c.state is not None and not self._permitted(c.state, needed):
            if c.tool in self._tool_actions:
                self._tool_actions[c.tool].setChecked(True)
            return
        # Picking a markup tool while text is selected applies it to the
        # selection directly (Adobe-style) and stays on the Select tool.
        if (tool in (Tool.HIGHLIGHT, Tool.UNDERLINE, Tool.STRIKE, Tool.SQUIGGLY,
                     Tool.REPLACE_TEXT)
                and c.has_selection()):
            if c.annotate_selection(tool):
                self._tool_actions[Tool.SELECT].setChecked(True)
                self.status.showMessage("Applied to selection", 1500)
                return
        c.set_tool(tool)
        if c.tool != tool:
            if c.tool in self._tool_actions:
                self._tool_actions[c.tool].setChecked(True)
            return
        from app.ui.tool_help import TOOLS
        title, hint = TOOLS.get(tool, (tool, ""))
        self.active_tool_label.setText("Active: " + title)
        self.active_tool_label.setToolTip(hint + " Press Esc to return to Select.")
        self.status.showMessage(hint, 7000)
        if tool in self._tool_actions:
            self._tool_actions[tool].setChecked(True)
        self.right_panel.set_canvas(c)
        self.right_panel.show_for_tool(tool)

    def on_snapshot_requested(self, page: int, rect) -> None:
        st = self.current_state()
        if not self._require(st) or not self._permitted(st, permissions.COPY):
            return
        dpi = int(get_settings().get("snapshot_dpi", 300))
        try:
            png, w, h = snapshot_tool.capture_png(st, page, rect, dpi=dpi)
        except Exception as exc:
            self.status.showMessage(f"The snapshot didn't work. {plain(exc, 'Snapshot')}", 5000)
            return
        clipboard.copy_image(QImage.fromData(png, "PNG"))
        self._last_snapshot_png = png
        self.status.showMessage(
            f"Snapshot copied to clipboard — {w}×{h} px  ·  "
            "use the panel to save it as a file", 4000)

    def save_last_snapshot(self) -> None:
        png = getattr(self, "_last_snapshot_png", None)
        if not png:
            self.status.showMessage("Drag a region on the page first", 2000)
            return
        target, _ = QFileDialog.getSaveFileName(self, "Save snapshot",
                                                "snapshot.png", "PNG image (*.png)")
        if target:
            Path(target).write_bytes(png)
            self.status.showMessage("Snapshot saved", 1500)

    def _on_text_selection_changed(self, has: bool) -> None:
        if has and self.sender() is self.current_canvas():
            self.status.showMessage(
                "Text selected — Ctrl+C to copy, or pick a markup tool", 3000)

    def on_note_requested(self, page: int, point) -> None:
        st = self.current_state()
        text, ok = QInputDialog.getMultiLineText(self, "Sticky note",
                                                  "Type your note. It shows when someone opens the note icon:")
        if ok:
            st.begin_edit()
            canvas = self.current_canvas()
            annot.add_note(st.doc[page], point, text, canvas.annot_color, canvas.annot_opacity)
            st.mark_modified()
            self._audit(st).log("annotate", type="note", page=page)

    def on_note_edit_requested(self, page_index: int, xref: int) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        page = st.doc[page_index]
        target = next((a for a in page.annots(types=(fitz.PDF_ANNOT_TEXT,))
                       if a.xref == xref), None)
        if target is None:
            return
        current = target.info.get("content", "")
        text, ok = QInputDialog.getMultiLineText(
            self, "Edit sticky note", "Change the text of this note:", current)
        if not ok:
            return
        st.begin_edit()
        annot.set_note_text(target, text)
        st.mark_modified()

    def on_stamp_requested(self, page: int, point) -> None:
        """Place the stamp picked in the Stamp panel, with no prompt (as Acrobat)."""
        from app.editor import stamps
        st = self.current_state()
        canvas = self.current_canvas()
        if not self._require(st) or canvas is None:
            return
        choice = stamps.current_choice()
        color = None if get_settings().get("stamp_own_color", True) else canvas.annot_color
        st.begin_edit()
        try:
            stamps.place(st.doc[page], point, choice, color=color, opacity=canvas.annot_opacity)
        except (OSError, ValueError, RuntimeError) as exc:
            messages.report(self, "Stamp", "Couldn't place this stamp.", exc)
            return
        st.mark_modified()
        self._audit(st).log("annotate", type="stamp", page=page)
        self.status.showMessage(f"{stamps.title(choice)} stamp placed. Pick another in the Stamp panel.", 4000)

    def on_insert_text_requested(self, page: int, point) -> None:
        """Comment ▸ Insert text: a caret holding the text to add."""
        st = self.current_state()
        canvas = self.current_canvas()
        if not self._require(st) or canvas is None:
            return
        text, ok = QInputDialog.getMultiLineText(
            self, "Insert text", "Text that should be added at this spot (shown as a correction mark):")
        if not ok or not text.strip():
            return
        st.begin_edit()
        annot.add_insert_text(st.doc[page], point, text, canvas.annot_color, canvas.annot_opacity)
        st.mark_modified()
        self._audit(st).log("annotate", type="insert_text", page=page)

    def on_replace_text_requested(self, page: int, rects, old_text: str) -> None:
        """Comment ▸ Replace text: strike the words and note what replaces them."""
        st = self.current_state()
        canvas = self.current_canvas()
        if not self._require(st) or canvas is None:
            return
        shown = " ".join(old_text.split())
        if len(shown) > 60:
            shown = shown[:57] + "…"
        text, ok = QInputDialog.getMultiLineText(
            self, "Replace text", f"Replace “{shown}” with:", old_text.strip())
        if not ok:
            return
        st.begin_edit()
        annot.add_replace_text(st.doc[page], list(rects), text, canvas.annot_color,
                               canvas.annot_opacity)
        st.mark_modified()
        self._audit(st).log("annotate", type="replace_text", page=page)

    def on_callout_requested(self, page: int, tip, anchor) -> None:
        """Comment ▸ Callout: type the text in place; an arrow points at *tip*."""
        st = self.current_state()
        canvas = self.current_canvas()
        if not self._require(st) or canvas is None:
            return
        pdf_page = st.doc[page]
        tip_shown = tip * pdf_page.rotation_matrix
        box_shown = anchor * pdf_page.rotation_matrix
        if abs(box_shown.x - tip_shown.x) + abs(box_shown.y - tip_shown.y) < 12:
            box_shown = tip_shown + (40, -70)   # a click: the box goes up and to the right
        height = canvas.text_size * 1.4 + 6
        rect = annot.visual_box(pdf_page, box_shown - (0, height / 2), 180, height)
        self._type_text_box(page, rect, "comment", callout=tip)

    def on_attach_file_requested(self, page: int, point) -> None:
        """Comment ▸ Attach file: embed a file in a paperclip comment."""
        st = self.current_state()
        canvas = self.current_canvas()
        if not self._require(st) or canvas is None:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Attach file", "", "All files (*)")
        if not path:
            return
        try:
            size = Path(path).stat().st_size
            if size > _MAX_DOWNLOAD_BYTES:
                raise ValueError("Files larger than 200 MB can't be attached.")
            data = Path(path).read_bytes()
        except (OSError, ValueError) as exc:
            messages.report(self, "Attach file", "", exc)
            return
        st.begin_edit()
        annot.add_attachment(st.doc[page], point, data, path, canvas.annot_color)
        st.mark_modified()
        self._audit(st).log("annotate", type="attach_file", page=page)
        self.status.showMessage(f"Attached {Path(path).name}. Right-click the paperclip to save it.", 5000)

    def on_textbox_requested(self, page: int, rect) -> None:
        """Comment ▸ Add text box: type the comment in place."""
        self._type_text_box(page, rect, "comment")

    def on_add_text_requested(self, page: int, rect) -> None:
        """Edit PDF ▸ Add text: type real page text in place."""
        st = self.current_state()
        if st and self._permitted(st, permissions.MODIFY):
            self._type_text_box(page, rect, "page")

    def _type_text_box(self, page: int, rect, kind: str, **existing) -> None:
        c = self.current_canvas()
        if not c or not self._require(c.state):
            return
        session = c.begin_text_box(page, rect, kind, **existing)
        if session is not None:
            self.right_panel.show_text_style(session)
            self.status.showMessage(
                "Type your text. Click elsewhere or press Esc to finish.", 4000)

    def on_textbox_edit_requested(self, page_index: int, xref: int) -> None:
        """Double-click a text box: retype it in place with its own style."""
        st = self.current_state()
        if not self._require(st):
            return
        page = st.doc[page_index]
        target = next((a for a in page.annots(types=(fitz.PDF_ANNOT_FREE_TEXT,))
                       if a.xref == xref), None)
        if target is None:
            return
        props = annot.read_freetext_props(page, target)
        style = {"fontname": props["fontname"], "fontsize": props["fontsize"],
                 "align": props["align"], "color": props["color"],
                 "opacity": target.opacity if target.opacity >= 0 else 1.0}
        rect = fitz.Rect(target.rect)
        if props.get("callout") is not None:
            # A callout's /Rect spans its arrow too; retype just the text box.
            rect = self._callout_text_rect(st.doc, target) or rect
        self._type_text_box(page_index, rect, "comment", text=props["text"], xref=xref,
                            style=style, callout=props.get("callout"))

    @staticmethod
    def _callout_text_rect(doc, target):
        """The text box of a callout (its /Rect less the /RD margins)."""
        try:
            kind, raw = doc.xref_get_key(target.xref, "RD")
            if kind == "null":
                return None
            left, low, right, high = (float(v) for v in raw.strip("[] ").split())
        except (ValueError, RuntimeError):
            return None
        rect = fitz.Rect(target.rect)
        # /RD is in PDF space, which counts up from the page bottom: its
        # second value is the margin at the bottom, its fourth at the top.
        return fitz.Rect(rect.x0 + left, rect.y0 + high, rect.x1 - right, rect.y1 - low)

    def on_link_requested(self, page: int, rect) -> None:
        st = self.current_state()
        target, ok = QInputDialog.getText(
            self, "Add link",
            "Where should this link go?\nType a web address (https://\u2026), an email address, "
            "or # and a page number, such as #5 for page 5.")
        if not ok or not target:
            return
        target = target.strip()
        try:
            if target.startswith("#"):
                destination = int(target[1:]) - 1
                if not 0 <= destination < st.page_count:
                    raise ValueError("The destination page is outside this document.")
                st.begin_edit()
                annot.add_link(st.doc[page], rect, target_page=int(target[1:]) - 1)
            else:
                from app.security.links import normalize_uri
                target = normalize_uri(target)
                st.begin_edit()
                annot.add_link(st.doc[page], rect, uri=target)
        except ValueError as exc:
            messages.report(self, "Link", "", exc)
            return
        st.mark_modified()
        self.set_tool(Tool.SELECT)
        self.status.showMessage("Link added — click it with Select, Hand or Link to open it.", 5000)

    def open_document_link(self, link) -> None:
        from app.security.links import normalize_uri
        try:
            if link.get("kind") == fitz.LINK_GOTO:
                page = link.get("page", -1)
                if 0 <= page < self.current_state().page_count:
                    self.go_to_page(page)
                else:
                    raise ValueError("This link's destination page is unavailable.")
            elif link.get("kind") == fitz.LINK_URI:
                uri = normalize_uri(link.get("uri", ""))
                settings = get_settings()
                if settings.get("block_open_url", False):
                    raise ValueError("Opening links is disabled by your organization's policy.")
                hosts = settings.get("allowed_url_hosts", []) or []
                if hosts and (QUrl(uri).scheme() != "https" or QUrl(uri).host().lower() not in {str(h).lower() for h in hosts}):
                    raise ValueError("This link is outside the allowed website list.")
                if not QDesktopServices.openUrl(QUrl(uri)):
                    raise ValueError("Windows couldn't open this link in its associated application.")
            else:
                raise ValueError("Only web/email links and destinations in this PDF can be opened.")
        except ValueError as exc:
            messages.report(self, "Open link", "", exc)

    def on_crop_requested(self, page: int, rect) -> None:
        st = self.current_state()
        crop_tool.set_crop(st, rect, all_pages=self.crop_all_pages(), page_index=page)
        self.status.showMessage("Crop applied", 1500)

    # ===================================================================
    #  Tools menu — page operations
    # ===================================================================
    def merge_pdf(self, page: int | None = None) -> None:
        """Insert pages from PDF… (Acrobat's Insert ▸ From File), placed
        after *page* (default: the page you are on) unless you choose otherwise."""
        st = self.current_state()
        if not self._require(st):
            return
        path, _ = QFileDialog.getOpenFileName(self, "Insert pages from PDF", "", _PDF_FILTER)
        if not path:
            return
        page = st.current_page if page is None else max(0, min(page, st.page_count - 1))
        choices = [f"After page {page + 1}", f"Before page {page + 1}",
                   "At the beginning", "At the end"]
        choice, ok = QInputDialog.getItem(
            self, "Insert pages from PDF", f"Where should the pages of {Path(path).name} go?",
            choices, 0, False)
        if not ok:
            return
        insert = {choices[0]: page + 1, choices[1]: page, choices[2]: 0}.get(choice, -1)
        self.insert_pdf_files([path], insert)

    def insert_pdf_files(self, paths: list, insert: int = -1) -> None:
        """Insert whole PDFs before page index *insert* (-1: at the end), one Undo step each."""
        st = self.current_state()
        if not self._require(st) or not paths:
            return
        added = 0
        try:
            with self._busy("Inserting pages…"):
                for path in paths:
                    at = -1 if insert < 0 else insert + added
                    added += pm.merge(st, path, at)
        except Exception as exc:
            messages.report(self, "Insert pages from PDF", "", exc)
        if added:
            self.status.showMessage(f"Inserted {added} page{'s' if added != 1 else ''}. "
                                    "Undo (Ctrl+Z) removes them.", 3000)

    def split_document(self, before: int | None = None) -> None:
        """Split into separate files: before a page, or one file per page."""
        st = self.current_state()
        if not self._require(st):
            return
        before = st.current_page if before is None else before
        modes = ["One file for every page"]
        if 0 < before < st.page_count:
            modes.insert(0, f"Two files: pages 1–{before} and pages {before + 1}–{st.page_count}")
        mode, ok = QInputDialog.getItem(self, "Split PDF", f"How should {st.display_name} be split?\n"
                                        "The open document is not changed.", modes, 0, False)
        if not ok:
            return
        directory = QFileDialog.getExistingDirectory(self, "Choose a folder for the split files")
        if not directory:
            return
        try:
            docs = (pm.split_at(st, before) if mode != modes[-1] else pm.split_every(st))
            base = st.path.stem if st.path else "document"
            written = pm.save_split_documents(docs, directory, base)
        except Exception as exc:
            messages.report(self, "Split PDF", "", exc)
            return
        QMessageBox.information(self, "Split PDF",
                                f"Saved {len(written)} files to:\n{directory}")

    def extract_pages(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        pages = self.sidebar.thumbnails.selected_pages() or [st.current_page]
        spec = self._ask_page_range("Extract pages", pages, st.page_count)
        if spec is None:
            return
        name = (st.path.stem if st.path else "document") + f" (pages {pm.format_page_range(spec)}).pdf"
        target, _ = QFileDialog.getSaveFileName(self, "Save extracted pages", name, _PDF_FILTER)
        if not target:
            return
        try:
            with pm.extract(st, spec) as out:
                out.save(target, garbage=3, deflate=True)
        except Exception as exc:
            messages.report(self, "Extract pages", "", exc)
            return
        QMessageBox.information(self, "Extract pages",
                                f"Saved {len(spec)} page{'s' if len(spec) != 1 else ''} to "
                                f"{Path(target).name}. This document was not changed.")

    def insert_blank_page(self) -> None:
        """Ribbon door to the thumbnail menu's "Insert blank page after"."""
        st = self.current_state()
        if not self._require(st):
            return
        page = st.current_page
        count = st.page_count
        self.on_thumb_context("insert_blank", [page])
        if st.page_count > count:
            self.status.showMessage(f"Inserted a blank page after page {page + 1}", 2500)

    def delete_pages(self) -> None:
        """Delete pages… asks which pages, like Acrobat's Delete Pages.

        The selected thumbnails, or the current page, are filled in, so a
        selection made earlier is never deleted without being shown."""
        st = self.current_state()
        if not self._require(st):
            return
        pages = self.sidebar.thumbnails.selected_pages() or [st.current_page]
        spec = self._ask_page_range("Delete pages", pages, st.page_count)
        if spec is None:
            return
        try:
            pm.delete_pages(st, spec)
        except ValueError as exc:
            messages.report(self, "Delete pages", "", exc)
            return
        count = len(set(spec))
        self.status.showMessage(
            f"Deleted {count} page{'s' if count != 1 else ''}. Undo (Ctrl+Z) restores them.", 3000)

    delete_current_page = delete_pages   # earlier name

    def organize_pages(self) -> None:
        """Every page as a large thumbnail (Acrobat's Organize Pages)."""
        st = self.current_state()
        if not self._require(st) or not self.editing.finish(st):
            return
        from app.ui.dialogs.organize_pages_dialog import OrganizePagesDialog
        OrganizePagesDialog(self, st).exec()

    def replace_pages(self, pages: list | None = None) -> None:
        """Replace pages of this PDF with pages from another PDF (Acrobat's Replace Pages)."""
        st = self.current_state()
        if not self._require(st):
            return
        path, _ = QFileDialog.getOpenFileName(self, "Replace pages with pages from", "", _PDF_FILTER)
        if not path:
            return
        from app.ui.dialogs.replace_pages_dialog import ReplacePagesDialog
        try:
            with fitz.open(path) as source:
                if source.needs_pass:
                    raise ValueError("The selected PDF is password protected.")
                pages = pages or self.sidebar.thumbnails.selected_pages() or [st.current_page]
                dialog = ReplacePagesDialog(st.page_count, source.page_count, pages, Path(path).name, self)
                if not dialog.exec():
                    return
                targets, source_start = dialog.values()
                replaced = pm.replace_pages(st, targets, source, source_start)
        except ValueError as exc:
            messages.report(self, "Replace pages", "", exc)
            return
        self.status.showMessage(f"Replaced {replaced} page{'s' if replaced != 1 else ''}. "
                                "Undo (Ctrl+Z) restores them.", 3000)

    def rotate_cw(self) -> None:
        self._rotate(90)

    def rotate_ccw(self) -> None:
        self._rotate(-90)

    def rotate_180(self) -> None:
        self._rotate(180)

    def _rotate(self, degrees: int) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        pages = self.sidebar.thumbnails.selected_pages() or [st.current_page]
        pm.rotate(st, pages, degrees)

    def reverse_pages(self) -> None:
        st = self.current_state()
        if self._require(st):
            pm.reverse(st)

    def _on_pages_reordered(self, order: list) -> None:
        st = self.current_state()
        if st:
            try:
                pm.reorder(st, order)
            except ValueError:
                self.sidebar.thumbnails.rebuild()

    def on_thumb_context(self, action: str, pages: list) -> list | None:
        """Run a thumbnail-menu action. Returns the pages to keep selected
        afterwards (the moved pages at their new numbers), if any."""
        st = self.current_state()
        if not st or not pages:
            return None
        pages = sorted(pages)
        placed = None
        try:
            if action == "delete":
                pm.delete_pages(st, pages)
            elif action == "extract":
                name = (st.path.stem if st.path else "document") + \
                    f" (pages {pm.format_page_range(pages)}).pdf"
                target, _ = QFileDialog.getSaveFileName(self, "Save extracted pages",
                                                        name, _PDF_FILTER)
                if target:
                    out = pm.extract(st, pages)
                    out.save(target, garbage=3, deflate=True)
                    out.close()
                    self.status.showMessage(f"Saved {len(pages)} page{'s' if len(pages) != 1 else ''}"
                                            f" to {Path(target).name}", 3000)
            elif action == "rotate_cw":
                pm.rotate(st, pages, 90)
            elif action == "rotate_ccw":
                pm.rotate(st, pages, -90)
            elif action == "rotate_180":
                pm.rotate(st, pages, 180)
            elif action == "move_up":
                placed = pm.move_pages(st, pages, max(0, pages[0] - 1))
            elif action == "move_down":
                placed = pm.move_pages(st, pages, min(st.page_count, pages[-1] + 2))
            elif action == "move_to":
                what = f"page {pages[0] + 1}" if len(pages) == 1 else f"these {len(pages)} pages"
                last = st.page_count - len(pages) + 1
                pos, ok = QInputDialog.getInt(
                    self, "Move pages", f"Move {what} so {'it becomes' if len(pages) == 1 else 'they start at'}"
                    f" page number (1–{last}):", min(pages[0] + 1, last), 1, last)
                if ok:
                    placed = pm.move_pages_to(st, pages, pos - 1)
            elif action == "insert_blank":
                pm.insert_blank(st, pages[-1])
            elif action == "duplicate":
                pm.duplicate(st, pages)
            elif action == "split_here":
                self.split_document(before=pages[0])
        except ValueError as exc:
            messages.report(self, "Pages", "", exc)
            return None
        if placed:
            self.sidebar.thumbnails.select_pages(placed)
        return placed

    # ===================================================================
    #  Tools menu — content
    # ===================================================================
    def compress(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        # Plain choices for the presets. Balanced is roughly what Acrobat's
        # Reduce File Size does, so it comes first.
        choices = {"Balanced: good on screen, much smaller (recommended)": "Balanced — 150 DPI",
                   "Smallest file: for email; pictures look softer": "Small file — 96 DPI",
                   "Print quality: sharp pictures, smaller saving": "Print — 300 DPI",
                   "Keep every picture exactly as it is": "Lossless"}
        label, ok = QInputDialog.getItem(
            self, "Reduce file size",
            "How much should pictures be reduced?\n"
            "You will see the new size and a preview before anything changes.",
            list(choices), 0, False)
        if not ok:
            return
        preset = choices[label]
        on_disk = (st.path.stat().st_size
                   if st.path and st.path.exists() and not st.is_modified else None)

        def work(doc, report, cancelled):
            report(0, 0, "Recompressing streams, fonts and images…")
            return JobResult(ok=True, payload=compress_tool.optimize_doc(doc, on_disk, preset=preset, progress=report))

        self._run_job("Reducing file size", work, state=st, label="Reducing file size…",
                      on_done=lambda rev, res: self._on_compress_done(st, rev, res))

    def _on_compress_done(self, st: DocumentState, revision: int,
                          result: JobResult) -> None:
        if result.cancelled:
            self.status.showMessage("Reduce file size was cancelled", 3000)
            return
        if not result.ok:
            messages.report(self, "Reduce file size", "The file size could not be reduced.", result.message, "critical")
            return
        from app.utils.file_utils import human_size
        before, after, data = result.payload
        saved = before - after
        pct = (saved / before * 100) if before else 0
        msg = (f"Before: {human_size(before)}\nAfter: {human_size(after)}\n"
               f"Saved: {human_size(max(0, saved))} ({pct:.1f}%)\n\n"
               "Use the smaller version? Save afterwards to keep it.")
        from app.ui.dialogs.pdf_preview_dialog import PdfPreviewDialog
        if PdfPreviewDialog(st.snapshot(), data, "Reduce file size", msg, self).exec() != QDialog.DialogCode.Accepted:
            return
        if not apply_document_bytes(st, revision, data):
            QMessageBox.warning(
                self, "Reduce file size",
                "The document changed while its size was being reduced, so the "
                "result wasn't applied.\n\nRun Reduce file size again.")

    def add_watermark(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        dlg = WatermarkDialog(self)
        if not dlg.exec():
            return
        v = dlg.values()
        revision, original = st.revision, st.snapshot()
        working = DocumentState()
        working.load_bytes(original)
        try:
            with self._busy("Applying watermark…"):
                if v["is_text"]:
                    wm_tool.add_text_watermark(
                        working, v["text"], fontsize=v["fontsize"], color=v["color"],
                        opacity=v["opacity"], rotation=v["rotation"],
                        position=v["position"], font=v["font"], invisible=v["invisible"])
                elif v["image_path"]:
                    wm_tool.add_image_watermark(
                        working, v["image_path"], opacity=v["opacity"],
                        scale=v["scale"], position=v["position"])
                else:
                    raise ValueError("Choose an image for the watermark.")
                output = working.snapshot()
            from app.ui.dialogs.pdf_preview_dialog import PdfPreviewDialog
            description = ("Metadata-only watermark: the page appearance stays unchanged." if v["is_text"] and v["invisible"]
                           else "Review the watermark on the result pages before applying it.")
            if PdfPreviewDialog(original, output, "Preview watermark", description, self).exec() == QDialog.DialogCode.Accepted:
                if not apply_document_bytes(st, revision, output):
                    raise ValueError("The document changed. Open Watermark again to include your latest edits.")
                self.status.showMessage("Watermark applied. Save to keep the change.", 5000)
        except Exception as exc:
            messages.report(self, "Add watermark", "", exc, "critical")
        finally:
            working.close()

    def add_header_footer(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        dlg = HeaderFooterDialog(self)
        if not dlg.exec():
            return
        v = dlg.values()
        hf_tool.add_header_footer(st, v["segments"], fontsize=v["fontsize"],
                                  color=v["color"], font=v["font"], margin=v["margin"])

    def add_bates(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        dlg = BatesDialog(self)
        if not dlg.exec():
            return
        v = dlg.values()
        with self._busy("Numbering pages…"):
            rng = bates_tool.add_bates(
                st, prefix=v["prefix"], suffix=v["suffix"], start=v["start"],
                digits=v["digits"], position=v["position"], fontsize=v["fontsize"],
                color=v["color"], font=v["font"])
        self.status.showMessage(f"Bates: {rng}", 3000)

    def impose_document(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        dlg = ImpositionDialog(self, st.page_count, st.is_encrypted)
        if not dlg.exec():
            return
        v = dlg.values()
        try:
            with self._busy("Imposing pages…"):
                if v["mode"] == "booklet":
                    data = imposition_tool.booklet(st, sheet=v["sheet"],
                                                   margin=v["margin"])
                else:
                    data = imposition_tool.nup(st, 2 if v["mode"] == "2up" else 4,
                                               sheet=v["sheet"], margin=v["margin"])
        except Exception as exc:
            messages.report(self, "Booklet", "The booklet couldn't be made.", exc, "critical")
            return
        new_state = DocumentState()
        new_state.load_bytes(data)
        self._add_tab(new_state)
        self._audit(st).log("impose", mode=v["mode"], sheet=v["sheet"])
        self.status.showMessage(
            "Imposed copy opened in a new tab — print it with Ctrl+P", 5000)

    def export_images(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        from app.ui.dialogs.export_images_dialog import ExportImagesDialog
        # The current page is always "selected" in the sidebar, so only a
        # real multi-page selection is offered as a choice.
        dialog = ExportImagesDialog(st.page_count, st.current_page,
                                    self.sidebar.thumbnails.selected_pages(), self)
        if not dialog.exec():
            return
        fmt, dpi, pages = dialog.values()
        directory = QFileDialog.getExistingDirectory(self, "Choose a folder for the images")
        if not directory:
            return
        base = st.path.stem if st.path else "document"

        def work(doc, report, cancelled):
            written = convert_tool.export_images_doc(
                doc, base, pages, directory, fmt, dpi,
                progress=lambda done_n, total: report(
                    done_n, total, f"Exporting page {done_n} of {total}…"))
            return JobResult(ok=True, payload=written)

        def done(_rev, result: JobResult) -> None:
            written = result.payload or []
            if not result.ok and not result.cancelled:
                messages.report(self, "Export pages as images", "The images could not be saved.", result.message, "critical")
                return
            suffix = " Export was cancelled before the end." if result.cancelled else ""
            QMessageBox.information(self, "Export pages as images",
                                    f"Saved {len(written)} image file{'s' if len(written) != 1 else ''}"
                                    f" to:\n{directory}{suffix}")

        self._run_job("Exporting images", work, state=st,
                      label="Exporting images…", on_done=done)

    def extract_tables(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        dlg = TableExportDialog(st, self)
        if not dlg.exec():
            return
        v = dlg.values()
        base = st.path.stem if st.path else "document"
        try:
            if v["format"] == "xlsx":
                target, _ = QFileDialog.getSaveFileName(
                    self, "Export tables", base + "_tables.xlsx",
                    "Excel workbook (*.xlsx)")
                if not target:
                    return
                with self._busy("Exporting tables…"):
                    tables_tool.export_xlsx(v["tables"], target)
                written = 1
            else:
                directory = QFileDialog.getExistingDirectory(self, "Save CSV files to")
                if not directory:
                    return
                with self._busy("Exporting tables…"):
                    files = tables_tool.export_csv(v["tables"], directory, base)
                written = len(files)
        except Exception as exc:
            messages.report(self, "Export tables", "The tables couldn't be saved.", exc, "critical")
            return
        self._audit(st).log("export_tables", count=len(v["tables"]), format=v["format"])
        self.status.showMessage(
            f"Exported {len(v['tables'])} table(s) to {written} file(s)", 3000)

    def export_text(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        target, _ = QFileDialog.getSaveFileName(self, "Export text", "document.txt",
                                                "Text (*.txt)")
        if target:
            convert_tool.export_text(st, target)
            self.status.showMessage("Text exported", 1500)

    def export_markdown(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        target, _ = QFileDialog.getSaveFileName(self, "Export Markdown", "document.md",
                                                "Markdown (*.md)")
        if target:
            convert_tool.export_markdown(st, target)
            self.status.showMessage("Markdown exported", 1500)

    def flatten_annotations(self) -> None:
        st = self.current_state()
        if self._require(st):
            with self._busy("Flattening…"):
                flatten_tool.flatten_annotations(st)

    def flatten_forms(self) -> None:
        st = self.current_state()
        if self._require(st):
            with self._busy("Flattening…"):
                flatten_tool.flatten_forms(st)

    def show_audit_log(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        entries = self._audit(st).entries()
        if not entries:
            QMessageBox.information(self, "Audit Log", "No audit entries for this document yet.")
            return
        lines = [f"{e.get('ts','')}  {e.get('event','')}  "
                 f"({e.get('user','')}@{e.get('host','')})" for e in entries[-200:]]
        from PyQt6.QtWidgets import QDialog, QPlainTextEdit, QVBoxLayout as VB
        dlg = QDialog(self)
        dlg.setWindowTitle("Document Audit Log")
        dlg.resize(620, 460)
        v = VB(dlg)
        view = QPlainTextEdit("\n".join(lines))
        view.setReadOnly(True)
        v.addWidget(view)
        dlg.exec()

    def show_support_diagnostics(self):
        from app.utils.diagnostics import export
        path, _ = QFileDialog.getSaveFileName(self, "Save support diagnostics", "bmo-diagnostics.json", "JSON (*.json)")
        if path:
            try:
                export(path, get_settings())
                self.status.showMessage("Support diagnostics saved locally", 4000)
            except OSError as exc:
                messages.report(self, "Support diagnostics", "", exc)

    def show_properties(self) -> None:
        """View document facts and edit standard metadata fields."""
        st = self.current_state()
        if not st or not st.is_open:
            QMessageBox.information(
                self, "Document Properties",
                "Open a PDF first to view or edit its properties.")
            return
        dlg = PropertiesDialog(st, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            if metadata_tool.set_metadata(st, dlg.values()):
                self.status.showMessage("Document properties updated", 2000)

    def manage_attachments(self) -> None:
        st = self.current_state()
        if self._require(st):
            AttachmentsDialog(st, self).exec()

    def extract_embedded_images(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        directory = QFileDialog.getExistingDirectory(self, "Save images to")
        if not directory:
            return
        with self._busy("Extracting images…"):
            written = att_tool.extract_images(st, directory)
        if written:
            QMessageBox.information(self, "Export images", f"Extracted {len(written)} image(s).")
        else:
            QMessageBox.information(self, "Export images", "No embedded images were found.")

    def compare_documents(self) -> None:
        st = self.current_state()
        initial = str(st.path) if st and st.path else None
        CompareDialog(self, initial_a=initial).exec()

    def run_preflight(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        try:
            with self._busy("Inspecting document…"):
                report = preflight.run_preflight(st)
        except Exception as exc:
            messages.report(self, "Preflight", "Couldn't check the document.", exc, "critical")
            return
        dlg = PreflightDialog(report, self)
        dlg.ocr_requested.connect(self.ocr_document)
        dlg.exec()
        self._audit(st).log("preflight", warnings=report.warning_count)

    def ocr_document(self) -> None:
        self.ocr.open_dialog()

    def batch_process(self) -> None:
        dlg = BatchDialog(self)
        if not dlg.exec():
            return
        cfg = dlg.values()

        def work(doc, report, cancelled):
            # Batch opens each file itself, so the job needs no source document.
            from app.tools.recipes import run_recipe
            results = run_recipe(
                cfg["files"], cfg["steps"], cfg["output_dir"], resume=cfg["resume"], cancelled=cancelled,
                progress=lambda done, total, name: report(
                    done, total, f"Processing {name}…"))
            return JobResult(ok=True, payload=results)

        def done(_rev, result: JobResult) -> None:
            if not result.ok and not result.cancelled:
                messages.report(self, "Batch processing", "The batch didn't finish.", result.message, "critical")
                return
            results = result.payload or []
            ok = sum(1 for r in results if r.ok)
            failed = [r for r in results if not r.ok]
            msg = f"Processed {ok} of {len(results)} file(s)."
            if result.cancelled:
                msg += " (cancelled)"
            if failed:
                msg += "\n\nSkipped / failed:\n" + "\n".join(
                    f"• {r.source.name}: {r.message}" for r in failed[:15])
            QMessageBox.information(self, "Batch Processing", msg)

        self._run_job("Batch processing", work, source=None, state=None,
                      label="Starting batch…", on_done=done)

    def _tick(self, progress: QProgressDialog, done: int) -> bool:
        """Advance a progress dialog and report whether the user cancelled."""
        progress.setValue(done)
        QApplication.processEvents()
        return progress.wasCanceled()

    # ===================================================================
    #  Security
    # ===================================================================
    def encrypt_document(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        if not self._ensure_owner(st):
            return
        dlg = EncryptDialog(self)
        if not dlg.exec():
            return
        v = dlg.values()
        try:
            encryption.encrypt(st, user_pw=v["user_pw"], owner_pw=v["owner_pw"],
                               permissions=v["permissions"])
        except (ValueError, PermissionError) as exc:
            messages.report(self, "Add password", "", exc)
            return
        self._refresh_tab_title(self.current_tab())
        if QMessageBox.question(
                self, "BMO",
                "Encryption will be applied when you save. Save now?"
        ) == QMessageBox.StandardButton.Yes:
            self.save_as()

    def remove_encryption(self) -> None:
        st = self.current_state()
        if not self._require(st) or not self._ensure_owner(st):
            return
        encryption.remove_encryption(st)
        self._refresh_tab_title(self.current_tab())
        self._update_document_command_state()
        self.status.showMessage("Encryption will be removed on save", 2500)

    def unlock_restrictions(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        if st.owner_access:
            self.status.showMessage("This document has no printing, copying or editing restrictions.", 4000)
            return
        if self._ensure_owner(st):
            self.status.showMessage("Restrictions unlocked for this session. The file's security is unchanged.", 5000)

    def sanitize_document(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        from app.security import sanitize as sanitize_tool
        findings = sanitize_tool.analyze(st.doc)
        dlg = SanitizeDialog(findings, self)
        if not dlg.exec():
            return
        v = dlg.values()
        if not (v["scripts"] or v["attachments"] or v["metadata"]):
            return
        try:
            with self._busy("Sanitizing…"):
                removed = sanitize_tool.sanitize(
                    st, scripts=v["scripts"], attachments=v["attachments"],
                    metadata=v["metadata"])
        except Exception as exc:
            messages.report(self, "Sanitize document", "", exc)
            return
        self._audit(st).log("sanitize", **removed)
        bits = []
        if v["scripts"]:
            bits.append(f"{removed.get('javascript', 0) + removed.get('actions', 0)} "
                        "script/action item(s)")
        if v["attachments"]:
            bits.append(f"{removed.get('embedded_files', 0)} embedded file(s)")
        if v["metadata"]:
            bits.append("metadata")
        self.status.showMessage(
            "Sanitized — removed " + ", ".join(bits) + ". Save to keep changes.", 6000)

    def scan_for_sensitive_data(self) -> None:
        """Find sensitive data by pattern, review it, then mark it."""
        st = self.current_state()
        if not self._require(st):
            return
        chooser = RedactPatternDialog(self)
        if not chooser.exec():
            return
        options = chooser.values()
        if not options["keys"] and not options["custom"]:
            QMessageBox.information(self, "Find sensitive data",
                                    "Select at least one pattern to scan for.")
            return

        def work(doc, report, cancelled):
            return JobResult(ok=True, payload=redaction_patterns.scan(
                doc, options["keys"], options["custom"],
                interrupted=cancelled,
                progress=lambda done, total: report(
                    done, total, f"Scanning page {done} of {total}…")))

        self._run_job("Finding sensitive data", work, state=st,
                      label="Scanning…",
                      on_done=lambda rev, res: self._on_scan_done(st, rev, res))

    def _on_scan_done(self, st: DocumentState, revision: int, result: JobResult) -> None:
        if not st.is_open:
            return
        if result.cancelled:
            self.status.showMessage("Scan cancelled", 3000)
            return
        if not result.ok:
            messages.report(self, "Find sensitive data", "The document couldn't be checked.", result.message, "critical")
            return
        scan_result = result.payload
        if st.revision != revision:
            QMessageBox.warning(self, "Find sensitive data", "The PDF changed during the scan. Run Find sensitive again.")
            return
        if not scan_result.findings:
            message = "No matches were found in searchable text."
            if scan_result.pages_without_text:
                message += "\n\n" + coverage_note(scan_result)
            QMessageBox.information(self, "Find sensitive data", message)
            return
        dlg = RedactFindingsDialog(scan_result, self)
        if not dlg.exec():
            return
        approved = dlg.approved()
        if not approved:
            return
        if not st.is_open or st.revision != revision:
            QMessageBox.warning(self, "Find sensitive data", "The PDF changed during review. Run Find sensitive again.")
            return
        # Marks are undoable; applying them is the irreversible step and stays
        # behind the existing separate "Apply redactions" command.
        marked = redaction.mark_matches(st, [f.match for f in approved])
        if dlg.sanitize_too():
            st._sanitize_after_redactions = True
        self._audit(st).log("redact_scan", marked=marked)
        self.status.showMessage(
            f"Marked {marked} item(s) — use Apply redactions to remove them "
            "permanently", 8000)

    def apply_redactions(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        pending = redaction.count_pending(st)
        if not pending:
            QMessageBox.information(self, "Apply redactions",
                                    "There is nothing to redact yet. Mark areas with Mark redactions, "
                                    "or find words with Search & redact, then apply.")
            return
        if QMessageBox.warning(
                self, "Apply redactions",
                f"This will permanently remove {pending} marked area(s). "
                "This cannot be undone after saving. Continue?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        ) != QMessageBox.StandardButton.Yes:
            return
        revision, original = st.revision, st.snapshot()
        working = DocumentState()
        working.load_bytes(original)
        scrubbed = None
        hidden: dict[str, int] = {}
        try:
            with self._busy("Preparing redaction preview…"):
                terms = redaction.redacted_terms(working.doc)
                redaction.apply_redactions(working, report=hidden)
                if getattr(st, "_sanitize_after_redactions", False):
                    from app.security import sanitize as sanitize_tool
                    scrubbed = sanitize_tool.sanitize(working, scripts=False, attachments=True, metadata=True)
                output = working.snapshot()
            from app.ui.dialogs.pdf_preview_dialog import PdfPreviewDialog
            if PdfPreviewDialog(original, output, "Preview redactions",
                                f"Review all {pending} marked areas. Intersecting vector artwork may be rendered at up to 300 DPI to preserve the surrounding appearance while removing its original geometry.", self).exec() != QDialog.DialogCode.Accepted:
                return
            if not apply_document_bytes(st, revision, output):
                raise ValueError("The document changed. Prepare the redactions again.")
            st._sanitize_after_redactions = False
            st.sharing_terms.update(terms)
        except Exception as exc:
            messages.report(self, "Apply redactions", "", exc)
            return
        finally:
            working.close()
        self._audit(st).log("redact", count=pending, hidden_copies=sum(hidden.values()))
        if scrubbed is not None:
            self.status.showMessage(
                f"Applied {pending} redaction(s) and scrubbed metadata "
                f"and {scrubbed.get('embedded_files', 0)} embedded file(s)", 6000)
        if any(hidden.values()):
            labels = {"metadata": "document properties", "bookmarks": "bookmarks",
                      "comments": "comments", "form_fields": "form fields",
                      "attachments": "attachments (removed)", "other": "other hidden text"}
            places = "\n".join(f"• {labels[key]}: {count}" for key, count in hidden.items() if count)
            QMessageBox.information(
                self, "Apply redactions",
                f"The redacted text also appeared outside the marked areas. "
                f"It was replaced with “{redaction.REPLACEMENT}” in:\n\n{places}\n\n"
                "Save to keep the changes.")

    def search_and_redact(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        # One question instead of a text box followed by "regular expression?".
        dialog = QDialog(self)
        dialog.setWindowTitle("Search & redact")
        lay = QVBoxLayout(dialog)
        lay.addWidget(QLabel("Words or phrase to find and mark for redaction on every page:"))
        field = QLineEdit()
        lay.addWidget(field)
        pattern = QCheckBox("Find a pattern instead (regular expression)")
        pattern.setToolTip(r"For example \d{3}-\d{2}-\d{4} finds every number written like 123-45-6789. "
                           "Protect ▸ Find sensitive has ready-made patterns.")
        lay.addWidget(pattern)
        note = QLabel("Nothing is removed yet: matches are marked so you can check them, "
                      "then Apply redactions removes them for good.")
        note.setObjectName("Muted")
        note.setWordWrap(True)
        lay.addWidget(note)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok
                                   | QDialogButtonBox.StandardButton.Cancel)
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText("Mark matches")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        lay.addWidget(buttons)
        dialog.setMinimumWidth(440)
        if not dialog.exec() or not field.text():
            return
        text, use_regex = field.text(), pattern.isChecked()
        try:
            count = redaction.mark_text(st, text, regex=use_regex)
        except Exception as exc:
            messages.report(self, "Search & redact", "That pattern isn't valid, so nothing was marked.", exc)
            return
        if count == 0:
            QMessageBox.information(self, "Search & redact", f"“{text}” wasn't found in this document.")
            return
        QMessageBox.information(self, "Search & redact",
                                f"Marked {count} match{'es' if count != 1 else ''}. Check them on the "
                                "page, then choose Apply redactions to remove them for good.")

    def sign_document(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        # Area-first: switch to the signature tool. The user drags a box to
        # choose the area, then on_signature_area_requested prompts and bakes.
        self._start_signing("signature")
        self.status.showMessage(
            "Click or draw a box where you want your signature to go.", 8000)

    def add_initials(self) -> None:
        """Forms & Sign ▸ Add initials: like Place signature, sized for initials."""
        st = self.current_state()
        if not self._require(st):
            return
        self._start_signing("initials")
        self.status.showMessage("Click or draw a box where your initials go.", 8000)

    def _start_signing(self, kind: str) -> None:
        canvas = self.current_canvas()
        if canvas is not None:
            canvas.sign_kind = kind   # read by the panel and the click size
        self.set_tool(Tool.SIGN)

    def on_signature_area_requested(self, page: int, rect) -> None:
        """The user has drawn the placement area; create the signature and bake
        it into that box."""
        st = self.current_state()
        if not self._require(st):
            return
        canvas = self.current_canvas()
        initials = canvas is not None and canvas.sign_kind == "initials"
        from app.editor import stamps
        dlg = SignatureDialog(self, default_name=stamps.initials_of(stamps.stamper_name())
                              if initials else "", initials=initials)
        if not dlg.exec():
            return
        image_path = dlg.signature_path()
        if not image_path:
            return
        st.begin_edit()
        try:
            # keep_proportion fits the signature inside the drawn box without
            # distortion.
            st.doc[page].insert_image(rect, filename=image_path,
                                      keep_proportion=True, overlay=True,
                                      rotate=st.doc[page].rotation)
        except Exception as exc:
            messages.report(self, "Place signature", "Couldn't place the signature.", exc, "critical")
            return
        finally:
            # A typed signature is rendered to a temp PNG we own; a loaded
            # image belongs to the user and must be left alone.
            if dlg.is_temporary():
                try:
                    Path(image_path).unlink(missing_ok=True)
                except OSError:
                    pass
        st.mark_modified()
        self._audit(st).log("sign", page=page, kind="initials" if initials else "signature")
        self.status.showMessage("Initials placed." if initials else "Signature placed.", 4000)

    def verify_integrity(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        if not st.path:
            QMessageBox.information(self, "Integrity", "Save the document first.")
            return
        ok, current, locked = integrity.verify(st.path)
        if locked is None:
            note = "No locked baseline set."
            if integrity.legacy_sidecar_hash(st.path):
                note += ("\n\nAn older baseline was found in the .bmo file next to this "
                         "PDF. BMO no longer uses it, because anyone who can edit the "
                         "PDF can edit that file too. Record the document hash again "
                         "to set a baseline stored in your own BMO profile.")
            QMessageBox.information(self, "Integrity", f"SHA-256:\n{current}\n\n{note}")
        elif ok:
            QMessageBox.information(self, "Integrity",
                                    f"✓ Matches locked baseline.\n\nSHA-256:\n{current}")
        else:
            QMessageBox.warning(self, "Integrity",
                                f"⚠ Document differs from locked baseline!\n\n"
                                f"Current:\n{current}\n\nLocked:\n{locked}")

    def lock_integrity(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        if not st.path:
            QMessageBox.information(self, "Integrity", "Save the document first.")
            return
        digest = integrity.lock_hash(st.path)
        if digest is None:
            QMessageBox.warning(self, "Integrity",
                                "The document hash couldn't be recorded. Check that the "
                                "file is readable and your BMO profile folder is writable.")
            return
        QMessageBox.information(
            self, "Integrity",
            f"Locked baseline hash:\n{digest}\n\nStored in your BMO profile for this "
            "file at this location, so it can't be changed from the document's folder.")

    # ===================================================================
    #  Forms
    # ===================================================================
    def reset_form(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        if not form_handler.has_forms(st.doc):
            QMessageBox.information(self, "Forms", "This document has no form fields.")
            return
        form_handler.reset_form(st)

    def export_form_data(self, kind: str) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        exts = {"json": "JSON (*.json)", "xml": "XML (*.xml)", "fdf": "FDF (*.fdf)"}
        target, _ = QFileDialog.getSaveFileName(self, "Export form data",
                                                f"form.{kind}", exts[kind])
        if not target:
            return
        try:
            if kind == "json":
                form_handler.export_json(st.doc, target)
            elif kind == "xml":
                form_handler.export_xml(st.doc, target)
            else:
                form_handler.export_fdf(st.doc, target)
            self.status.showMessage("Form data exported", 1500)
        except Exception as exc:
            messages.report(self, "Export data", "", exc, "critical")

    def import_form_data(self) -> None:
        st = self.current_state()
        if not self._require(st):
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import form data", "",
                                              "Form data (*.json *.xml *.fdf)")
        if not path:
            return
        try:
            applied = form_handler.import_file(st, path)
            self.status.showMessage(f"Applied {applied} field(s)", 2000)
        except Exception as exc:
            messages.report(self, "Import data", "", exc, "critical")

    # ===================================================================
    #  Annotations list navigation
    # ===================================================================
    def _on_annot_activated(self, page: int, rect) -> None:
        self.go_to_page(page)
        c = self.current_canvas()
        if c:
            c.center_on_hit(page, rect)

    # ===================================================================
    #  Crop helpers used by the right panel
    # ===================================================================
    def reset_crop(self) -> None:
        st = self.current_state()
        if self._require(st):
            crop_tool.reset_crop(st, all_pages=self.crop_all_pages(),
                                 page_index=st.current_page)

    # ===================================================================
    #  Help
    # ===================================================================
    def show_about(self) -> None:
        box = QMessageBox(self)
        box.setWindowTitle("About BMO")
        box.setIconPixmap(self.windowIcon().pixmap(64, 64))
        box.setTextFormat(Qt.TextFormat.RichText)
        box.setText(
            f"<h3>{__product_name__}</h3>"
            f"<p>Version {__version__}</p>"
            "<p>BMO — Your Digital Document Companion.<br>"
            "A friendly, fast, secure PDF viewer &amp; editor.</p>"
            "<p>PDF processing runs locally. Shared folders and exports are "
            "under your control. No analytics or telemetry.</p>"
            "<p>Open-source application: AGPL-3.0-only.</p>"
            "<p>Built with PyQt6 and PyMuPDF.</p>")
        privacy = box.addButton("Privacy Policy", QMessageBox.ButtonRole.ActionRole)
        box.addButton(QMessageBox.StandardButton.Ok)
        box.exec()
        if box.clickedButton() is privacy:
            self.show_privacy_policy()

    def show_privacy_policy(self) -> None:
        from app.ui.dialogs.privacy_dialog import PrivacyDialog
        PrivacyDialog(self).exec()

    def show_shortcuts(self) -> None:
        # The same keys as Acrobat wherever Acrobat has one.
        sections = [
            ("Files", [("Open", "Ctrl+O"), ("Save", "Ctrl+S"), ("Save as", "Ctrl+Shift+S"),
                       ("Print", "Ctrl+P"), ("Document properties", "Ctrl+D"),
                       ("Close tab", "Ctrl+W"), ("Next tab", "Ctrl+Tab")]),
            ("Find and move around", [("Find a tool", "Ctrl+K"), ("Find in document", "Ctrl+F"),
                                      ("Go to page", "Ctrl+G or Ctrl+Shift+N"),
                                      ("Next / previous page", "PgDn / PgUp"),
                                      ("First / last page", "Ctrl+Home / Ctrl+End"),
                                      ("Pan with any tool", "Hold Space and drag")]),
            ("Edit", [("Undo / redo", "Ctrl+Z / Ctrl+Y"), ("Copy selection or page text", "Ctrl+C"),
                      ("Delete the selected comment, link or image", "Delete")]),
            ("Pages", [("Delete pages", "Ctrl+Shift+D"), ("Insert pages from PDF", "Ctrl+Shift+I"),
                       ("Crop", "Ctrl+Shift+T"), ("Rotate pages 90° clockwise", "Ctrl+Shift+R")]),
            ("Forms", [("Next / previous field", "Tab / Shift+Tab"),
                       ("Accept the field / restore it", "Enter / Esc"),
                       ("Tick a check box or radio button", "Space")]),
            ("Tools (single letters can be turned off in Settings)",
             [("Select", "V"), ("Hand", "H"), ("Zoom area", "Z"), ("Sticky note", "S"),
              ("Highlight", "U"), ("Draw", "D"), ("Stamp", "K"), ("Text box", "X"),
              ("Back to Select", "Esc")]),
            ("Cloud, polygon and polyline",
             [("Finish the shape", "Double-click or Enter"),
              ("Remove the last corner / drop the shape", "Backspace / Esc")]),
            ("View", [("Zoom in / out", "Ctrl++ / Ctrl+-"),
                      ("Fit page / Actual size / Fit width", "Ctrl+0 / Ctrl+1 / Ctrl+2"),
                      ("Rotate view", "Ctrl+Shift++ / Ctrl+Shift+-"),
                      ("Focus (read mode)", "Ctrl+H"), ("Sidebar", "F4"),
                      ("Present", "F5 or Ctrl+L"), ("Full screen", "F11")]),
        ]
        html = "<table cellpadding=4>" + "".join(
            f"<tr><td colspan=2><br><b>{title}</b></td></tr>" + "".join(
                f"<tr><td>{k}</td><td>{v}</td></tr>" for k, v in rows)
            for title, rows in sections) + "</table>"
        QMessageBox.information(self, "Keyboard Shortcuts", html)

    # ===================================================================
    #  Default PDF reader integration
    # ===================================================================
    def set_as_default_pdf(self) -> None:
        """Register BMO and open the Windows page where the user confirms it."""
        if not file_association.IS_WINDOWS:
            QMessageBox.information(
                self, "BMO", "Setting the default PDF reader is only available on Windows.")
            return
        registered = file_association.register_pdf_handler()
        if not registered:
            QMessageBox.warning(
                self, "BMO",
                "BMO could not register itself as a PDF handler. You can still set it "
                "manually via Settings → Apps → Default apps.")
            return
        opened = file_association.open_default_apps_settings()
        if file_association.is_default():
            QMessageBox.information(self, "Default PDF app", "BMO is already your default PDF reader. 🎉")
            return
        tail = ("The Windows Settings window has opened — choose BMO for the “.pdf” "
                "file type to finish." if opened else
                "Open Settings → Apps → Default apps, search for “.pdf”, and choose BMO.")
        QMessageBox.information(
            self, "Set BMO as default",
            "BMO is now registered as a PDF reader.\n\n"
            f"{tail}\n\n"
            "(Windows requires you to confirm the default app yourself — no program "
            "can change it silently.)")

    def maybe_prompt_default_pdf(self) -> None:
        """First-run prompt offering to make BMO the default PDF reader."""
        if not file_association.IS_WINDOWS:
            return
        settings = get_settings()
        if settings.get("default_prompt_shown"):
            return
        if file_association.is_default():
            settings.set("default_prompt_shown", True)
            return
        dlg = DefaultAppDialog(self)
        accepted = dlg.exec() == QDialog.DialogCode.Accepted
        if dlg.remember or accepted:
            settings.set("default_prompt_shown", True)
        if accepted:
            self.set_as_default_pdf()

    # ===================================================================
    #  First-run welcome tour
    # ===================================================================
    def run_first_run_prompts(self) -> None:
        """Drive the first-launch experience: the welcome tour first (so it
        greets the user before anything else), then the default-reader offer."""
        self.maybe_show_welcome()
        self.maybe_prompt_default_pdf()
        self.maybe_check_for_updates()
        self.sync_shell_merge_menu()

    def sync_shell_merge_menu(self) -> None:
        """Keep the Explorer "Merge into PDF" verb in step with the setting.

        Runs on every start because the registered command embeds this install's
        path: a moved, reinstalled or updated BMO would otherwise leave a menu
        item pointing at an executable that is no longer there.
        """
        try:
            shell_merge.sync_registration(bool(get_settings().get("shell_merge_menu")))
        except Exception:
            pass    # a shell nicety must never block startup

    def maybe_show_welcome(self) -> None:
        """Show the guided tour once, the first time BMO is launched."""
        settings = get_settings()
        if settings.get("welcome_shown"):
            return
        # Mark it shown up front so a crash mid-tour doesn't re-trigger it; the
        # user can always replay from Help → Welcome Tour.
        settings.set("welcome_shown", True)
        self.show_welcome_tour()

    def show_welcome_tour(self) -> None:
        """Display the welcome tour. If the user ends on “Open a PDF”, open the
        file picker so they can dive straight in."""
        dlg = WelcomeDialog(self)
        dlg.exec()
        if dlg.open_requested and self.tabs.count() == 0:
            self.open_file_dialog()

    # ===================================================================
    #  Update checking  (see app/utils/updates.py for the security model)
    # ===================================================================
    def maybe_check_for_updates(self) -> None:
        """Silent startup check: gated by the user's preference and throttled to
        once a day. Stays quiet unless a newer version is actually available."""
        settings = get_settings()
        if not settings.get("check_for_updates", True):
            return
        last = int(settings.get("last_update_check", 0) or 0)
        if time.time() - last < _UPDATE_CHECK_INTERVAL:
            return
        self._start_update_check(silent=True)

    def check_for_updates_now(self) -> None:
        """Manual check from Help → always reports the outcome, even ‘current’."""
        self._start_update_check(silent=False)

    def _start_update_check(self, *, silent: bool) -> None:
        from app.utils import updates
        if not updates.MANIFEST_URL:
            if not silent:
                QMessageBox.information(
                    self, "Check for Updates",
                    "This build has no update service configured.")
            return
        # One in-flight check at a time; ignore re-entry while it runs.
        if getattr(self, "_update_thread", None) is not None:
            return
        thread = _UpdateCheckThread(self)
        self._update_thread = thread
        thread.result_ready.connect(lambda r: self._on_update_result(r, silent=silent))
        thread.finished.connect(self._clear_update_thread)
        thread.start()

    def _clear_update_thread(self) -> None:
        self._update_thread = None

    def _on_update_result(self, result: "updates.UpdateResult", *, silent: bool) -> None:
        settings = get_settings()
        if result.status == "update" and result.info is not None:
            # Record the check only when we reached the server successfully.
            settings.set("last_update_check", int(time.time()))
            if silent and settings.get("update_skipped_version") == result.info.version:
                return  # user asked not to be nagged about this exact version
            self._show_update_available(result.info, silent=silent)
        elif result.status == "current":
            settings.set("last_update_check", int(time.time()))
            if not silent:
                QMessageBox.information(
                    self, "Check for Updates",
                    f"You're running the latest version of BMO ({__version__}).")
        else:  # error — don't update the throttle timestamp, so we retry sooner
            if not silent:
                if result.offline:
                    msg = ("BMO couldn't check for updates right now. Please check "
                           "your internet connection and try again later.")
                else:
                    msg = ("BMO couldn't check for updates right now. The update "
                           "server appears to be temporarily unavailable — please "
                           "try again later.")
                QMessageBox.warning(self, "Check for Updates", msg)

    def _show_update_available(self, info: "updates.UpdateInfo", *, silent: bool) -> None:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("Update Available")
        text = (f"<b>BMO {info.version} is available.</b><br>"
                f"You're currently running {__version__}.")
        box.setText(text)
        if info.notes:
            box.setInformativeText(info.notes)
        download = box.addButton("Download", QMessageBox.ButtonRole.AcceptRole)
        # "Skip this version" only makes sense for the automatic nag.
        skip = (box.addButton("Skip This Version", QMessageBox.ButtonRole.DestructiveRole)
                if silent else None)
        box.addButton("Later", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(download)
        box.exec()

        clicked = box.clickedButton()
        if clicked is download:
            # URL was validated against TRUSTED_HOSTS during the check; re-check
            # here as a belt-and-braces guard before handing it to the browser.
            from app.utils import updates
            if updates.is_safe_download_url(info.url):
                QDesktopServices.openUrl(QUrl(info.url))
        elif skip is not None and clicked is skip:
            get_settings().set("update_skipped_version", info.version)

    # ===================================================================
    #  Recent files menu
    # ===================================================================
    def rebuild_recent_menu(self) -> None:
        self.recent_menu.clear()
        items = get_recent_files().items()
        if hasattr(self, "home") and self.home.isVisible():
            self.home.refresh()
        if not items:
            act = self.recent_menu.addAction("(none)")
            act.setEnabled(False)
            return
        for entry in items:
            path = entry["path"]
            name = Path(path).name
            pin = "📌 " if entry.get("pinned") else ""
            lock = " 🔒" if entry.get("encrypted") else ""
            act = self.recent_menu.addAction(f"{pin}{name}{lock}")
            act.setToolTip(path)
            # Find a tool lists real commands only; recent files stay findable.
            act.setProperty("command_label", f"Open recent: {name}")
            act.setProperty("command_path", "File > Open & create > Open > Recent PDFs")
            act.setProperty("description", path)
            act.triggered.connect(lambda _=False, p=path: self.open_path(p))
        self.recent_menu.addSeparator()
        clear = self.recent_menu.addAction("Clear recent history", lambda: (
            get_recent_files().clear(), self.rebuild_recent_menu()))
        clear.setProperty("command_label", "Clear recent history")
        clear.setProperty("command_path", "File > Open & create > Open > Recent PDFs")
        clear.setProperty("description", "Remove unpinned history entries. Files on disk and pinned entries are kept.")

    # ===================================================================
    #  Theme / chrome
    # ===================================================================
    def apply_theme(self) -> None:
        name = get_settings().get("theme", "dark")
        theme_mod.apply_theme(QApplication.instance(), name,
                              get_settings().get("ui_scale", 100))
        # Re-tint every chrome icon (toolbar, title bar, sidebar tabs, close
        # buttons) for the new theme — they're tinted at creation and would
        # otherwise stay the old theme's color and look washed out.
        icons.refresh_theme_icons()
        resolved = theme_mod.resolve_theme(name)
        # Repaint the area around each page and re-tint per-tab icons.
        canvas_color = theme_mod.palette(name)["canvas"]
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if isinstance(tab, DocumentTab):
                tab.canvas.set_canvas_color(canvas_color)
                self._refresh_tab_title(tab)
        if hasattr(self, "home"):
            self.home.refresh_theme()
        if hasattr(self, "theme_button"):
            self.theme_button.setIcon(icons.icon("sun" if resolved == "dark" else "moon"))

    def _on_system_color_scheme_changed(self, _scheme=None) -> None:
        # Re-apply only when following the system; apply_theme re-resolves
        # "system" to the current Windows light/dark setting.
        if get_settings().get("theme", "system") == "system":
            self.apply_theme()

    def toggle_theme(self) -> None:
        current = theme_mod.resolve_theme(get_settings().get("theme", "system"))
        get_settings().set("theme", "light" if current == "dark" else "dark")
        self.apply_theme()

    def toggle_sidebar(self) -> None:
        if not self.current_state():
            return
        visible = not self.sidebar.isVisible()
        self.sidebar.setVisible(visible)
        get_settings().set("sidebar_visible", visible)

    def set_theme(self, name: str) -> None:
        if name in ("light", "dark", "system"):
            get_settings().set("theme", name)
            self.apply_theme()

    def toggle_ribbon_density(self) -> None:
        settings = get_settings()
        settings.set("ribbon_density", "compact"
                     if settings.get("ribbon_density", "comfortable") == "comfortable"
                     else "comfortable")
        self._apply_ribbon_density()

    def _apply_ribbon_density(self) -> None:
        if not hasattr(self, "ribbon_stack"):
            return
        compact = get_settings().get("ribbon_density", "comfortable") == "compact"
        height = max(50, self.fontMetrics().height() + 30)
        groups = [g for i in range(self.ribbon_stack.count())
                  for g in getattr(self.ribbon_stack.widget(i), "groups", [])]
        if not compact and groups:
            # Comfortable shows each group's name under its buttons.
            height += groups[0].caption.sizeHint().height() + 2
        self.ribbon_stack.setFixedHeight(height)
        for group in groups:
            group.set_caption_visible(not compact)
        # Button sizes changed: refold each tab's groups to the window width.
        for i in range(self.ribbon_stack.count()):
            page = self.ribbon_stack.widget(i)
            if hasattr(page, "schedule_fit"):
                page.schedule_fit()
        if hasattr(self, "ribbon_density_action"):
            self.ribbon_density_action.setChecked(compact)

    def toggle_fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _toggle_max_restore(self) -> None:
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def _update_chrome_state(self) -> None:
        self.apply_theme()
        self._apply_ribbon_density()

    def _update_title(self) -> None:
        st = self.current_state()
        if st:
            mod = "● " if st.is_modified else ""
            self.setWindowTitle(f"{mod}{st.display_name} — {__product_name__}")
        else:
            self.setWindowTitle(__product_name__)

    # ===================================================================
    #  Helpers
    # ===================================================================
    def _update_document_command_state(self) -> None:
        """Keep the ribbon honest when no document is open.

        The previous shell made every command look available and surfaced a
        transient error only after a click.  Disabling document-bound actions
        gives the Home workspace a clear first task and reduces misfires.
        """
        from app.security.permissions import COMMAND_PERMISSIONS
        state = self.current_state()
        ready = bool(state and state.is_open and self.workspace_stack.currentWidget() is self.document_workspace)
        for action in getattr(self, "_document_actions", []):
            enabled = ready
            if ready and action.text() == "Undo":
                enabled = state.can_undo
            elif ready and action.text() == "Redo":
                enabled = state.can_redo
            elif ready:
                # Owner-password restrictions: print, copy and edit commands
                # the document forbids stay visible but unavailable.
                needed = COMMAND_PERMISSIONS.get(action.property("command_label"))
                enabled = needed is None or state.allows(needed)
            action.setEnabled(enabled)

        if hasattr(self, "page_input"):
            self.page_input.setEnabled(ready)
            if not ready:
                self.page_input.blockSignals(True)
                self.page_input.setRange(1, 1)
                self.page_input.setSuffix(" / —")
                self.page_input.setValue(1)
                self.page_input.blockSignals(False)
        if hasattr(self, "zoom_input"):
            self.zoom_input.setEnabled(ready)
            if not ready:
                self.zoom_input.setCurrentText("100%")
        if hasattr(self, "sidebar_toggle_button"):
            self.sidebar_toggle_button.setEnabled(ready)

    def _require(self, st) -> bool:
        if st and self.workspace_stack.currentWidget() is self.home:
            self._show_document_workspace()
        if not st or not st.is_open:
            self.status.showMessage("Open a document first", 1500)
            return False
        return True

    def _permitted(self, st, permission: int) -> bool:
        """Refuse an action the document's security settings forbid."""
        from app.security.permissions import LOCKED_MESSAGE
        if st.allows(permission):
            return True
        self.status.showMessage(LOCKED_MESSAGE, 6000)
        return False

    def _ensure_owner(self, st) -> bool:
        """Ask for the owner password before changing a document's security."""
        if not st.was_encrypted or st.owner_access:
            return True
        password, ok = QInputDialog.getText(
            self, "Permissions password",
            "This PDF's security settings are locked. Type its permissions password to change them:",
            QLineEdit.EchoMode.Password)
        if not ok:
            return False
        if not st.unlock_owner(password):
            QMessageBox.warning(self, "Permissions password", "That is not the document's permissions password.")
            return False
        self._update_document_command_state()
        return True

    def _audit(self, st: DocumentState) -> audit_log.AuditLog:
        return audit_log.AuditLog(st.display_name)

    def _ask_page_range(self, title: str, default_pages: list, total: int) -> list | None:
        default = pm.format_page_range(default_pages)
        text, ok = QInputDialog.getText(
            self, title, f"Which pages? This document has {total} pages.\n"
            "Use commas and dashes, for example 1, 3, 5-8.", text=default)
        if not ok:
            return None
        try:
            return self._parse_range(text, total)
        except ValueError:
            QMessageBox.warning(self, title, f"Enter page numbers from 1 to {total}, "
                                "using commas or ascending ranges.")
            return None

    @staticmethod
    def _parse_range(text: str, total: int) -> list:
        out: list[int] = []
        for part in text.split(","):
            first, separator, last = part.partition("-")
            start = int(first)
            end = int(last) if separator else start
            if not 1 <= start <= end <= total:
                raise ValueError("Page range is outside the document or reversed.")
            out.extend(range(start - 1, end))
        return out

    def _progress(self, title: str, maximum: int) -> QProgressDialog:
        dlg = QProgressDialog(title, "Cancel", 0, maximum, self)
        dlg.setWindowTitle("BMO")
        dlg.setMinimumDuration(300)
        dlg.setValue(0)
        return dlg

    def _busy(self, label: str):
        return _BusyCursor(self, label)

    def _run_job(self, title, work, *, state=None, source=_UNSET,
                 label="", on_done=None) -> DocumentJob:
        """Run *work* off the GUI thread with progress and a working Cancel.

        *work* receives ``(doc, report, cancelled)`` and runs against a private
        copy of the document — see :mod:`app.state.document_job`. *on_done* is
        called on the GUI thread as ``on_done(revision, result)``; compare the
        revision against ``state.revision`` (or use
        :func:`apply_document_bytes`) before replacing document content.
        """
        st = state if state is not None else self.current_state()
        revision = st.revision if st is not None else 0
        if source is _UNSET:
            # Default: work against a snapshot of the current document. Pass
            # source=None explicitly for jobs that open their own files.
            source = st.snapshot() if st is not None else None
        job = DocumentJob(revision, source, st.password if st else None,
                          work, label or title, self)

        def _finished(rev: int, result: JobResult) -> None:
            self._jobs = [j for j in self._jobs if j is not job]
            if on_done is not None:
                on_done(rev, result)
            job.deleteLater()

        # Dismiss progress before a completion handler opens a modal review.
        JobProgressDialog(title, job, self)   # parented; shows only if slow
        job.completed.connect(_finished)
        self._jobs.append(job)
        job.start()
        return job

    # ----------------------------------------------------- crash recovery
    def _is_secondary_view(self, st: DocumentState) -> bool:
        """Guard saves from a companion view.

        A second view is its own DocumentState over the same file, so saving it
        would write the last-saved content back over whatever the original tab
        has been editing.
        """
        tab = self._tab_for_state(st)
        if tab is None or not getattr(tab, "secondary_view", False):
            return False
        QMessageBox.information(
            self, "Read-only view",
            "This is a second view of the document, so it can't be saved — "
            "that would overwrite the edits in the original tab.\n\n"
            "Switch to the original tab to save, or use Save As to fork it "
            "to a new file.")
        return True

    def _tab_for_state(self, st: DocumentState) -> DocumentTab | None:
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if isinstance(tab, DocumentTab) and tab.state is st:
                return tab
        return None

    def _discard_recovery_for(self, st: DocumentState) -> None:
        """Drop a document's parked copy once it has a real home on disk."""
        tab = self._tab_for_state(st)
        if tab is not None and tab.recovery_id:
            self._recovery_writer.submit(tab.recovery_id, None)
            tab.recovery_id = None
            tab.recovery_revision = -1

    def _recovery_failed(self, entry_id: str, revision: int, message: str) -> None:
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if (isinstance(tab, DocumentTab) and tab.recovery_id == entry_id
                    and tab.recovery_revision == revision):
                tab.recovery_revision = -1  # Allow the next checkpoint to retry.
                self.status.showMessage(f"Recovery failed: {message}", 8000)
                return

    def offer_crash_recovery(self) -> None:
        """Offer back documents left parked by an abnormal exit."""
        entries = crash_recovery.pending(exclude_active=True)
        if not entries:
            return
        listing = "\n".join(f"• {e.name}  ({e.when})" for e in entries[:10])
        answer = QMessageBox.question(
            self, "Recover unsaved work",
            f"BMO closed unexpectedly with {len(entries)} unsaved document(s):\n\n"
            f"{listing}\n\nReopen them?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes)
        if answer != QMessageBox.StandardButton.Yes:
            for entry in entries:
                crash_recovery.discard(entry.entry_id)
            return
        restored = 0
        for entry in entries:
            try:
                state = DocumentState()
                recovered = entry.read_bytes()
                with fitz.open(stream=recovered, filetype="pdf") as probe:
                    encrypted = bool(probe.needs_pass or (probe.metadata or {}).get("encryption"))
                if encrypted:
                    password = PasswordDialog.get_password(entry.name, False, self)
                    if password is None:
                        continue
                    from app.security.envelope import EncryptionEnvelope
                    envelope = EncryptionEnvelope(recovered, password)
                    doc = fitz.open(stream=recovered, filetype="pdf")
                    access = doc.authenticate(password) if password else 0
                    if doc.needs_pass and not access:
                        doc.close()
                        continue
                    granted = doc.permissions
                    state.load_bytes(doc.tobytes())
                    doc.close()
                    state._envelope = envelope
                    state.was_encrypted = True
                    state.password = password
                    # Restrictions survive recovery like any other reopen.
                    state.permissions = granted
                    state.owner_access = bool(access & 4) or permissions.is_complete(granted)
                    state._protected_source = recovered
                else:
                    state.load_bytes(recovered)
                # Deliberately restored as an *unsaved* tab: the user still
                # chooses where it lands, and no existing file is touched.
                self._add_tab(state)
                restored += 1
                crash_recovery.discard(entry.entry_id)
            except Exception:
                continue
        if restored:
            self.status.showMessage(
                f"Recovered {restored} unsaved document(s) — use Save As to keep them",
                8000)

    # ------------------------------------------------- window/layout state
    def _restore_window_state(self) -> None:
        """Restore size, position and panel layout from the last session."""
        s = get_settings()
        stored = s.get("window_geometry", "")
        if stored:
            try:
                self.restoreGeometry(QByteArray(bytes.fromhex(stored)))
            except (ValueError, TypeError):
                pass
            if (not self._is_on_a_screen()
                    or self.width() < 900 or self.height() < 600):
                # Either the saved position belonged to a monitor that is no
                # longer attached (window stranded off-screen), or the size was
                # too small to lay the ribbon out — which elides the page and
                # zoom controls. Fall back to the default in both cases.
                self.resize(1280, 820)
                self.move(100, 100)
        if s.get("window_maximized", False):
            self.showMaximized()

        sizes = self.splitter.sizes()
        if len(sizes) == 3:
            # Clamp to the minimums. Restoring a stored 0 (which earlier builds
            # wrote whenever the app closed on the Home screen, where both
            # panels are hidden) collapsed the sidebar and the tool options
            # panel to nothing — so this also repairs a poisoned settings file.
            side = max(_MIN_SIDEBAR_WIDTH, int(s.get("sidebar_width", 0) or 0))
            right = max(_MIN_RIGHT_PANEL_WIDTH, int(s.get("right_panel_width", 0) or 0))
            middle = max(320, sum(sizes) - side - right)
            self.splitter.setSizes([side, middle, right])

        panel = int(s.get("sidebar_panel", 0))
        if 0 <= panel < self.sidebar.tabs.count():
            self.sidebar.tabs.setCurrentIndex(panel)

    def _is_on_a_screen(self) -> bool:
        frame = self.frameGeometry()
        return any(screen.availableGeometry().intersects(frame)
                   for screen in QGuiApplication.screens())

    def _save_window_state(self) -> None:
        s = get_settings()
        maximized = self.isMaximized()
        s.set("window_maximized", maximized)
        if not maximized:
            # Save the restored geometry, not the maximized frame, so
            # un-maximizing later lands back where the user had it.
            s.set("window_geometry", bytes(self.saveGeometry()).hex())
        # Only record a panel's width when it is actually on screen at a usable
        # size. Closing from the Home workspace (both panels hidden) reports 0,
        # and persisting that collapses them on the next launch.
        sizes = self.splitter.sizes()
        if len(sizes) == 3:
            if self.sidebar.isVisible() and sizes[0] > 0:
                s.set("sidebar_width", max(_MIN_SIDEBAR_WIDTH, sizes[0]))
            if self.right_panel.isVisible() and sizes[2] > 0:
                s.set("right_panel_width", max(_MIN_RIGHT_PANEL_WIDTH, sizes[2]))
        s.set("sidebar_panel", self.sidebar.tabs.currentIndex())

    def _shutdown_jobs(self) -> None:
        """Interrupt and join background jobs before the window is destroyed."""
        for job in list(self._jobs):
            try:
                job.cancel()
                job.wait(3000)
            except Exception:
                pass
        self._jobs.clear()

    # ===================================================================
    #  Shortcuts / timers / events
    # ===================================================================
    def _extra_shortcuts(self) -> None:
        def sc(seq, slot):
            s = QShortcut(QKeySequence(seq), self)
            s.activated.connect(slot)
            return s
        # Single-letter tool keys (V, H, Z, S, U, D, K, X) are bound to the
        # tool actions by ribbon.apply_tool_keys and can be switched off.
        sc(Qt.Key.Key_Escape, self._on_escape)
        sc("Ctrl+Tab", self._next_tab)
        sc("PgDown", self.go_next)
        sc("PgUp", self.go_prev)
        sc("Ctrl+Home", self.go_first)
        sc("Ctrl+End", self.go_last)
        sc("Ctrl+K", self.show_command_palette)
        # F5 (presentation) is registered by its ribbon action.

    def _next_tab(self) -> None:
        if self.tabs.count() > 1:
            self.tabs.setCurrentIndex((self.tabs.currentIndex() + 1) % self.tabs.count())

    def _setup_timers(self) -> None:
        s = get_settings()
        if not hasattr(self, "_autosave_timer"):
            self._autosave_timer = QTimer(self)
            self._autosave_timer.timeout.connect(self._auto_save)
            self._recovery_timer = QTimer(self)
            self._recovery_timer.timeout.connect(self._checkpoint_recovery)
            self._idle_timer = QTimer(self)
            self._idle_timer.setSingleShot(True)
            self._idle_timer.timeout.connect(self._auto_lock)
        interval = int(s.get("auto_save_interval", 0))
        self._autosave_timer.stop()
        if interval > 0:
            self._autosave_timer.start(interval * 60_000)
        recovery_minutes = int(s.get("recovery_interval", 1))
        self._recovery_timer.stop()
        if recovery_minutes > 0:
            self._recovery_timer.start(recovery_minutes * 60_000)
        self._lock_ms = int(s.get("auto_lock_timeout", 0)) * 60_000
        self._reset_idle_timer()

    def _checkpoint_recovery(self) -> None:
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if not isinstance(tab, DocumentTab) or not tab.state.is_modified:
                continue
            self._checkpoint_tab(tab)

    def _checkpoint_tab(self, tab: DocumentTab) -> None:
        if tab.recovery_revision == tab.state.revision:
            return
        try:
            snapshot = tab.state.recovery_snapshot()
            tab.recovery_id = tab.recovery_id or uuid.uuid4().hex
            self._recovery_writer.submit(tab.recovery_id, snapshot)
            tab.recovery_revision = snapshot.revision
        except Exception as exc:
            self.status.showMessage("A recovery copy couldn't be saved. "
                                    f"{plain(exc, 'Recovery')}", 8000)

    def _auto_save(self) -> None:
        failures: list[str] = []
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if isinstance(tab, DocumentTab) and tab.canvas.inline_editor:
                if not tab.canvas.inline_editor.flush():
                    continue
            if not isinstance(tab, DocumentTab) or not tab.state.is_modified:
                continue
            if tab.secondary_view or (tab.state.has_signatures and not tab.state.signatures_invalidated):
                self._checkpoint_tab(tab)
                continue
            if tab.state.path:
                try:
                    if (tab.state.opened_sha256 and
                            tab.state.current_file_hash() != tab.state.opened_sha256):
                        self._checkpoint_tab(tab)
                        failures.append(f"{tab.state.display_name}: the file changed on disk. "
                                        "Use Save As to keep your edits separately.")
                        continue
                    tab.state.save()
                    self._rewatch_file(tab.state.path)
                    self._refresh_tab_title(tab)
                    self._discard_recovery_for(tab.state)
                except Exception as exc:
                    self._checkpoint_tab(tab)
                    failures.append(f"{tab.state.display_name}: {plain(exc, 'Auto-save')}")
            else:
                # Never saved anywhere, so there is nothing to save *to* —
                # park a copy instead so a crash doesn't lose the work.
                self._checkpoint_tab(tab)
        # Silence here meant a read-only or locked file failed to auto-save
        # every few minutes with the user believing their work was safe. Report
        # it in the status bar rather than interrupting with a modal.
        if failures:
            self.status.showMessage("Auto-save failed — " + failures[0], 8000)

    def _reset_idle_timer(self) -> None:
        if getattr(self, "_locking", False):
            return
        if getattr(self, "_lock_ms", 0) > 0:
            self._idle_timer.start(self._lock_ms)
        elif hasattr(self, "_idle_timer"):
            self._idle_timer.stop()

    def _auto_lock(self) -> None:
        protected = [self.tabs.widget(i) for i in range(self.tabs.count())
                     if self.tabs.widget(i).state.password]
        if not protected or getattr(self, "_locking", False):
            return
        self._locking = True
        self._idle_timer.stop()
        self.read_aloud.stop()
        content = self.centralWidget()
        content.hide()
        try:
            for tab in protected:
                retry = False
                while self.tabs.indexOf(tab) >= 0:
                    pw = PasswordDialog.get_password(tab.state.display_name, retry, self)
                    if pw == tab.state.password:
                        break
                    if pw is None:
                        self._close_tab_index(self.tabs.indexOf(tab))
                        if not tab.state.is_open:
                            break
                    retry = pw is not None
        finally:
            content.show()
            self._locking = False
            self._reset_idle_timer()

    def eventFilter(self, obj, event) -> bool:
        if event.type() in (QEvent.Type.MouseMove, QEvent.Type.KeyPress,
                            QEvent.Type.MouseButtonPress, QEvent.Type.Wheel):
            self._reset_idle_timer()
        return super().eventFilter(obj, event)

    def closeEvent(self, event) -> None:
        if not self.editing.finish():
            event.ignore()
            return
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if isinstance(tab, DocumentTab) and tab.state.is_modified:
                self.tabs.setCurrentIndex(i)
                if not self._confirm_discard(tab.state):
                    event.ignore()
                    return
        self.read_aloud.stop()
        # Search and background jobs own cancellable worker threads; stop them
        # before Qt tears down child widgets during application shutdown.
        try:
            self.search_panel._shutdown_workers()
        except Exception:
            pass
        self.home.previews.shutdown()
        self._shutdown_jobs()
        # This window filters events for the whole application (idle tracking
        # for auto-lock). Leaving the filter installed on a window that is
        # being destroyed lets Qt dispatch into freed memory.
        try:
            QApplication.instance().removeEventFilter(self)
        except Exception:
            pass
        session = []
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if isinstance(tab, DocumentTab):
                self._remember_view_state(tab)
                tab.canvas.shutdown()
                if tab.state.path:
                    session.append(str(tab.state.path))
        get_settings().set("last_session", session)
        self._save_window_state()
        # Only remove copies owned by this window; another instance may be working.
        self._recovery_timer.stop()
        self._autosave_timer.stop()
        for i in range(self.tabs.count()):
            tab = self.tabs.widget(i)
            if isinstance(tab, DocumentTab):
                self._discard_recovery_for(tab.state)
        self._recovery_writer.shutdown()
        # Let any in-flight update check finish so the QThread isn't destroyed
        # while still running (it's a short network call, capped by its timeout).
        thread = getattr(self, "_update_thread", None)
        if thread is not None and thread.isRunning():
            thread.wait(2000)
        get_settings().save()
        event.accept()

    # --- Frameless edge resizing ---
    def mousePressEvent(self, event) -> None:
        edge = self._edge_at(event.position().toPoint())
        if (edge and event.button() == Qt.MouseButton.LeftButton
                and not self.isMaximized() and not self.isFullScreen()):
            handle = self.windowHandle()
            # Qt's frameless Windows HWND has no native sizing frame. Resize it
            # directly instead of relying on an asynchronously posted SC_SIZE.
            if (QGuiApplication.platformName() == "windows"
                    or handle is None or not handle.startSystemResize(edge)):
                self._resize_drag = (edge, event.globalPosition().toPoint(), self.geometry())
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._resize_drag is not None and event.buttons() & Qt.MouseButton.LeftButton:
            edge, start, original = self._resize_drag
            delta = event.globalPosition().toPoint() - start
            rect = original.adjusted(
                delta.x() if edge & Qt.Edge.LeftEdge else 0,
                delta.y() if edge & Qt.Edge.TopEdge else 0,
                delta.x() if edge & Qt.Edge.RightEdge else 0,
                delta.y() if edge & Qt.Edge.BottomEdge else 0,
            )
            size = rect.size().expandedTo(self.minimumSize()).boundedTo(self.maximumSize())
            rect.setSize(size)
            if edge & Qt.Edge.LeftEdge:
                rect.moveRight(original.right())
            if edge & Qt.Edge.TopEdge:
                rect.moveBottom(original.bottom())
            self.setGeometry(rect)
            event.accept()
            return
        self._resize_drag = None
        if not self.isMaximized() and not self.isFullScreen():
            self._update_resize_cursor(self._edge_at(event.position().toPoint()))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._resize_drag = None
        super().mouseReleaseEvent(event)

    def changeEvent(self, event) -> None:
        if event.type() == QEvent.Type.WindowStateChange:
            margin = 0 if self.isMaximized() or self.isFullScreen() else _RESIZE_MARGIN
            self.setContentsMargins(margin, margin, margin, margin)
            self._resize_drag = None
            self.unsetCursor()
        super().changeEvent(event)

    def _edge_at(self, pos: QPoint):
        m = _RESIZE_MARGIN
        w, h = self.width(), self.height()
        if not self.rect().contains(pos):
            return None
        left, right = pos.x() < m, pos.x() >= w - m
        top, bottom = pos.y() < m, pos.y() >= h - m
        edge = Qt.Edge(0)
        if left:
            edge |= Qt.Edge.LeftEdge
        if right:
            edge |= Qt.Edge.RightEdge
        if top:
            edge |= Qt.Edge.TopEdge
        if bottom:
            edge |= Qt.Edge.BottomEdge
        return edge if edge.value else None

    def _update_resize_cursor(self, edge) -> None:
        cursors = {
            Qt.Edge.LeftEdge.value: Qt.CursorShape.SizeHorCursor,
            Qt.Edge.RightEdge.value: Qt.CursorShape.SizeHorCursor,
            Qt.Edge.TopEdge.value: Qt.CursorShape.SizeVerCursor,
            Qt.Edge.BottomEdge.value: Qt.CursorShape.SizeVerCursor,
            (Qt.Edge.LeftEdge | Qt.Edge.TopEdge).value: Qt.CursorShape.SizeFDiagCursor,
            (Qt.Edge.RightEdge | Qt.Edge.BottomEdge).value: Qt.CursorShape.SizeFDiagCursor,
            (Qt.Edge.RightEdge | Qt.Edge.TopEdge).value: Qt.CursorShape.SizeBDiagCursor,
            (Qt.Edge.LeftEdge | Qt.Edge.BottomEdge).value: Qt.CursorShape.SizeBDiagCursor,
        }
        if edge is not None and edge.value in cursors:
            self.setCursor(cursors[edge.value])
        else:
            self.unsetCursor()


class _BusyCursor:
    """Context manager that shows a wait cursor for a blocking operation."""

    def __init__(self, window, label: str) -> None:
        self.window = window
        self.label = label

    def __enter__(self):
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        self.window.status.showMessage(self.label)
        QApplication.processEvents()
        return self

    def __exit__(self, *exc):
        QApplication.restoreOverrideCursor()
        self.window.status.clearMessage()
        return False
