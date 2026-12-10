"""Reserve complete control labels and fit dialogs after Qt styles are applied."""
import weakref
from PyQt6 import sip
from PyQt6.QtCore import QObject, QEvent, QTimer, Qt
from PyQt6.QtWidgets import QDialog, QMessageBox, QPushButton, QToolButton, QComboBox, QAbstractSpinBox, QLabel


class ReadabilityGuard(QObject):
    def __init__(self, app):
        super().__init__(app)
        self.pending = {}

    def eventFilter(self, widget, event):
        if event.type() in (QEvent.Type.Polish, QEvent.Type.FontChange, QEvent.Type.StyleChange, QEvent.Type.Show, QEvent.Type.Resize):
            if (isinstance(widget, QLabel) and widget.wordWrap()) or (event.type() != QEvent.Type.Resize and isinstance(widget, (QDialog, QPushButton, QToolButton, QComboBox, QAbstractSpinBox))):
                key = id(widget)
                if key not in self.pending:
                    self.pending[key] = weakref.ref(widget)
                    QTimer.singleShot(0, lambda k=key: self.adjust(k))
        return False

    def adjust(self, key):
        ref = self.pending.pop(key, None)
        widget = ref() if ref else None
        if widget is None or sip.isdeleted(widget):
            return
        try:
            if isinstance(widget, QDialog) and not isinstance(widget, QMessageBox):
                from app.ui.dialogs.responsive import fit_dialog
                fit_dialog(widget)
            elif isinstance(widget, QLabel) and widget.wordWrap():
                height = widget.heightForWidth(max(1, widget.width()))
                if height > 0 and widget.minimumHeight() != height:
                    widget.setMinimumHeight(height)
            elif isinstance(widget, (QPushButton, QToolButton)):
                if not widget.text() or (isinstance(widget, QToolButton) and widget.toolButtonStyle() == Qt.ToolButtonStyle.ToolButtonIconOnly):
                    return
                hint = widget.sizeHint()
                if widget.maximumWidth() > hint.width():
                    widget.setMinimumWidth(hint.width())
                if widget.maximumHeight() > hint.height():
                    widget.setMinimumHeight(hint.height())
            elif isinstance(widget, (QComboBox, QAbstractSpinBox)):
                hint = widget.sizeHint()
                widget.setMinimumHeight(hint.height())
        except RuntimeError:
            pass  # A short-lived dialog may close before this queued pass.


def install(app):
    if not hasattr(app, "_bmo_readability_guard"):
        app._bmo_readability_guard = ReadabilityGuard(app)
        app.installEventFilter(app._bmo_readability_guard)
