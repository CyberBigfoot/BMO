"""Secure clipboard helper.

When the user enables "Secure Clipboard" in Settings, content copied *from* BMO
(text or images) is automatically cleared after a timeout so sensitive document
content does not linger on the system clipboard.
"""
from __future__ import annotations

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication

from app.state.settings import get_settings

_clear_timer: QTimer | None = None


def copy_text(text: str) -> None:
    """Copy *text* to the clipboard, scheduling a secure clear if enabled."""
    clipboard = QApplication.clipboard()
    if clipboard is None:
        return
    clipboard.setText(text)
    _schedule_clear(lambda cb: cb.text() == text)


def copy_image(image: QImage) -> None:
    """Copy *image* to the clipboard, scheduling a secure clear if enabled."""
    clipboard = QApplication.clipboard()
    if clipboard is None:
        return
    clipboard.setImage(image)
    _schedule_clear(lambda cb: cb.image() == image)


def _schedule_clear(still_ours) -> None:
    """Arm the auto-clear timer. ``still_ours(clipboard)`` must report whether
    the clipboard still holds what we put there, so we don't wipe something the
    user copied from another app in the meantime."""
    global _clear_timer
    if _clear_timer is not None:
        _clear_timer.stop()
        _clear_timer = None
    seconds = int(get_settings().get("secure_clipboard", 0))
    if seconds <= 0:
        return
    _clear_timer = QTimer()
    _clear_timer.setSingleShot(True)

    def _clear() -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None and still_ours(clipboard):
            clipboard.clear()

    _clear_timer.timeout.connect(_clear)
    _clear_timer.start(seconds * 1000)
