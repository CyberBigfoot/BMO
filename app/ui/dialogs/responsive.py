"""Keep long professional dialogs usable on small or highly scaled displays."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QScrollArea, QDialogButtonBox, QFrame


def enable_dialog_resize(dialog):
    """Give substantial tool dialogs normal resize/maximize affordances."""
    # Changing native flags hides a visible Qt dialog and ends its exec() loop.
    if not dialog.isVisible():
        dialog.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint, True)
        dialog.setWindowFlag(Qt.WindowType.WindowContextHelpButtonHint, False)
    dialog.setSizeGripEnabled(True)


def fit_dialog(dialog):
    enable_dialog_resize(dialog)
    if getattr(dialog, "_bmo_scroll_ready", False):
        return
    layout = dialog.layout()
    if layout is None:
        return
    screen = dialog.screen()
    available = screen.availableGeometry() if screen else None
    # Keep the primary dialog buttons visible while its content can scroll.
    footer = None
    for index in range(layout.count()-1, -1, -1):
        item = layout.itemAt(index)
        if isinstance(item.widget(), QDialogButtonBox):
            footer = layout.takeAt(index).widget()
            break
    body = QWidget()
    body.setLayout(layout)
    outer = QVBoxLayout(dialog)
    outer.setContentsMargins(0, 0, 0, 0)
    scroll = QScrollArea()
    scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setWidgetResizable(True)
    scroll.setWidget(body)
    outer.addWidget(scroll, 1)
    if footer:
        footer.setContentsMargins(10, 4, 10, 10)
        outer.addWidget(footer)
    dialog.setMinimumSize(320, 240)
    if available:
        hint = body.sizeHint()
        footer_hint = footer.sizeHint() if footer else None
        width = max(dialog.width(), hint.width()+24, footer_hint.width()+20 if footer_hint else 0)
        height = max(dialog.height(), hint.height()+(footer_hint.height()+20 if footer_hint else 0)+20)
        dialog.resize(min(width, available.width()-24), min(height, available.height()-64))
    dialog._bmo_scroll_ready = True
