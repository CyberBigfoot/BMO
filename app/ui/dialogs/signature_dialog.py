"""Create a signature to place on the page.

Lets the user type their name in a choice of handwriting fonts (with a live
preview) or load a signature image. Produces a transparent PNG that the canvas
drops on the page as a movable overlay.
"""
from __future__ import annotations

from pathlib import Path

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
)

from app.security import signatures
from app.ui.widgets import ColorButton


class SignatureDialog(QDialog):
    def __init__(self, parent=None, default_name: str = "", initials: bool = False) -> None:
        super().__init__(parent)
        #: Forms & Sign ▸ Add initials uses the same dialog for initials.
        self.initials = initials
        self.setWindowTitle("Create initials" if initials else "Create signature")
        self.setMinimumWidth(520)
        self._image_path: str | None = None   # set when a loaded image is used

        lay = QVBoxLayout(self)

        form = QFormLayout()
        self.name = QLineEdit(default_name)
        self.name.setPlaceholderText("Type your initials" if initials else "Type your name")
        form.addRow("Initials:" if initials else "Name:", self.name)

        self.font = QComboBox()
        self.font.addItems(signatures.available_fonts())
        form.addRow("Font:", self.font)

        self.color = ColorButton("#14223C")
        form.addRow("Color:", self.color)
        lay.addLayout(form)

        # Live preview of the typed signature.
        self.preview = QLabel("Type your initials to see a preview" if initials
                              else "Type your name to see a preview")
        self.preview.setObjectName("Muted")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setMinimumHeight(120)
        self.preview.setFrameShape(QFrame.Shape.StyledPanel)
        lay.addWidget(self.preview)

        load = QPushButton("Load image instead…")
        load.clicked.connect(self._load_image)
        lay.addWidget(load)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        self._ok = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self._ok.setText("Place initials" if initials else "Place signature")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

        self.name.textChanged.connect(self._refresh_preview)
        self.font.currentIndexChanged.connect(self._refresh_preview)
        self.color.color_changed.connect(lambda _=None: self._refresh_preview())
        self._refresh_preview()

    # ------------------------------------------------------------- preview
    def _refresh_preview(self) -> None:
        # A loaded image overrides the typed signature; show it instead.
        if self._image_path:
            pix = QPixmap(self._image_path)
            self._show_pixmap(pix)
            return
        name = self.name.text().strip()
        self._ok.setEnabled(bool(name))
        if not name:
            self.preview.setText("Type your initials to see a preview" if self.initials
                                 else "Type your name to see a preview")
            return
        path = None
        try:
            c = self.color.color()
            path = signatures.render_typed_signature(
                name, font_name=self.font.currentText(),
                color=(c.red(), c.green(), c.blue()))
            self._show_pixmap(QPixmap(str(path)))
        except Exception:
            self.preview.setText("Preview unavailable")
        finally:
            # This runs on every keystroke — without the unlink it leaves one
            # temp PNG per character typed. QPixmap has already copied the data.
            if path is not None:
                try:
                    Path(path).unlink(missing_ok=True)
                except OSError:
                    pass

    def _show_pixmap(self, pix: QPixmap) -> None:
        if pix.isNull():
            self.preview.setText("Preview unavailable")
            return
        scaled = pix.scaled(self.preview.width() - 16, self.preview.height() - 16,
                            Qt.AspectRatioMode.KeepAspectRatio,
                            Qt.TransformationMode.SmoothTransformation)
        self.preview.setPixmap(scaled)

    def _load_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Initials image" if self.initials else "Signature image", "",
            "Images (*.png *.jpg *.jpeg)")
        if path:
            self._image_path = path
            self._ok.setEnabled(True)
            self._refresh_preview()

    # -------------------------------------------------------------- result
    def is_temporary(self) -> bool:
        """Whether :meth:`signature_path` hands back a temp file to clean up.

        A loaded image is the user's own file and must never be deleted; a
        typed signature is rendered to a temp PNG that the caller owns.
        """
        return not self._image_path

    def signature_path(self) -> str | None:
        """The image path to place: a loaded image, or a freshly rendered
        typed signature. Returns ``None`` if there's nothing to place."""
        if self._image_path:
            return self._image_path
        name = self.name.text().strip()
        if not name:
            return None
        c = self.color.color()
        return str(signatures.render_typed_signature(
            name, font_name=self.font.currentText(),
            color=(c.red(), c.green(), c.blue())))
