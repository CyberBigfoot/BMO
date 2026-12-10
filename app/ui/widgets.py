"""Small reusable widgets shared by dialogs."""
from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import QColorDialog, QPushButton


class ColorButton(QPushButton):
    """A button that displays and edits a single color via QColorDialog."""

    color_changed = pyqtSignal(QColor)

    def __init__(self, color: QColor | str = "#F2D544", parent=None) -> None:
        super().__init__(parent)
        self._color = QColor(color)
        self.setMinimumWidth(90)
        self.clicked.connect(self._choose)
        self._refresh()

    def _choose(self) -> None:
        chosen = QColorDialog.getColor(
            self._color, self, "Choose color",
            QColorDialog.ColorDialogOption.ShowAlphaChannel,
        )
        if chosen.isValid():
            self.set_color(chosen)

    def set_color(self, color: QColor) -> None:
        color = QColor(color)
        # Skip no-op updates: this also breaks any set_color → color_changed →
        # set_color feedback loop a listener might create (e.g. a panel syncing
        # its swatch back onto this button).
        if color == self._color:
            return
        self._color = color
        self._refresh()
        self.color_changed.emit(self._color)

    def color(self) -> QColor:
        return QColor(self._color)

    def _refresh(self) -> None:
        c = self._color
        text_color = "#000000" if c.lightnessF() > 0.6 else "#FFFFFF"
        self.setStyleSheet(
            f"QPushButton{{background:{c.name()};color:{text_color};"
            f"border:1px solid #3A4257;border-radius:4px;padding:6px;}}"
        )
        self.setText(c.name().upper())
