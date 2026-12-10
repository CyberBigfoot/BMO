"""Contextual ribbon — tabbed replacement for the old menu bar + toolbar.

``build_ribbon`` produces task-based tabs, persistent document controls and
two-row command groups. Narrow windows can scroll both the tabs and commands.

It deliberately preserves the contract the rest of the window relies on, exactly
as the old ``menubar`` / ``toolbar`` modules did:

* ``mw._tool_actions``    — checkable tool QActions, one exclusive group.
* ``mw._view_actions`` / ``mw._reading_actions`` — checkable mode QActions.
* ``mw.page_input`` / ``mw.zoom_input`` — editable controls updated on nav/zoom.
* ``mw.theme_button``     — its icon is swapped by ``MainWindow.apply_theme``.
* ``mw.recent_menu``      — repopulated by ``MainWindow.rebuild_recent_menu``.
* ``mw.ribbon_tabs``      — {name: (stack index, tab button)} for programmatic
  tab activation (``MainWindow.select_ribbon_tab``).
* every shortcut is reattached window-wide (the menu bar that used to host them
  is gone), and every icon is registered via ``icons.themed`` for re-tinting.
"""
from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, QEvent, QTimer, QPointF
from PyQt6.QtGui import QAction, QActionGroup, QKeySequence, QPainter, QPen, QPalette
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QGridLayout,
    QLabel,
    QMenu,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from app.ui import icons
from app.viewer.pdf_canvas import Tool
from app.ui.tool_help import TOOLS, TABS, COMMANDS

ICON_SIZE = 20
CHROME_ICON = 18


# --------------------------------------------------------------------------- #
#  Small builders
# --------------------------------------------------------------------------- #
#: Commands that live outside the ribbon tabs: the title bar (Save, Undo, Redo,
#: Find, Print), the quick-access row (Select, Hand) and the status bar.
ALWAYS_AVAILABLE = "Always available"


def _mk_action(mw, icon_name, text, slot=None, shortcut=None, checkable=False,
               role="text", tool=None, group=None, requires_document=True,
               keywords=""):
    """Create a themed QAction. Shortcut-bearing actions are registered on the
    window so the binding stays live regardless of which ribbon tab is shown.

    *keywords* are extra search terms for Find a tool (Ctrl+K): earlier names
    of a command and the technical terms people search for, so a plainer label
    never makes a command harder to find."""
    act = QAction(text.replace("&", "&&"), mw)
    act.setProperty("command_label", text)
    act.setProperty("keywords", keywords)
    description = TOOLS[tool][1] if tool in TOOLS else COMMANDS.get(text, text)
    act.setProperty("description", description)
    act.setProperty("icon_name", icon_name)
    act.setStatusTip(description)
    icons.themed(act.setIcon, icon_name, ICON_SIZE, role)
    if checkable:
        act.setCheckable(True)
    act.setProperty("requires_document", requires_document)
    if requires_document:
        mw._document_actions.append(act)
    if shortcut:
        seq = QKeySequence(shortcut)
        act.setShortcut(seq)
        act.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        mw.addAction(act)
        act.setToolTip(f"{text}  ({seq.toString()})\n{description}")
    else:
        act.setToolTip(f"{text}\n{description}")
    if tool is not None:
        act.setCheckable(True)
        act.setProperty("canvas_tool", True)
        act.triggered.connect(lambda _=False, t=tool: mw.set_tool(t))
        mw._tool_actions[tool] = act
        if group is not None:
            group.addAction(act)
    elif slot is not None:
        act.triggered.connect(lambda _=False, s=slot: s())
    if text in ("Save", "Undo", "Redo"):
        mw._quick_actions[text] = act
    return act


def set_shortcuts(mw, act: QAction, keys) -> None:
    """Bind *keys* to *act* window-wide and name them in its tooltip.

    An empty *keys* removes the binding (single-letter tool keys can be
    switched off in Settings)."""
    seqs = [QKeySequence(k) for k in keys]
    act.setShortcuts(seqs)
    act.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
    if act not in mw.actions():
        mw.addAction(act)
    label = act.property("command_label") or act.text()
    shown = f"  ({' or '.join(s.toString() for s in seqs)})" if seqs else ""
    tip = f"{label}{shown}\n{act.property('description') or ''}"
    path = act.property("command_path")
    act.setToolTip(f"{path}\n{tip}" if path and path != ALWAYS_AVAILABLE else tip)


#: Acrobat's single-key tool accelerators (Preferences ▸ General ▸ "Use
#: single-key accelerators"). N is BMO's earlier key for a sticky note.
TOOL_KEYS = (
    (Tool.SELECT, ("V",)), (Tool.HAND, ("H",)), (Tool.ZOOM, ("Z",)),
    (Tool.NOTE, ("S", "N")), (Tool.HIGHLIGHT, ("U",)), (Tool.PEN, ("D",)),
    (Tool.STAMP, ("K",)), (Tool.TEXTBOX, ("X",)),
)


def apply_tool_keys(mw, enabled: bool = True) -> None:
    """Turn the single-letter tool keys on or off."""
    for tool, keys in TOOL_KEYS:
        act = mw._tool_actions.get(tool)
        if act is not None:
            set_shortcuts(mw, act, keys if enabled else ())


def _btn(act, danger=False) -> QToolButton:
    """Labeled ribbon button (icon over text) driven by *act*."""
    b = QToolButton()
    b.setObjectName("RibbonBtn")
    b.setDefaultAction(act)
    b.setAccessibleName(act.property("command_label") or act.text())
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
    b.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if danger:
        b.setProperty("danger", True)
    return b


class RibbonMenuButton(QToolButton):
    """A vector chevron remains legible across themes and installed fonts."""
    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.ButtonText), 1.3))
        x, y = self.width()-9, self.height()/2
        painter.drawLine(QPointF(x-3, y-1), QPointF(x, y+2))
        painter.drawLine(QPointF(x, y+2), QPointF(x+3, y-1))


def _menu_btn(mw, icon_name, text, menu: QMenu, role="text") -> QToolButton:
    """Labeled ribbon button whose whole face opens *menu* (used for flyouts)."""
    b = RibbonMenuButton()
    b.setObjectName("RibbonBtn")
    b.setProperty("has_menu", True)
    b.setText(text.replace(" ▾", "").replace("&", "&&"))
    b.setAccessibleName(text.replace(" ▾", ""))
    b.setToolTip(f"{text.rstrip(' ▾')} — choose an option")
    icons.themed(b.setIcon, icon_name, ICON_SIZE, role)
    b.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
    b.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setMenu(menu)
    b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    return b


def _chrome_btn(mw, icon_name, tip, slot=None, shortcut=None, menu=None) -> QToolButton:
    """Compact icon-only button for the persistent right cluster."""
    b = QToolButton()
    b.setObjectName("RibbonChrome")
    icons.themed(b.setIcon, icon_name, CHROME_ICON, "muted")
    b.setIconSize(QSize(CHROME_ICON, CHROME_ICON))
    b.setToolTip(tip)
    b.setAccessibleName(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    if menu is not None:
        b.setMenu(menu)
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
    if slot is not None:
        b.clicked.connect(slot)
    if shortcut:
        act = QAction(b)
        seq = QKeySequence(shortcut)
        act.setShortcut(seq)
        act.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
        if slot is not None:
            act.triggered.connect(lambda _=False, s=slot: s())
        mw.addAction(act)
        b.setToolTip(f"{tip}  ({seq.toString()})")
    return b


def _page_input(mw) -> QSpinBox:
    """An always-visible, keyboard-friendly page jump control."""
    box = QSpinBox()
    box.setObjectName("RibbonReadout")
    box.setAccessibleName("Page number")
    # The Prev/Next buttons already step pages; hiding the spin arrows keeps
    # the readout clean and stops the ribbon row from growing wider.
    box.setButtonSymbols(QSpinBox.ButtonSymbols.NoButtons)
    box.setRange(1, 1)
    box.setValue(1)
    box.setMinimumWidth(86)
    box.setAlignment(Qt.AlignmentFlag.AlignCenter)
    box.setKeyboardTracking(False)
    box.setToolTip("Page number — type a page and press Enter")
    box.editingFinished.connect(mw.go_to_page_from_input)
    return box


def _zoom_input(mw) -> QComboBox:
    """Fit modes and common percentages without a separate navigation dialog."""
    box = QComboBox()
    box.setObjectName("RibbonReadout")
    box.setEditable(True)
    box.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
    for label in ("Fit width", "Fit page", "50%", "75%", "100%", "125%", "150%", "200%"):
        box.addItem(label)
    box.setCurrentText("100%")
    box.setMinimumWidth(118)
    box.setToolTip("Zoom — choose a preset or type a percentage and press Enter")
    box.activated.connect(lambda _=0: mw.set_zoom_from_input())
    if box.lineEdit() is not None:
        box.lineEdit().returnPressed.connect(mw.set_zoom_from_input)
    return box


def _vsep() -> QFrame:
    f = QFrame()
    f.setObjectName("RibbonSep")
    f.setFrameShape(QFrame.Shape.VLine)
    return f


def _fill_group_menu(menu: QMenu, buttons) -> None:
    """List the commands of *buttons* in *menu*, reusing their own actions."""
    menu.clear()
    for button in buttons:
        if button.isHidden():
            continue
        if button.defaultAction():
            menu.addAction(button.defaultAction())
        sub = button.menu()
        if sub:
            if not sub.title():
                sub.setTitle(button.text().replace("&&", "&"))
            menu.addMenu(sub)


class _RibbonCaption(QLabel):
    """A group name that never widens its group; a long name is elided."""

    def __init__(self, title: str) -> None:
        super().__init__()
        self.title = title
        self._blank = False
        self.setObjectName("RibbonCaption")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setToolTip(title)
        self._update_text()

    def set_blank(self, blank: bool) -> None:
        if blank != self._blank:
            self._blank = blank
            self._update_text()

    def set_title(self, title: str) -> None:
        """Show *title* (a short name under an icon-only fold); the tooltip keeps the full name."""
        if title != self.title:
            self.title = title
            self._update_text()

    def _update_text(self) -> None:
        if self._blank:
            self.setText("")
            return
        width = max(0, self.width() - 4)
        self.setText(self.fontMetrics().elidedText(self.title, Qt.TextElideMode.ElideRight, width)
                     if width else self.title)

    def sizeHint(self):
        hint = super().sizeHint()
        hint.setHeight(self.fontMetrics().height() + 2)
        return hint

    def minimumSizeHint(self):
        return QSize(0, self.sizeHint().height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._update_text()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self._update_text()


#: The word under a group that has shrunk to its icon. A bare icon with an
#: arrow tells nobody what is inside, so even the smallest fold keeps a name.
SHORT_TITLES = {
    "Open & create": "Open", "Change existing": "Edit", "Add new": "Add",
    "Mark up text": "Markup", "Add comments": "Comment", "Manage comments": "Manage",
    "Combine & split": "Combine", "Size & print layout": "Layout",
    "Numbering & watermarks": "Numbering", "Scanned pages": "Scans",
    "Optimize & automate": "Optimize", "Accessibility & standards": "Standards",
    "Form values": "Form data", "Build form": "Build form", "Before sharing": "Sharing",
    "Page display": "Display",
}


class RibbonGroup(QWidget):
    """A single-row command group that can fold into one dropdown.

    When a tab is wider than the window, :class:`RibbonPage` collapses groups
    from the right into a button named for the group (as Office and Foxit
    ribbons do), so every command stays one click away and nothing scrolls
    out of sight. Descriptions remain in tooltips.
    """

    def __init__(self, title: str, items, keep: int = 0) -> None:
        super().__init__()
        self.title = title
        self.short_title = SHORT_TITLES.get(title, title)
        #: Higher folds later when the window is narrow (see RibbonPage.fit).
        self.keep = keep
        self.setProperty("command_group", title)
        v = QVBoxLayout(self)
        v.setContentsMargins(2, 0, 2, 0)
        v.setSpacing(0)
        self.row = QWidget()
        row = QHBoxLayout(self.row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(3)
        self.buttons = []
        for it in items:
            if isinstance(it, QToolButton):
                it.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
                self.buttons.append(it)
            row.addWidget(it, 0, Qt.AlignmentFlag.AlignVCenter)
        v.addWidget(self.row, 1)
        # Built lazily, so command paths are tagged from the expanded buttons.
        self.collapsed_menu = QMenu(title, self)
        self.collapsed_menu.aboutToShow.connect(
            lambda: _fill_group_menu(self.collapsed_menu, self.buttons))
        self.collapsed_button = RibbonMenuButton()
        self.collapsed_button.setObjectName("RibbonBtn")
        self.collapsed_button.setProperty("has_menu", True)
        self.collapsed_button.setProperty("group_collapse", True)
        self.collapsed_button.setText(title.replace("&", "&&"))
        self.collapsed_button.setAccessibleName(title)
        self.collapsed_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.collapsed_button.setIconSize(QSize(ICON_SIZE, ICON_SIZE))
        self.collapsed_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.collapsed_button.setMenu(self.collapsed_menu)
        self.collapsed_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.collapsed_button.hide()
        v.addWidget(self.collapsed_button, 1, Qt.AlignmentFlag.AlignVCenter)
        # The group name under its buttons, as in Office and Foxit ribbons.
        # Shown in comfortable density; compact hides it for a shorter ribbon.
        self.caption = _RibbonCaption(title)
        v.addWidget(self.caption)
        self._caption_on = False
        self.caption.hide()
        # A folded group still shows when the active canvas tool is one of its
        # own (view and reading modes are always checked, so they don't count).
        for action in self._tool_actions():
            action.toggled.connect(lambda _=False: self._sync_active())

    def _tool_actions(self):
        actions = []
        for button in self.buttons:
            if button.defaultAction() is not None:
                actions.append(button.defaultAction())
            if button.menu() is not None:
                actions.extend(button.menu().actions())
        return [a for a in actions if a.property("canvas_tool")]

    def _sync_active(self) -> None:
        active = any(a.isChecked() for a in self._tool_actions())
        if bool(self.collapsed_button.property("active")) != active:
            self.collapsed_button.setProperty("active", active)
            self.collapsed_button.style().unpolish(self.collapsed_button)
            self.collapsed_button.style().polish(self.collapsed_button)

    def _names(self) -> list[str]:
        return [(b.defaultAction().property("command_label") if b.defaultAction()
                 else b.accessibleName()) or b.text() for b in self.buttons if not b.isHidden()]

    #: Display modes, from widest to narrowest.
    EXPANDED, FOLDED, FOLDED_ICON = 0, 1, 2

    def width_for(self, mode: int) -> int:
        m = self.layout().contentsMargins()
        if mode == self.EXPANDED:
            inner = self.row.sizeHint().width()
        else:
            self._refresh_collapsed_face()
            button = self.collapsed_button
            current = button.toolButtonStyle()
            button.setToolButtonStyle(self._style_for(mode))
            inner = button.sizeHint().width()
            button.setToolButtonStyle(current)
            if mode == self.FOLDED_ICON:
                inner = max(inner, self._icon_caption_width())
        return inner + m.left() + m.right()

    def _icon_caption_width(self) -> int:
        """Room for the short name under an icon-only fold (none in compact density)."""
        if not self._caption_on:
            return 0
        return self.caption.fontMetrics().horizontalAdvance(self.short_title) + 10

    @staticmethod
    def _style_for(mode: int):
        return (Qt.ToolButtonStyle.ToolButtonIconOnly if mode == RibbonGroup.FOLDED_ICON
                else Qt.ToolButtonStyle.ToolButtonTextBesideIcon)

    def _refresh_collapsed_face(self) -> None:
        first = next((b for b in self.buttons if not b.isHidden()), None)
        if first is not None:
            self.collapsed_button.setIcon(first.icon())
        self.collapsed_button.setToolTip(
            f"{self.title} — {', '.join(self._names())}")

    def mode(self) -> int:
        if not self.row.isHidden():
            return self.EXPANDED
        if self.collapsed_button.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly:
            return self.FOLDED_ICON
        return self.FOLDED

    def is_collapsed(self) -> bool:
        return self.row.isHidden()

    def set_mode(self, mode: int) -> None:
        if mode == self.mode():
            return
        folded = mode != self.EXPANDED
        if folded:
            self._refresh_collapsed_face()
            self.collapsed_button.setToolButtonStyle(self._style_for(mode))
            # The readability guard pins labeled buttons to their full width;
            # release it so an icon-only fold really shrinks.
            self.collapsed_button.setMinimumWidth(0)
        self.row.setVisible(not folded)
        self.collapsed_button.setVisible(folded)
        self._sync_caption()

    def set_caption_visible(self, on: bool) -> None:
        self._caption_on = bool(on)
        self._sync_caption()

    def caption_visible(self) -> bool:
        return self._caption_on

    def _sync_caption(self) -> None:
        # A labeled fold already carries the name on its dropdown, so the
        # caption is blank (its space keeps buttons on one line). An icon-only
        # fold shows its short name underneath instead.
        mode = self.mode()
        self.caption.setVisible(self._caption_on)
        if self._caption_on:
            # Size the caption for the new mode now, so the name is not elided
            # to the old (folded) width until the next layout pass.
            target = (self.row.sizeHint().width() if mode == self.EXPANDED
                      else max(self.collapsed_button.sizeHint().width(), self._icon_caption_width()))
            self.caption.resize(target, self.caption.height())
        self.caption.set_title(self.short_title if mode == self.FOLDED_ICON else self.title)
        self.caption.set_blank(mode == self.FOLDED)
        m = self.layout().contentsMargins()
        self.setMinimumWidth(self._icon_caption_width() + m.left() + m.right()
                             if mode == self.FOLDED_ICON and self._caption_on else 0)

    def set_collapsed(self, collapsed: bool) -> None:
        self.set_mode(self.FOLDED if collapsed else self.EXPANDED)


def _group(title: str, items, keep: int = 0) -> RibbonGroup:
    """A compact single-row command group; descriptions remain in tooltips.

    *keep* ranks how long the group stays expanded in a narrow window."""
    return RibbonGroup(title, items, keep)


class RibbonPage(QScrollArea):
    """One tab's command row, fitted to the window width.

    Narrowing proceeds in steps, stopping as soon as the row fits. Groups
    fold by importance tier (``keep``), least important first: each tier's
    groups become labeled dropdowns (from the right), then icon-only ones
    (name and commands stay in the tooltip), before any group of the next
    tier folds at all, so the everyday groups stay expanded longest. Icon-only
    dropdowns get their labels back wherever the room allows. The most
    important group, by default the first, folds last. The horizontal scroll
    bar remains only as a last resort for very narrow windows.
    """

    def __init__(self, groups) -> None:
        super().__init__()
        self.groups = list(groups)
        if self.groups and not any(g.keep for g in self.groups):
            self.groups[0].keep = 1   # the tab's main job, unless a tab says otherwise
        content = QWidget()
        content.setObjectName("RibbonPage")
        h = QHBoxLayout(content)
        h.setContentsMargins(2, 4, 8, 4)
        h.setSpacing(0)
        self.separators = []
        for i, g in enumerate(self.groups):
            if i:
                sep = _vsep()
                self.separators.append(sep)
                h.addWidget(sep)
            h.addWidget(g)
        h.addStretch(1)
        self.setObjectName("RibbonScroll")
        self.setWidget(content)
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self._fit_queued = False

    def schedule_fit(self) -> None:
        if not self._fit_queued:
            self._fit_queued = True
            QTimer.singleShot(0, self._run_fit)

    def _run_fit(self) -> None:
        self._fit_queued = False
        try:
            self.fit()
        except RuntimeError:
            pass  # A queued fit can outlive the closing window.

    def required_width(self, modes: list[int], widths: dict) -> int:
        m = self.widget().layout().contentsMargins()
        width = m.left() + m.right()
        width += sum(sep.sizeHint().width() for sep in self.separators)
        return width + sum(widths[i, mode] for i, mode in enumerate(modes))

    def fit(self, available: int | None = None) -> None:
        """Show as much of the tab as fits in *available* (default: the viewport)."""
        if available is None:
            available = self.viewport().width()
        if available <= 0:
            return
        n = len(self.groups)
        widths = {(i, mode): g.width_for(mode) for i, g in enumerate(self.groups)
                  for mode in (RibbonGroup.EXPANDED, RibbonGroup.FOLDED, RibbonGroup.FOLDED_ICON)}
        order = sorted(range(n), key=lambda i: (self.groups[i].keep, -i))
        # The single most important group is a tier of its own, folding last.
        tiers = [[i for i in order[:-1] if self.groups[i].keep == keep]
                 for keep in sorted({self.groups[i].keep for i in order[:-1]})] + [order[-1:]]
        steps = []
        for tier in tiers:
            steps += [(i, RibbonGroup.FOLDED) for i in tier]
            steps += [(i, RibbonGroup.FOLDED_ICON) for i in tier]
        modes = [RibbonGroup.EXPANDED] * n
        for i, mode in steps:
            if self.required_width(modes, widths) <= available:
                break
            modes[i] = mode
        # Labels back on icon-only dropdowns where they fit, important ones first.
        for i in reversed(order):
            if modes[i] == RibbonGroup.FOLDED_ICON:
                trial = modes[:i] + [RibbonGroup.FOLDED] + modes[i + 1:]
                if self.required_width(trial, widths) <= available:
                    modes = trial
        for g, mode in zip(self.groups, modes):
            g.set_mode(mode)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.schedule_fit()

    def showEvent(self, event):
        super().showEvent(event)
        self.schedule_fit()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange):
            self.schedule_fit()


def _page(groups) -> RibbonPage:
    """A horizontal row of *groups* that folds groups instead of clipping."""
    return RibbonPage(groups)


# --------------------------------------------------------------------------- #
#  Tab pages
#
#  Each tab answers one question ("I want to comment", "I want to fill a
#  form"), each group is a step in that job, and each command has one home.
#  Groups are ordered the way the job is usually done. A command may appear
#  in two tabs only as the very same action, never under a second name.
# --------------------------------------------------------------------------- #
def _always_available(act: QAction) -> QAction:
    act.setProperty("command_path", ALWAYS_AVAILABLE)
    return act


def _file_page(mw, tools: QActionGroup) -> QScrollArea:
    # The File tab (Foxit's name for these commands). "Home" is the title-bar
    # start screen, so the tab no longer shares that name.
    # Save, Print, Undo, Redo and Find have one persistent title-bar control
    # each, so they are not repeated as ribbon buttons.
    for icon_name, text, slot, shortcut in (
            ("save", "Save", mw.save, "Ctrl+S"),
            ("print", "Print", mw.print_document, "Ctrl+P"),
            ("undo", "Undo", mw.undo, "Ctrl+Z"),
            ("redo", "Redo", mw.redo, "Ctrl+Y"),
            ("search", "Find", mw.show_search, "Ctrl+F")):
        _always_available(_mk_action(mw, icon_name, text, slot, shortcut,
                                     keywords="search" if text == "Find" else ""))

    # --- Open (owns the Recent submenu) ---
    open_menu = QMenu(mw)
    open_menu.addAction(_mk_action(mw, "open", "Open…", mw.open_file_dialog, "Ctrl+O",
                                   requires_document=False))
    mw.recent_menu = open_menu.addMenu("Recent PDFs")
    open_menu.addAction(_mk_action(mw, "folder_search", "Search my PDF folders", mw.search_pdf_folders,
                                   requires_document=False))
    open_menu.addAction(_mk_action(mw, "url", "Open PDF from URL…", mw.open_url,
                                   requires_document=False, keywords="web link download"))
    # --- Create: simplest first, then combining several files ---
    create_menu = QMenu(mw)
    create_menu.addAction(_mk_action(mw, "document", "New blank PDF", mw.new_blank_document,
                                     requires_document=False))
    create_menu.addAction(_mk_action(mw, "image", "Create PDF from images…",
                                     mw.create_pdf_from_images, requires_document=False,
                                     keywords="pictures photos jpg png"))
    create_menu.addAction(_mk_action(mw, "office", "Create PDF from Office…",
                                     mw.import_docx, requires_document=False,
                                     keywords="word docx excel xlsx powerpoint pptx"))
    create_menu.addAction(_mk_action(mw, "scan", "Scan to PDF…", mw.scans.capture,
                                     requires_document=False,
                                     keywords="Scan one page scanner capture"))
    create_menu.addSeparator()
    # Acrobat's name for this is Combine Files; a packet also adds a contents page.
    create_menu.addAction(_mk_action(mw, "merge", "Combine files…",
                                     mw.merge_files_into_pdf, requires_document=False,
                                     keywords="Merge files into PDF merge join"))
    create_menu.addAction(_mk_action(mw, "packet", "Build a Packet", mw.build_packet,
                                     requires_document=False,
                                     keywords="combine with contents page binder bundle"))
    mw.create_pdf_menu = create_menu
    open_grp = _group("Open & create", [
        _menu_btn(mw, "open", "Open ▾", open_menu),
        _menu_btn(mw, "convert", "Create PDF", create_menu),
    ])
    document_grp = _group("Document", [
        _btn(_mk_action(mw, "save_as", "Save as", mw.save_as, "Ctrl+Shift+S")),
        _btn(_mk_action(mw, "info", "Properties", mw.show_properties, "Ctrl+D",
                        keywords="metadata title author document information")),
        _btn(_mk_action(mw, "attach", "Attachments", mw.manage_attachments,
                        keywords="embedded files")),
    ])

    mw.page_input = _page_input(mw)
    mw.zoom_input = _zoom_input(mw)
    mw.zoom_input.setAccessibleName("Zoom")
    go_to = _always_available(_mk_action(mw, "goto", "Go to page", mw.goto_page, "Ctrl+G",
                                         keywords="Go to jump page number"))
    set_shortcuts(mw, go_to, ("Ctrl+G", "Ctrl+Shift+N"))   # Ctrl+Shift+N in Acrobat

    copy_grp = _group("Copy", [
        _btn(_mk_action(mw, "copy_text", "Copy text", mw.copy_page_text, "Ctrl+C")),
        _btn(_mk_action(mw, "snapshot", "Copy area", tool=Tool.SNAPSHOT, group=tools,
                        keywords="snapshot screenshot picture")),
    ])
    app_grp = _group("App", [
        _btn(_mk_action(mw, "settings", "Settings", mw.show_settings,
                        requires_document=False, keywords="preferences options")),
    ])
    return _page([open_grp, document_grp, copy_grp, app_grp])


def _edit_page(mw, tools):
    return _page([_group("Change existing", [
        _btn(_mk_action(mw, "edit_text", "Edit text", tool=Tool.EDIT_TEXT, group=tools)),
        _btn(_mk_action(mw, "edit_image", "Edit image", tool=Tool.EDIT_IMAGE, group=tools)),
    ]), _group("Add new", [
        # Real page text, as Acrobat's Edit PDF ▸ Add Text; the text box comment
        # is Comment ▸ Add text box.
        _btn(_mk_action(mw, "add_text", "Add text", tool=Tool.ADD_TEXT, group=tools,
                        keywords="insert text type new page text")),
        _btn(_mk_action(mw, "image_add", "Add image", mw.insert_image,
                        keywords="Insert image picture logo")),
        _btn(_mk_action(mw, "link", "Add link", tool=Tool.LINK, group=tools,
                        keywords="hyperlink url")),
    ])])


def _annotate_page(mw, tools: QActionGroup) -> QScrollArea:
    # Acrobat's text edits and Foxit's extra markups, one click from the
    # everyday three.
    more_markup = QMenu(mw)
    more_markup.addAction(_mk_action(mw, "insert_text", "Insert text", tool=Tool.INSERT_TEXT,
                                     group=tools, keywords="caret add words text edit"))
    more_markup.addAction(_mk_action(mw, "replace_text", "Replace text", tool=Tool.REPLACE_TEXT,
                                     group=tools, keywords="text edit change words correction"))
    more_markup.addSeparator()
    more_markup.addAction(_mk_action(mw, "squiggly", "Squiggly underline", tool=Tool.SQUIGGLY,
                                     group=tools, keywords="wavy underline"))
    more_markup.addAction(_mk_action(mw, "area_highlight", "Area highlight",
                                     tool=Tool.AREA_HIGHLIGHT, group=tools,
                                     keywords="highlight region picture box"))
    markup_grp = _group("Mark up text", [
        _btn(_mk_action(mw, "highlight", "Highlight", tool=Tool.HIGHLIGHT, group=tools)),
        _btn(_mk_action(mw, "underline", "Underline", tool=Tool.UNDERLINE, group=tools)),
        _btn(_mk_action(mw, "strike", "Strikethrough", tool=Tool.STRIKE, group=tools,
                        keywords="Strike cross out")),
        _menu_btn(mw, "markup", "More markup ▾", more_markup),
    ], keep=2)
    add_grp = _group("Add comments", [
        _btn(_mk_action(mw, "note", "Sticky note", tool=Tool.NOTE, group=tools,
                        keywords="Note comment")),
        _btn(_mk_action(mw, "textbox", "Add text box", tool=Tool.TEXTBOX, group=tools,
                        keywords="typewriter free text comment")),
        _btn(_mk_action(mw, "stamp", "Stamp", tool=Tool.STAMP, group=tools,
                        keywords="approved draft dynamic sign here image custom")),
        _btn(_mk_action(mw, "attach", "Attach file", tool=Tool.ATTACH_FILE, group=tools,
                        keywords="paperclip embed file comment attachment")),
    ], keep=1)
    shapes_menu = QMenu(mw)
    shapes_menu.addAction(_mk_action(mw, "rectangle", "Rectangle", tool=Tool.RECT, group=tools))
    shapes_menu.addAction(_mk_action(mw, "circle", "Ellipse", tool=Tool.ELLIPSE, group=tools,
                                     keywords="circle oval"))
    shapes_menu.addAction(_mk_action(mw, "line", "Line", tool=Tool.LINE, group=tools))
    shapes_menu.addAction(_mk_action(mw, "arrow", "Arrow", tool=Tool.ARROW, group=tools))
    shapes_menu.addSeparator()
    # Acrobat's drawing markups: a text box with an arrow, and outlined areas.
    shapes_menu.addAction(_mk_action(mw, "callout", "Callout", tool=Tool.CALLOUT, group=tools,
                                     keywords="text box with arrow leader pointer"))
    shapes_menu.addAction(_mk_action(mw, "cloud", "Cloud", tool=Tool.CLOUD, group=tools,
                                     keywords="cloudy revision outline"))
    shapes_menu.addAction(_mk_action(mw, "polygon", "Polygon", tool=Tool.POLYGON, group=tools,
                                     keywords="closed shape corners"))
    shapes_menu.addAction(_mk_action(mw, "polyline", "Polyline", tool=Tool.POLYLINE, group=tools,
                                     keywords="connected lines open shape"))
    draw_grp = _group("Draw", [
        _btn(_mk_action(mw, "pen", "Draw", tool=Tool.PEN, group=tools,
                        keywords="Pen freehand ink")),
        _menu_btn(mw, "shapes", "Shapes ▾", shapes_menu),
    ])
    measure_grp = _group("Measure", [
        _btn(_mk_action(mw, "ruler", "Distance", tool=Tool.MEASURE, group=tools,
                        keywords="measure length ruler")),
        _btn(_mk_action(mw, "measure_area", "Area", tool=Tool.MEASURE_AREA, group=tools,
                        keywords="measure perimeter")),
    ])
    exchange_menu = QMenu(mw)
    exchange_menu.addAction(_mk_action(mw, "import", "Import comments (XFDF)…",
                                       mw.import_xfdf_file,
                                       keywords="Import annotations xfdf"))
    exchange_menu.addAction(_mk_action(mw, "export", "Export comments (XFDF)…",
                                       mw.export_xfdf_file,
                                       keywords="Export annotations xfdf"))
    exchange_menu.addSeparator()
    exchange_menu.addAction(_mk_action(mw, "summary", "Comment summary…",
                                       mw.export_comment_summary, keywords="report"))
    from app.ui.dialogs.shared_review_dialog import open_review
    manage_grp = _group("Manage comments", [
        _btn(_mk_action(mw, "comment", "Comment list", mw.show_review_list,
                        keywords="Review list annotations markups")),
        _btn(_mk_action(mw, "shared_review", "Shared review", lambda: open_review(mw),
                        keywords="collaborate shared folder sync send for review")),
        _menu_btn(mw, "extract", "Import & export ▾", exchange_menu),
        _btn(_mk_action(mw, "eraser", "Eraser", tool=Tool.ERASER, group=tools,
                        keywords="delete remove annotation"), danger=True),
        _btn(_mk_action(mw, "flatten", "Flatten comments", mw.flatten_annotations,
                        keywords="Flatten annotations burn in permanent")),
    ])
    return _page([markup_grp, add_grp, draw_grp, measure_grp, manage_grp])


def _pages_page(mw, tools: QActionGroup) -> QScrollArea:
    insert_menu = QMenu(mw)
    insert_menu.addAction(_mk_action(mw, "insert_pages", "Insert pages from PDF…", mw.merge_pdf,
                                     "Ctrl+Shift+I", keywords="Merge combine append another pdf"))
    insert_menu.addAction(_mk_action(mw, "plus", "Insert blank page", mw.insert_blank_page,
                                     keywords="add empty new page"))
    insert_menu.addSeparator()
    # In this menu, so Arrange (Organize, Rotate, Delete) stays expanded at 1440 px.
    insert_menu.addAction(_mk_action(mw, "replace_pages", "Replace pages…", mw.replace_pages,
                                     keywords="swap substitute pages from another pdf"))
    combine_grp = _group("Combine & split", [
        _menu_btn(mw, "merge", "Insert ▾", insert_menu),
        _btn(_mk_action(mw, "split", "Split", mw.split_document,
                        keywords="separate break apart")),
        _btn(_mk_action(mw, "extract", "Extract", mw.extract_pages,
                        keywords="save pages copy pages")),
    ])
    rotate_menu = QMenu(mw)
    rotate_menu.addAction(_mk_action(mw, "rotate_cw", "90° clockwise", mw.rotate_cw, "Ctrl+Shift+R",
                                     keywords="rotate right"))
    rotate_menu.addAction(_mk_action(mw, "rotate_ccw", "90° counter-clockwise", mw.rotate_ccw,
                                     keywords="rotate left anticlockwise"))
    rotate_menu.addAction(_mk_action(mw, "rotate_180", "180°", mw.rotate_180,
                                     keywords="rotate upside down"))
    arrange_grp = _group("Arrange", [
        _btn(_mk_action(mw, "thumbnails", "Organize pages", mw.organize_pages,
                        keywords="page grid thumbnails reorder move rearrange")),
        _menu_btn(mw, "rotate_cw", "Rotate ▾", rotate_menu),
        _btn(_mk_action(mw, "sort", "Reverse order", mw.reverse_pages,
                        keywords="Reverse page order backwards")),
        _btn(_mk_action(mw, "delete", "Delete pages…", mw.delete_pages, "Ctrl+Shift+D",
                        keywords="Delete page remove page"), danger=True),
    ])
    size_grp = _group("Size & print layout", [
        _btn(_mk_action(mw, "crop", "Crop", shortcut="Ctrl+Shift+T", tool=Tool.CROP, group=tools,
                        keywords="trim margins page size")),
        _btn(_mk_action(mw, "booklet", "Booklet", mw.impose_document,
                        keywords="imposition n-up 2-up 4-up print")),
    ])
    marks_grp = _group("Numbering & watermarks", [
        _btn(_mk_action(mw, "header_footer", "Header & footer", mw.add_header_footer,
                        keywords="page numbers")),
        _btn(_mk_action(mw, "bates", "Bates numbering", mw.add_bates,
                        keywords="legal numbering identifiers")),
        _btn(_mk_action(mw, "watermark", "Watermark", mw.add_watermark,
                        keywords="draft confidential background")),
    ])
    # Organize, Rotate and Delete stay in view longest; numbering folds first.
    combine_grp.keep, arrange_grp.keep = 1, 2
    return _page([combine_grp, arrange_grp, size_grp, marks_grp])


def _convert_page(mw) -> QScrollArea:
    # The same Create PDF menu as File, where Foxit users look for it.
    create_grp = _group("Create", [_menu_btn(mw, "convert", "Create PDF", mw.create_pdf_menu)])
    scan_grp = _group("Scanned pages", [
        _btn(_mk_action(mw, "ocr", "Recognize text (OCR)", mw.ocr_document,
                        keywords="ocr searchable scanned")),
        _btn(_mk_action(mw, "clean_scan", "Clean scans", mw.scans.cleanup,
                        keywords="deskew straighten despeckle")),
        _btn(_mk_action(mw, "ocr_fix", "Correct OCR text", mw.ocr.correct_searchable_text,
                        keywords="fix recognized words")),
    ])
    export_menu = QMenu(mw)
    export_menu.addAction(_mk_action(mw, "image", "Images…", mw.export_images,
                                     keywords="export png jpeg tiff svg pages as images"))
    export_menu.addAction(_mk_action(mw, "extract", "Embedded images…",
                                     mw.extract_embedded_images,
                                     keywords="export extract pictures"))
    export_menu.addAction(_mk_action(mw, "text", "Text…", mw.export_text,
                                     keywords="export txt plain text"))
    export_menu.addAction(_mk_action(mw, "markdown", "Markdown…", mw.export_markdown,
                                     keywords="export md"))
    export_menu.addSeparator()
    export_menu.addAction(_mk_action(mw, "archive", "Create image PDF/A-2b copy…", mw.standards.archive,
                                     keywords="archive pdfa long-term"))
    export_grp = _group("Export", [
        _btn(_mk_action(mw, "word", "Export to Word", mw.export_word,
                        keywords="docx editable")),
        _btn(_mk_action(mw, "table", "Export tables", mw.extract_tables,
                        keywords="excel xlsx csv spreadsheet")),
        _menu_btn(mw, "extract", "More formats ▾", export_menu),
    ])
    optimize_grp = _group("Optimize & automate", [
        _btn(_mk_action(mw, "compress", "Reduce file size", mw.compress,
                        keywords="compress optimize smaller")),
        _btn(_mk_action(mw, "batch", "Batch processing", mw.batch_process, requires_document=False,
                        keywords="many files automate recipe")),
    ])
    # Export to Word is the everyday reason to open this tab.
    create_grp.keep, export_grp.keep = 1, 2
    return _page([create_grp, scan_grp, export_grp, optimize_grp])


def _check_page(mw) -> QScrollArea:
    # "Review" means commenting to Acrobat users, so this tab is Check and
    # Shared review lives with the comments.
    compare_grp = _group("Compare", [
        _btn(_mk_action(mw, "compare", "Compare documents", mw.compare_documents,
                        keywords="diff versions changes compare files")),
    ])
    standards_grp = _group("Accessibility & standards", [
        _btn(_mk_action(mw, "preflight", "Preflight checks", mw.run_preflight,
                        keywords="problems print production")),
        _btn(_mk_action(mw, "tags", "Tags & reading order", mw.standards.tags,
                        keywords="accessibility alt text screen reader")),
        _btn(_mk_action(mw, "standards", "Validate standards", mw.standards.validate,
                        keywords="pdf/a pdf/ua verapdf conformance")),
    ])
    return _page([compare_grp, standards_grp])


def _forms_page(mw) -> QScrollArea:
    # The text box tool under a forms name: it shows as active while that tool is.
    type_on_form = _mk_action(mw, "textbox", "Type on form", lambda: mw.set_tool(Tool.TEXTBOX),
                              checkable=True, keywords="flat form text box typewriter")
    textbox = mw._tool_actions[Tool.TEXTBOX]
    textbox.toggled.connect(type_on_form.setChecked)
    type_on_form.triggered.connect(lambda _=False: type_on_form.setChecked(textbox.isChecked()))
    fill_grp = _group("Fill", [
        _btn(_mk_action(mw, "form_fill", "Fill form", mw.form_commands.fill)),
        _btn(_mk_action(mw, "profile", "Fill from my profile", mw.fill_from_profile,
                        keywords="autofill contact details")),
        _btn(type_on_form),
    ])
    export_menu = QMenu(mw)
    export_menu.addAction(_mk_action(mw, "data_export", "JSON…", lambda: mw.export_form_data("json"),
                                     keywords="export form data"))
    export_menu.addAction(_mk_action(mw, "data_export", "XML…", lambda: mw.export_form_data("xml"),
                                     keywords="export form data"))
    export_menu.addAction(_mk_action(mw, "data_export", "FDF…", lambda: mw.export_form_data("fdf"),
                                     keywords="export form data"))
    values_grp = _group("Form values", [
        _btn(_mk_action(mw, "import", "Import data", mw.import_form_data,
                        keywords="Import form data json xml fdf")),
        _menu_btn(mw, "extract", "Export data ▾", export_menu),
        _btn(_mk_action(mw, "reset", "Reset form", mw.reset_form,
                        keywords="Reset values clear form")),
        _btn(_mk_action(mw, "flatten", "Flatten form fields", mw.flatten_forms,
                        keywords="lock values permanent")),
    ])
    field_menu = QMenu(mw)
    field_menu.addAction(_mk_action(mw, "form_field", "Text field",
                                    lambda: mw.start_add_field("text")))
    field_menu.addAction(_mk_action(mw, "checkbox", "Checkbox",
                                    lambda: mw.start_add_field("checkbox")))
    field_menu.addAction(_mk_action(mw, "radio", "Radio group", lambda: mw.start_add_field("radio")))
    field_menu.addAction(_mk_action(mw, "dropdown", "Dropdown",
                                    lambda: mw.start_add_field("dropdown")))
    field_menu.addAction(_mk_action(mw, "signature_field", "Signature field",
                                    lambda: mw.start_add_field("signature")))
    build_grp = _group("Build form", [
        _btn(_mk_action(mw, "detect_fields", "Detect fields", mw.form_commands.detect,
                        keywords="find fields automatically")),
        _menu_btn(mw, "text", "Add field ▾", field_menu),
        _btn(_mk_action(mw, "field_list", "Field list", mw.show_forms_workspace,
                        keywords="Fields form fields inspector")),
        _btn(_mk_action(mw, "rules", "Field rules", mw.form_commands.configure,
                        keywords="required validation calculation")),
        _btn(_mk_action(mw, "tab_order", "Tab order", mw.form_commands.tab_order)),
    ])
    sign_grp = _group("Signatures", [
        _btn(_mk_action(mw, "sign", "Place signature", mw.sign_document,
                        keywords="sign draw signature")),
        # Beside Place signature, as in Acrobat's Fill & Sign.
        _btn(_mk_action(mw, "initials", "Add initials", mw.add_initials,
                        keywords="initial initials sign each page")),
        _btn(_mk_action(mw, "certificate", "Sign with certificate", mw.sign_with_certificate,
                        keywords="digital signature digital id pfx")),
        _btn(_mk_action(mw, "sign_check", "Validate signatures", mw.validate_signatures,
                        keywords="verify signature trust")),
    ])
    # Fill and sign first, as in Acrobat's Fill & Sign; form values and building
    # forms are rarer and fold first when the window is narrow.
    fill_grp.keep, sign_grp.keep = 2, 1
    return _page([fill_grp, sign_grp, values_grp, build_grp])


def _protect_page(mw, tools: QActionGroup) -> QScrollArea:
    # In the order a redaction is done: mark or find, then apply.
    redact_grp = _group("Redact", [
        _btn(_mk_action(mw, "redact", "Mark redactions", tool=Tool.REDACT, group=tools,
                        keywords="black out hide"), danger=True),
        _btn(_mk_action(mw, "search_redact", "Search & redact", mw.search_and_redact,
                        keywords="find and redact")),
        _btn(_mk_action(mw, "find_sensitive", "Find sensitive", mw.scan_for_sensitive_data,
                        keywords="personal data email phone ssn")),
        _btn(_mk_action(mw, "apply_redact", "Apply redactions", mw.apply_redactions,
                        keywords="remove permanently")),
    ])
    share_grp = _group("Before sharing", [
        _btn(_mk_action(mw, "inspect", "Check before sharing", mw.check_before_sharing,
                        requires_document=False, keywords="inspect leaks hidden")),
        _btn(_mk_action(mw, "sanitize", "Sanitize document", mw.sanitize_document,
                        keywords="remove metadata scripts clean")),
    ])
    password_grp = _group("Passwords", [
        _btn(_mk_action(mw, "lock", "Add password", mw.encrypt_document,
                        keywords="Encrypt encryption protect permissions")),
        _btn(_mk_action(mw, "unlock", "Remove password", mw.remove_encryption,
                        keywords="Remove password protection decrypt")),
        _btn(_mk_action(mw, "unlock", "Unlock restrictions…", mw.unlock_restrictions,
                        keywords="owner password permissions")),
    ])
    # Expert tools with no Acrobat or Foxit counterpart share one dropdown, so
    # the passwords stay in view.
    integrity_menu = QMenu(mw)
    integrity_menu.addAction(_mk_action(mw, "fingerprint", "Record document hash", mw.lock_integrity,
                                        keywords="fingerprint baseline sha-256 integrity"))
    integrity_menu.addAction(_mk_action(mw, "verify", "Verify document hash", mw.verify_integrity,
                                        keywords="fingerprint tamper check sha-256 integrity"))
    integrity_menu.addSeparator()
    integrity_menu.addAction(_mk_action(mw, "audit_log", "Audit log", mw.show_audit_log,
                                        keywords="history activity"))
    integ_grp = _group("Integrity", [
        _menu_btn(mw, "fingerprint", "Hash & audit log ▾", integrity_menu),
    ])
    return _page([redact_grp, share_grp, password_grp, integ_grp])


def _view_page(mw, tools) -> QScrollArea:
    # The same actions as the keyboard shortcuts and the status-bar controls.
    # Ctrl+0 / Ctrl+1 / Ctrl+2 are Fit page / Actual size / Fit width, as in Acrobat.
    zoom_grp = _group("Zoom", [
        _btn(_mk_action(mw, "zoom_out", "Zoom out", mw.zoom_out, "Ctrl+-")),
        _btn(_mk_action(mw, "zoom_in", "Zoom in", mw.zoom_in, "Ctrl+=")),
        _btn(_mk_action(mw, "zoom_area", "Zoom area", tool=Tool.ZOOM, group=tools,
                        keywords="marquee magnify")),
        _btn(_mk_action(mw, "actual_size", "Actual size", mw.actual_size, "Ctrl+1",
                        keywords="100% real size one to one")),
        _btn(_mk_action(mw, "fit_page", "Fit page", mw.fit_page, "Ctrl+0")),
        _btn(_mk_action(mw, "fit_width", "Fit width", mw.fit_width, "Ctrl+2")),
    ])

    view_group = QActionGroup(mw)
    view_group.setExclusive(True)
    mw._view_actions = {}
    layout_items = []
    for label, mode, icon_name in (("Single", "single", "single_page"),
                                   ("Continuous", "continuous", "continuous"),
                                   ("Two-page", "two_page", "two_page")):
        act = _mk_action(mw, icon_name, label, lambda x=mode: mw.set_view_mode(x),
                         checkable=True, keywords="page layout view mode scroll")
        view_group.addAction(act)
        mw._view_actions[mode] = act
        layout_items.append(_btn(act))
    # Display only, as Acrobat's View ▸ Rotate View; Pages ▸ Rotate changes the file.
    rotate_view_menu = QMenu(mw)
    view_cw = _mk_action(mw, "rotate_cw", "Rotate view clockwise", mw.rotate_view_cw,
                         keywords="turn display sideways scan")
    set_shortcuts(mw, view_cw, ("Ctrl+Shift++", "Ctrl+Shift+="))
    view_ccw = _mk_action(mw, "rotate_ccw", "Rotate view counter-clockwise", mw.rotate_view_ccw,
                          keywords="turn display sideways scan anticlockwise")
    set_shortcuts(mw, view_ccw, ("Ctrl+Shift+-", "Ctrl+Shift+_"))
    rotate_view_menu.addAction(view_cw)
    rotate_view_menu.addAction(view_ccw)
    layout_items.append(_menu_btn(mw, "rotate_view", "Rotate view ▾", rotate_view_menu))
    layout_grp = _group("Page display", layout_items)

    read_group = QActionGroup(mw)
    read_group.setExclusive(True)
    mw._reading_actions = {}
    read_menu = QMenu(mw)
    for label, mode in (("Normal", "normal"), ("Night", "night"),
                        ("Sepia", "sepia"), ("High contrast", "contrast")):
        act = QAction(label, mw)
        act.setProperty("command_label", label)
        act.setProperty("keywords", "reading colors mode dark")
        act.setProperty("description", COMMANDS[label])
        act.setStatusTip(COMMANDS[label])
        act.setToolTip(f"{label}\n{COMMANDS[label]}")
        act.setProperty("requires_document", True)
        mw._document_actions.append(act)
        act.setCheckable(True)
        act.triggered.connect(lambda _=False, x=mode: mw.set_reading_mode(x))
        read_group.addAction(act)
        mw._reading_actions[mode] = act
        read_menu.addAction(act)
    mw._reading_actions["normal"].setChecked(True)

    # Read aloud (with speed/voice flyout).
    speech_menu = QMenu("Speech options", mw)

    def _rebuild_speech_menu() -> None:
        speech_menu.clear()
        speed = speech_menu.addMenu("Speed")
        current = mw.read_aloud.current_rate()
        for label, rate in (("Slower", -0.3), ("Normal", 0.0), ("Faster", 0.3)):
            act = speed.addAction(label)
            act.setCheckable(True)
            act.setChecked(abs(current - rate) < 0.01)
            act.triggered.connect(lambda _=False, r=rate: mw.read_aloud.set_rate(r))
        voices = mw.read_aloud.voices()
        if voices:
            voice_menu = speech_menu.addMenu("Voice")
            for name in voices[:12]:
                act = voice_menu.addAction(name)
                act.triggered.connect(
                    lambda _=False, n=name: mw.read_aloud.set_voice(n))

    speech_menu.aboutToShow.connect(_rebuild_speech_menu)
    speak_btn = _btn(_mk_action(mw, "speaker", "Read aloud", mw.toggle_read_aloud,
                                keywords="speech text to speech voice"))
    speak_btn.setMenu(speech_menu)
    speak_btn.setPopupMode(QToolButton.ToolButtonPopupMode.MenuButtonPopup)
    focus = _mk_action(mw, "focus", "Focus", mw.toggle_focus_reading, "Ctrl+H",
                       keywords="distraction free hide toolbars read mode")
    reading_grp = _group("Reading", [
        _menu_btn(mw, "sun", "Reading colors ▾", read_menu),
        speak_btn,
        _btn(focus),   # Ctrl+H is Acrobat's Read mode
    ])

    present = _mk_action(mw, "present", "Present", mw.toggle_presentation, "F5",
                         keywords="slideshow presentation full screen mode")
    set_shortcuts(mw, present, ("F5", "Ctrl+L"))   # Ctrl+L is Acrobat's Full Screen Mode
    present_grp = _group("Present", [
        _btn(present),
        _btn(_mk_action(mw, "fullscreen", "Full screen", mw.toggle_fullscreen, "F11",
                        requires_document=False)),
    ])

    mw.ribbon_density_action = _mk_action(
        mw, "compact", "Compact ribbon", mw.toggle_ribbon_density, checkable=True,
        requires_document=False, keywords="density smaller toolbar")
    window_grp = _group("Window", [
        _btn(_mk_action(mw, "second_view", "Second view", mw.open_second_view,
                        keywords="split view side by side")),
        _btn(_mk_action(mw, "sidebar", "Sidebar", mw.toggle_sidebar, "F4",
                        keywords="thumbnails panel toggle")),
        _btn(mw.ribbon_density_action),
    ])

    # Zoom is also in the status bar, so page display stays in view longer.
    zoom_grp.keep, layout_grp.keep = 1, 2
    return _page([zoom_grp, layout_grp, reading_grp, present_grp, window_grp])


# --------------------------------------------------------------------------- #
#  Assembly
# --------------------------------------------------------------------------- #
class RibbonTabButton(QToolButton):
    """Arrow-key navigation that also reveals tabs in narrow windows."""
    def keyPressEvent(self, event):
        buttons = self.group().buttons()
        keys = (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Home, Qt.Key.Key_End)
        if event.key() in keys:
            index = buttons.index(self)
            index = (index + (-1 if event.key() == Qt.Key.Key_Left else 1)) % len(buttons)
            if event.key() == Qt.Key.Key_Home: index = 0
            if event.key() == Qt.Key.Key_End: index = len(buttons)-1
            buttons[index].click(); buttons[index].setFocus()
            event.accept()
            return
        super().keyPressEvent(event)


def _tag_commands(page, tab):
    def mark(action, path):
        if action.menu():
            for child in action.menu().actions():
                mark(child, path + " > " + action.text().replace("&&", "&").rstrip(" ▾…"))
        elif not action.isSeparator() and not action.property("command_path"):
            action.setProperty("command_path", path)
            action.setToolTip(path + "\n" + action.toolTip())
    for group in page.findChildren(QWidget):
        title = group.property("command_group")
        if not title:
            continue
        for button in group.findChildren(QToolButton):
            path = tab + " > " + title
            if button.defaultAction(): mark(button.defaultAction(), path)
            elif button.menu():
                for action in button.menu().actions(): mark(action, path + " > " + button.text().replace("&&", "&").rstrip(" ▾"))


def build_ribbon(mw) -> QFrame:
    mw._tool_actions = {}
    mw._quick_actions = {}
    mw._document_actions = []
    # {name: (stack index, tab button)} — lets the window activate a tab
    # programmatically (e.g. Home when a document opens).
    mw.ribbon_tabs = {}
    tools = QActionGroup(mw)
    tools.setExclusive(True)
    _mk_action(mw, "cursor", "Select", tool=Tool.SELECT, group=tools)
    _mk_action(mw, "hand", "Hand", tool=Tool.HAND, group=tools)

    ribbon = QFrame()
    ribbon.setObjectName("Ribbon")
    outer = QVBoxLayout(ribbon)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)

    stack = QStackedWidget()
    stack.setFixedHeight(60)
    mw.ribbon_stack = stack

    strip = QWidget()
    strip.setObjectName("RibbonTabs")
    sl = QHBoxLayout(strip)
    sl.setContentsMargins(8, 4, 8, 0)
    sl.setSpacing(2)
    tab_group = QButtonGroup(mw)
    tab_group.setExclusive(True)

    def add_tab(name: str, page: QWidget) -> QToolButton:
        _tag_commands(page, name)
        idx = stack.addWidget(page)
        b = RibbonTabButton()
        b.setObjectName("RibbonTab")
        b.setText(name.replace("&", "&&"))
        b.setAccessibleName(name)
        b.setToolTip(TABS[name])
        b.setAccessibleDescription(TABS[name])
        b.setCheckable(True)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _=False, i=idx: stack.setCurrentIndex(i))
        b.clicked.connect(lambda: mw.ribbon_tab_scroll.ensureWidgetVisible(b))
        tab_group.addButton(b)
        sl.addWidget(b)
        mw.ribbon_tabs[name] = (idx, b)
        return b

    first_tab = add_tab("File", _file_page(mw, tools))
    add_tab("Edit PDF", _edit_page(mw, tools))
    add_tab("Comment", _annotate_page(mw, tools))
    add_tab("Pages", _pages_page(mw, tools))
    add_tab("Convert", _convert_page(mw))
    add_tab("Forms & Sign", _forms_page(mw))
    add_tab("Protect", _protect_page(mw, tools))
    add_tab("Check", _check_page(mw))
    add_tab("View", _view_page(mw, tools))
    # Earlier tab names, kept for scripts and saved references.
    mw.ribbon_tabs["Home"] = mw.ribbon_tabs["File"]
    mw.ribbon_tabs["Review"] = mw.ribbon_tabs["Check"]
    mw.ribbon_tabs["Annotate"] = mw.ribbon_tabs["Comment"]
    mw.ribbon_tabs["Organize"] = mw.ribbon_tabs["Pages"]
    mw.ribbon_tabs["Convert / OCR"] = mw.ribbon_tabs["Convert"]
    mw.ribbon_tabs["Forms"] = mw.ribbon_tabs["Forms & Sign"]

    sl.addStretch(1)
    header = QWidget()
    header_row = QHBoxLayout(header)
    header_row.setContentsMargins(0, 0, 8, 0)
    header_row.setSpacing(2)
    tab_scroll = QScrollArea()
    mw.ribbon_tab_scroll = tab_scroll
    tab_scroll.setWidget(strip)
    tab_scroll.setWidgetResizable(True)
    tab_scroll.setFrameShape(QFrame.Shape.NoFrame)
    tab_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    tab_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    for direction, icon_name in ((-1, "prev"), (1, "next")):
        button = _chrome_btn(mw, icon_name, "More tool tabs")
        button.clicked.connect(lambda _=False, d=direction: tab_scroll.horizontalScrollBar().setValue(tab_scroll.horizontalScrollBar().value()+d*180))
        header_row.addWidget(button)
        tab_scroll.horizontalScrollBar().rangeChanged.connect(lambda lo, hi, b=button: b.setVisible(hi>lo))
        button.hide()
        if direction == -1: header_row.addWidget(tab_scroll, 1)
    # Chrome stays outside the scrolling tabs and is always reachable.
    sl = header_row

    # --- persistent controls (navigation rail and status bar) ---
    # F4 and F11 belong to View > Window > Sidebar and View > Present > Full
    # screen, which also makes both findable with Find a tool.
    mw.sidebar_toggle_button = _chrome_btn(
        mw, "sidebar", "Toggle sidebar  (F4)", mw.toggle_sidebar)
    mw.fullscreen_button = _chrome_btn(mw, "fullscreen", "Full screen  (F11)", mw.toggle_fullscreen)

    mw.theme_button = QToolButton()
    mw.theme_button.setObjectName("RibbonChrome")
    mw.theme_button.setIcon(icons.icon("moon", CHROME_ICON, "muted"))
    mw.theme_button.setIconSize(QSize(CHROME_ICON, CHROME_ICON))
    mw.theme_button.setToolTip("Toggle light / dark")
    mw.theme_button.setAccessibleName("Toggle light or dark theme")
    mw.theme_button.setCursor(Qt.CursorShape.PointingHandCursor)
    mw.theme_button.clicked.connect(mw.toggle_theme)

    # Help: learning BMO, then this computer's setup, then about/privacy.
    help_menu = QMenu(mw)
    mw.help_menu = help_menu
    for section in (
            (("info", "Welcome tour", mw.show_welcome_tour, "tutorial introduction"),
             ("outline", "Keyboard shortcuts", mw.show_shortcuts, "keys hotkeys")),
            (("update", "Check for updates…", mw.check_for_updates_now, "new version"),
             ("settings", "Set as default PDF reader…", mw.set_as_default_pdf, "file association open with"),
             ("info", "Support diagnostics…", mw.show_support_diagnostics, "troubleshoot logs")),
            (("lock", "Privacy policy", mw.show_privacy_policy, ""),
             ("info", "About BMO", mw.show_about, "version license"))):
        if help_menu.actions():
            help_menu.addSeparator()
        for icon_name, text, slot, keywords in section:
            act = _mk_action(mw, icon_name, text, slot, requires_document=False,
                             keywords=keywords)
            act.setProperty("command_path", "Help")
            help_menu.addAction(act)
    mw.help_button = _chrome_btn(mw, "help", "Help", menu=help_menu)
    commands = _chrome_btn(mw, "search", "Find a tool (Ctrl+K)", mw.show_command_palette)
    commands.setObjectName("ToolSearch")
    commands.setText("Find a tool   Ctrl K")
    commands.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
    header_row.addWidget(commands)

    tab_scroll.setFixedHeight(46)
    outer.addWidget(header)
    quick = QWidget()
    quick.setObjectName("QuickAccess")
    quick_row = QHBoxLayout(quick)
    quick_row.setContentsMargins(12, 0, 0, 0)
    quick_row.setSpacing(3)
    for tool in (Tool.SELECT, Tool.HAND):
        button = _btn(mw._tool_actions[tool])
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        quick_row.addWidget(button)
        mw._tool_actions[tool].setProperty("command_path", "Always available")
    quick_row.addWidget(_vsep())
    mw.active_tool_label = QLabel("Active: Select")
    mw.active_tool_label.setObjectName("ActiveTool")
    mw.active_tool_label.setToolTip(TOOLS[Tool.SELECT][1])
    mw.active_tool_label.hide()
    quick_row.addWidget(stack, 1)
    overflow = QMenu(mw)
    def fill_overflow():
        overflow.clear()
        for group in stack.currentWidget().findChildren(QWidget):
            name = group.property("command_group")
            if not name:
                continue
            section = overflow.addMenu(name)
            # Every command of the tab, whether its group is folded or not.
            _fill_group_menu(section, getattr(group, "buttons", []))
    overflow.aboutToShow.connect(fill_overflow)
    more = _chrome_btn(mw, "more", "More tools in this tab", menu=overflow)
    quick_row.addWidget(more)
    mw.quick_access_scroll = quick
    outer.addWidget(quick)
    def fit_navigation():
        try:
            tab_scroll.setFixedHeight(max(42, strip.sizeHint().height()))
            mw._apply_ribbon_density()
        except RuntimeError:
            pass  # A queued layout pass can outlive the closing window.
    class NavigationSizer(QWidget):
        def eventFilter(self, watched, event):
            if event.type() in (QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.Show):
                QTimer.singleShot(0, fit_navigation)
            return False
    mw._navigation_sizer = NavigationSizer(ribbon)
    mw._navigation_sizer.hide()
    strip.installEventFilter(mw._navigation_sizer)
    quick.installEventFilter(mw._navigation_sizer)
    QTimer.singleShot(0, fit_navigation)

    # Orphan shortcuts the old File menu provided but that have no ribbon button.
    _hidden_shortcut(mw, "Ctrl+W", mw.close_current_tab)
    _hidden_shortcut(mw, "Ctrl+Q", mw.close)

    first_tab.setChecked(True)
    stack.setCurrentIndex(0)
    mw._tool_actions[Tool.SELECT].setChecked(True)
    return ribbon


def _hidden_shortcut(mw, shortcut: str, slot) -> None:
    act = QAction(mw)
    act.setShortcut(QKeySequence(shortcut))
    act.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
    act.triggered.connect(lambda _=False, s=slot: s())
    mw.addAction(act)
