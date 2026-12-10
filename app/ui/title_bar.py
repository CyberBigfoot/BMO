"""Themed frameless-window title bar.

Hosts the logo, Home, document tabs, file actions, and window controls. Drag to
move, double-click to maximize/restore. The owning window handles edge resizing.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal, QEvent, QTimer, QSize
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QToolButton, QTabBar, QWidget, QSizePolicy, QMenu,
)

from app.ui import icons


class _WindowControlButton(QPushButton):
    """A title-bar window control (minimize / maximize / close).

    Its icon is re-tinted to *hover_role* while the mouse is over it, so it
    never blends into the colored hover background — most importantly the red
    close button, whose X would otherwise vanish against the red fill. The
    rest-state tint follows the theme via :func:`icons.themed`.
    """

    def __init__(self, icon_name: str, rest_role: str, hover_role: str,
                 parent=None) -> None:
        super().__init__(parent)
        self._icon_name = icon_name
        self._rest_role = rest_role
        self._hover_role = hover_role
        # Tint with the rest color now and re-tint on every theme change.
        icons.themed(self.setIcon, icon_name, 16, rest_role)

    def enterEvent(self, event) -> None:
        self.setIcon(icons.icon(self._icon_name, 16, self._hover_role))
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.setIcon(icons.icon(self._icon_name, 16, self._rest_role))
        super().leaveEvent(event)


class TitleBar(QFrame):
    minimize_requested = pyqtSignal()
    maximize_requested = pyqtSignal()
    close_requested = pyqtSignal()
    search_submitted = pyqtSignal(str)
    home_requested = pyqtSignal()
    open_requested = pyqtSignal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("TitleBar")
        self.setFixedHeight(48)
        # Always show the arrow cursor on the bar: while dragging, the bar holds
        # the mouse grab, and without its own cursor it would inherit (and keep
        # showing) the window's resize cursor — the "stuck expanding pointer".
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self._press_pos = None
        self._win_pos = None
        self._dragging = False

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 6, 0)
        lay.setSpacing(8)

        # Use the same original mark as the application and installer icon.
        logo = QLabel()
        logo.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        logo.setPixmap(icons.pixmap("logo", 30, "accent"))
        logo.setAccessibleName("BMO PDF Suite")
        lay.addWidget(logo)

        title = QLabel("BMO")
        title.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        title.setObjectName("TitleText")
        lay.addWidget(title)
        self.home_button = QToolButton()
        self.home_button.setObjectName("HomeTab")
        self.home_button.setText("Home")
        self.home_button.setCheckable(True)
        self.home_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        icons.themed(self.home_button.setIcon, "home", 20)
        self.home_button.setToolTip("Home — recent and pinned documents")
        self.home_button.setAccessibleName("Home workspace")
        self.home_button.clicked.connect(self.home_requested.emit)
        lay.addWidget(self.home_button)
        self.document_tabs = QTabBar()
        self.document_tabs.setObjectName("DocumentTabs")
        self.document_tabs.setExpanding(False)
        self.document_tabs.setMovable(True)
        self.document_tabs.setTabsClosable(True)
        self.document_tabs.setUsesScrollButtons(True)
        self.document_tabs.setElideMode(Qt.TextElideMode.ElideMiddle)
        self.document_tabs.setMinimumWidth(0)
        self.document_tabs.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        # QTabBar accepts mouse events even outside its tabs. That empty area
        # fills most of the title bar and must remain a window drag surface.
        self.document_tabs.installEventFilter(self)
        lay.addWidget(self.document_tabs, 1)
        new = QToolButton()
        icons.themed(new.setIcon, "plus", 18)
        new.setToolTip("Open another PDF (Ctrl+O)")
        new.setAccessibleName("Open another PDF")
        new.clicked.connect(self.open_requested.emit)
        lay.addWidget(new)
        self.actions = QWidget()
        self.action_layout = QHBoxLayout(self.actions)
        self.action_layout.setContentsMargins(0, 0, 0, 0)
        self.action_layout.setSpacing(4)
        lay.addWidget(self.actions)
        self.search = QLineEdit()
        self.search.setObjectName("SearchBar")
        self.search.setAccessibleName("Search the document")
        self.search.setPlaceholderText("Search the document…   (Ctrl+F)")
        self.search.setFixedWidth(320)
        self.search.returnPressed.connect(
            lambda: self.search_submitted.emit(self.search.text()))
        # Search UI lives in the document's search panel; retain the signal API.
        self.search.hide()

        self.min_btn = self._control("minimize", "Minimize", self.minimize_requested)
        self.max_btn = self._control("maximize", "Maximize / Restore", self.maximize_requested)
        self.close_btn = self._control("close", "Close", self.close_requested, danger=True)
        # Keep a grip beside the window controls even when open tabs fill the strip.
        lay.addSpacing(56)
        for b in (self.min_btn, self.max_btn, self.close_btn):
            lay.addWidget(b)
        QTimer.singleShot(0, self._fit_height)

    def _fit_height(self):
        if hasattr(self, "home_button"):
            self.setFixedHeight(max(48, self.home_button.sizeHint().height()+8,
                                    self.actions.sizeHint().height()+8,
                                    self.document_tabs.sizeHint().height()))

    def bind_window(self, window):
        self._window = window
        self.home_requested.connect(window._show_home_workspace)
        self.open_requested.connect(window.open_file_dialog)
        self.document_tabs.currentChanged.connect(self._activate)
        self.document_tabs.tabBarClicked.connect(self._activate)
        self.document_tabs.tabCloseRequested.connect(window._close_tab_index)
        self.document_tabs.tabMoved.connect(self._move_tab)
        self.document_tabs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.document_tabs.customContextMenuRequested.connect(self._tab_menu)
        for label in ("Undo", "Redo", "Find", "Print", "Save"):
            action = next(a for a in window._document_actions if a.property("command_label") == label)
            button = QToolButton()
            button.setDefaultAction(action)
            button.setObjectName("TitleSave" if label == "Save" else "TitleAction")
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly if label == "Save" else Qt.ToolButtonStyle.ToolButtonIconOnly)
            button.setIconSize(QSize(20, 20))
            button.setAccessibleName(label)
            self.action_layout.addWidget(button)
        self.sync_tabs()

    def _move_tab(self, source, destination):
        self._window.tabs.tabBar().moveTab(source, destination)
        self.sync_tabs()

    def _activate(self, index):
        if index < 0:
            return
        self._window.tabs.setCurrentIndex(index)
        self._window._show_document_workspace()
        self._window._update_document_command_state()

    def _tab_menu(self, point):
        index = self.document_tabs.tabAt(point)
        if index < 0:
            return
        menu = QMenu(self)
        menu.addAction("Close", lambda: self._window._close_tab_index(index))
        menu.addAction("Close other tabs", lambda: self._window._close_others(index))
        menu.exec(self.document_tabs.mapToGlobal(point))

    def sync_tabs(self):
        if not hasattr(self, "_window"):
            return
        source = self._window.tabs
        bar = self.document_tabs
        bar.blockSignals(True)
        while bar.count() > source.count():
            bar.removeTab(bar.count()-1)
        while bar.count() < source.count():
            bar.addTab("")
        for i in range(source.count()):
            bar.setTabText(i, source.tabText(i))
            bar.setTabToolTip(i, source.tabToolTip(i))
            close = bar.tabButton(i, QTabBar.ButtonPosition.RightSide)
            if not isinstance(close, QToolButton):
                close = QToolButton()
                close.setObjectName("TabClose")
                icons.themed(close.setIcon, "close", 13, "muted")
                close.setIconSize(QSize(13, 13))
                close.setToolTip("Close tab")
                close.setAccessibleName("Close tab")
                close.clicked.connect(lambda _=False, b=close: self._window._close_tab_index(b.property("tab_index")))
                bar.setTabButton(i, QTabBar.ButtonPosition.RightSide, close)
            close.setProperty("tab_index", i)
        bar.setCurrentIndex(source.currentIndex())
        bar.blockSignals(False)

    def set_home(self, active):
        self.home_button.setChecked(active)
        self.home_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if active else Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.actions.setVisible(not active)
        self.sync_tabs()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            QTimer.singleShot(0, self._fit_height)

    def _control(self, icon_name: str, tip: str, signal, danger: bool = False) -> QPushButton:
        # Close: red X at rest → white X on the red hover fill.
        # Min/Max: muted glyph at rest → full-strength text color on the
        # subtle hover fill. Either way the icon stays legible on hover.
        rest_role = "danger" if danger else "muted"
        hover_role = "#FFFFFF" if danger else "text"
        btn = _WindowControlButton(icon_name, rest_role, hover_role, self)
        btn.setObjectName("CloseControl" if danger else "WindowControl")
        btn.setToolTip(tip)
        btn.setAccessibleName(tip)
        btn.setFixedSize(46, 44)
        btn.clicked.connect(signal.emit)
        return btn

    # --- window drag (with drag-to-top-edge maximize, like Windows snap) ---
    def eventFilter(self, watched, event):
        if watched is self.document_tabs:
            kind = event.type()
            if kind in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
                if event.button() == Qt.MouseButton.LeftButton and watched.tabAt(event.position().toPoint()) < 0:
                    if kind == QEvent.Type.MouseButtonDblClick:
                        self.mouseDoubleClickEvent(event)
                    else:
                        self.mousePressEvent(event)
                    event.accept()
                    return True
            elif kind == QEvent.Type.MouseMove and self._press_pos is not None:
                self.mouseMoveEvent(event)
                event.accept()
                return True
            elif kind == QEvent.Type.MouseButtonRelease and self._press_pos is not None:
                self.mouseReleaseEvent(event)
                event.accept()
                return True
            elif kind in (QEvent.Type.UngrabMouse, QEvent.Type.Hide):
                self._press_pos = None
        return super().eventFilter(watched, event)

    def _screen_top(self) -> int:
        scr = self.window().screen()
        return scr.geometry().top() if scr else 0

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self.window().isFullScreen():
            self._press_pos = event.globalPosition().toPoint()
            self._win_pos = self.window().frameGeometry().topLeft()
            self._dragging = False
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._press_pos is not None and event.buttons() & Qt.MouseButton.LeftButton:
            win = self.window()
            gpos = event.globalPosition().toPoint()
            if not self._dragging:
                if (gpos - self._press_pos).manhattanLength() < QApplication.startDragDistance():
                    return
                if win.isMaximized():
                    anchor = self._press_pos - self._win_pos
                    ratio = anchor.x() / max(1, win.width())
                    win.showNormal()
                    win.move(gpos.x() - round(win.width() * ratio), gpos.y() - anchor.y())
                    self._win_pos = win.frameGeometry().topLeft()
                    self._press_pos = gpos
                handle = win.windowHandle()
                if handle is not None and handle.startSystemMove():
                    self._press_pos = None
                    event.accept()
                    return
                self._dragging = True
            if gpos.y() <= self._screen_top() + 3:
                win.showMaximized()
                self._press_pos = None
            else:
                win.move(self._win_pos + (gpos - self._press_pos))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = None
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton and not self.window().isFullScreen():
            self._press_pos = None
            self.maximize_requested.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)
