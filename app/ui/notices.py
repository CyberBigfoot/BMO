"""Suggestions shown where someone is looking, without interrupting them."""
from __future__ import annotations

from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton, QVBoxLayout

from app.ui import icons


def _buttons(layout, actions, close):
    made = []
    for number, (label, callback) in enumerate(actions):
        button = QPushButton(label)
        button.setObjectName("Primary" if number == 0 else "NoticeAction")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(lambda _=False, run=callback: (close(), run()))
        layout.addWidget(button)
        made.append(button)
    return made


class NoticeBar(QFrame):
    """A slim message above the page with the action that would help."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("NoticeBar")
        self._row = QHBoxLayout(self)
        self._row.setContentsMargins(14, 7, 8, 7)
        self._row.setSpacing(10)
        self.icon = QLabel()
        self.label = QLabel()
        self.label.setObjectName("NoticeText")
        self.label.setWordWrap(True)
        self.label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self._row.addWidget(self.icon)
        self._row.addWidget(self.label, 1)
        self._buttons = []
        self.close_button = QToolButton()
        icons.themed(self.close_button.setIcon, "close", 14, "muted")
        self.close_button.setToolTip("Dismiss")
        self.close_button.setAccessibleName("Dismiss message")
        self.close_button.setAutoRaise(True)
        self.close_button.clicked.connect(self._dismiss)
        self._row.addWidget(self.close_button)
        self.kind = ""
        self._on_dismiss = None
        self.hide()

    def show_notice(self, text, actions=(), *, kind="info", icon="info", on_dismiss=None):
        self.kind, self._on_dismiss = kind, on_dismiss
        for button in self._buttons:
            self._row.removeWidget(button)
            button.deleteLater()
        self.label.setText(text)
        self.icon.setPixmap(icons.pixmap(icon, 18, "accent"))
        holder = QHBoxLayout()
        self._buttons = _buttons(holder, actions, self.hide)
        for number, button in enumerate(self._buttons):
            self._row.insertWidget(2 + number, button)
        self.setAccessibleName(text)
        self.show()

    def buttons(self):
        return list(self._buttons)

    def _dismiss(self):
        self.hide()
        if self._on_dismiss:
            self._on_dismiss()

    def clear(self, *kinds):
        if not kinds or self.kind in kinds:
            self.hide()
            self.kind = ""


class ClickHint(QFrame):
    """A small bubble beside the place that was clicked."""

    def __init__(self, viewport):
        super().__init__(viewport)
        self.setObjectName("ClickHint")
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(14, 12, 14, 12)
        self._layout.setSpacing(10)
        self.setMaximumWidth(340)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.hide()

    def show_at(self, point: QPoint, text, actions=()):
        while self._layout.count():
            item = self._layout.takeAt(0)
            if item.widget():
                item.widget().hide()
                item.widget().deleteLater()
            elif item.layout():
                while item.layout().count():
                    child = item.layout().takeAt(0).widget()
                    if child:
                        child.hide()
                        child.deleteLater()
        label = QLabel(text)
        label.setWordWrap(True)
        label.setMinimumWidth(250)
        self._layout.addWidget(label)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.actions_shown = _buttons(row, actions, self.hide)
        row.addStretch(1)
        self._layout.addLayout(row)
        self.show()
        self._layout.activate()
        width = max(280, min(self.maximumWidth(), self.sizeHint().width()))
        self.resize(width, max(self.sizeHint().height(), self._layout.totalHeightForWidth(width)))
        area = self.parentWidget().rect()
        x = min(max(8, point.x() - 24), max(8, area.width() - self.width() - 8))
        y = point.y() + 16
        if y + self.height() > area.height() - 8:
            y = max(8, point.y() - self.height() - 16)
        self.move(x, y)
        self.raise_()
        self.setAccessibleName(text)

    def buttons(self):
        return list(getattr(self, "actions_shown", []))
