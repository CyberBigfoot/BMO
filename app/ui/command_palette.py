"""Ctrl+K command palette — fuzzy search across every action in the app."""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QSize, Qt, QTimer
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QToolButton,
    QVBoxLayout,
)

from app.ui import icons

MAX_RESULTS = 40


def _score(query: str, label: str) -> float | None:
    """Lower is better. ``None`` = no match.

    The typed text appearing as one phrase always ranks above a scattered
    match ("xfdf" finds the XFDF commands before "teXt FielD"), and an
    earlier phrase ranks above a later one. Otherwise the letters must appear
    in order, with fewer gaps ranking higher."""
    q, s = query.lower(), label.lower()
    if not q:
        return float(len(s)) * 0.01
    phrase = s.find(q)
    if phrase >= 0:
        return phrase * 0.001 + len(s) * 0.0001
    pos = 0
    gaps = 0.0
    for ch in q:
        i = s.find(ch, pos)
        if i < 0:
            return None
        gaps += i - pos
        pos = i + 1
    return 1 + gaps + len(s) * 0.01


def collect_actions(window) -> list[tuple[str, str, QAction]]:
    """Every BMO command in the window, deduplicated.

    Only actions that carry a ``command_label`` are commands. Unlabeled
    actions (sort orders, panel menus, placeholders such as "(none)") make
    sense only beside the control that shows them, so they are left out."""
    seen: set[tuple[str, str]] = set()
    out: list[tuple[str, str, QAction]] = []
    for act in window.findChildren(QAction):
        label = str(act.property("command_label") or "").strip().rstrip("…").strip()
        if not label or act.isSeparator() or act.menu() is not None:
            continue
        shortcut = act.shortcut().toString(QKeySequence.SequenceFormat.NativeText)
        key = (label.lower(), shortcut)
        if key in seen:
            continue
        seen.add(key)
        out.append((label, shortcut, act))
    out.sort(key=lambda t: t[0].lower())
    return out


class CommandPalette(QDialog):
    """Find a tool (Ctrl+K). A frameless popup, so it carries its own title,
    a close button and a line naming the keys, and it closes when you click
    anywhere else, as a menu does."""

    def __init__(self, window) -> None:
        super().__init__(window)
        self.setObjectName("CommandPalette")
        self.setWindowTitle("Find a tool")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setModal(True)
        self.setMinimumWidth(520)
        self._window = window
        self._actions = collect_actions(window)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)
        header = QHBoxLayout()
        self.title = QLabel("Find a tool")
        self.title.setObjectName("PaletteTitle")
        header.addWidget(self.title)
        header.addStretch(1)
        self.close_button = QToolButton()
        self.close_button.setObjectName("PaletteClose")
        self.close_button.setAutoRaise(True)
        self.close_button.setToolTip("Close (Esc)")
        self.close_button.setAccessibleName("Close Find a tool")
        self.close_button.setIconSize(QSize(14, 14))
        self.close_button.setCursor(Qt.CursorShape.PointingHandCursor)
        icons.themed(self.close_button.setIcon, "close", 14)
        self.close_button.clicked.connect(self.reject)
        header.addWidget(self.close_button)
        lay.addLayout(header)
        self.input = QLineEdit()
        self.input.setPlaceholderText("What do you want to do?  (e.g. redact, page numbers, sign)")
        self.input.setClearButtonEnabled(True)
        self.input.textChanged.connect(self._refilter)
        self.list = QListWidget()
        self.list.setUniformItemSizes(True)
        self.list.itemActivated.connect(self._run_item)
        self.hint = QLabel("↑ ↓ to choose  ·  Enter to use  ·  Esc to close")
        self.hint.setObjectName("Muted")
        lay.addWidget(self.input)
        lay.addWidget(self.list, 1)
        lay.addWidget(self.hint)
        self.resize(520, 380)
        self._refilter("")

    def _resize_to_results(self) -> None:
        """Shrink-wrap the popup to its result count (no dead space)."""
        rows = max(1, min(self.list.count(), 12))
        row_h = self.list.sizeHintForRow(0)
        if row_h <= 0:
            row_h = 24
        chrome = (self.close_button.sizeHint().height() + self.hint.sizeHint().height()
                  + self.input.sizeHint().height() + 46)
        self.setFixedHeight(chrome + rows * row_h)

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        # Like a menu: clicking anywhere outside the popup closes it. Checked a
        # moment later, so a dialog the chosen tool opens doesn't count.
        if event.type() == QEvent.Type.ActivationChange and not self.isActiveWindow() \
                and self.isVisible():
            QTimer.singleShot(0, self._close_if_left)

    def _close_if_left(self) -> None:
        if self.isVisible() and not self.isActiveWindow() \
                and QApplication.activeModalWidget() in (None, self):
            self.reject()

    # ---------------------------------------------------------- behaviour
    def _refilter(self, text: str) -> None:
        ranked = []
        if not text.strip():
            # Nothing typed yet: list every command alphabetically.
            ranked = [(0.0, label, shortcut, act) for label, shortcut, act in self._actions]
        for label, shortcut, act in self._actions if text.strip() else ():
            path = act.property("command_path") or ""
            description = act.property("description") or ""
            # A match in the command's name ranks first, then one in its
            # keywords (earlier names and technical terms such as "Encrypt" or
            # "XFDF", so a renamed command is still found), then one in its
            # location or description.
            keywords = str(act.property("keywords") or "")
            scores = [score + extra for extra, haystack in (
                          (0.0, label), (0.05, keywords),
                          (0.1, label + " " + path + " " + description))
                      if haystack and (score := _score(text, haystack)) is not None]
            if scores:
                ranked.append((min(scores), label, shortcut, act))
        ranked.sort(key=lambda t: (t[0], t[1].lower()))
        self.list.clear()
        for _score_, label, shortcut, act in ranked[:MAX_RESULTS]:
            display = f"{label}      {shortcut}" if shortcut else label
            path = act.property("command_path")
            if path:
                display += "\n" + path
            item = QListWidgetItem(display)
            item.setToolTip(act.toolTip())
            if not act.isEnabled():
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                item.setToolTip("Open a PDF to use this command.\n" + act.toolTip())
            item.setData(Qt.ItemDataRole.UserRole, act)
            self.list.addItem(item)
        if self.list.count():
            self.list.setCurrentRow(0)
        self._resize_to_results()

    def _run_item(self, item: QListWidgetItem) -> None:
        act = item.data(Qt.ItemDataRole.UserRole)
        self.accept()
        if isinstance(act, QAction) and act.isEnabled():
            path = act.property("command_path") or ""
            if path:
                self._window.select_ribbon_tab(path.split(" > ")[0])
            act.trigger()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key in (Qt.Key.Key_Down, Qt.Key.Key_Up, Qt.Key.Key_PageDown,
                   Qt.Key.Key_PageUp):
            self.list.keyPressEvent(event)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            item = self.list.currentItem()
            if item is not None:
                self._run_item(item)
            return
        super().keyPressEvent(event)

    @staticmethod
    def popup(window) -> None:
        dlg = CommandPalette(window)
        # Centre over the window, near the top (Spotlight-style).
        geo = window.geometry()
        dlg.move(geo.center().x() - dlg.width() // 2, geo.top() + 120)
        dlg.input.setFocus()
        dlg.exec()
