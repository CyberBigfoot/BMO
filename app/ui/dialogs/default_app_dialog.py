"""First-run prompt offering to make BMO the default PDF reader."""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)

from app.ui import icons


class DefaultAppDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Make BMO your default?")
        self.setMinimumWidth(440)
        lay = QVBoxLayout(self)
        lay.setSpacing(14)

        header = QHBoxLayout()
        logo = QLabel()
        logo.setPixmap(icons.pixmap("logo", 40, "accent"))
        header.addWidget(logo)
        title = QLabel("Open PDFs with BMO?")
        title.setObjectName("TitleText")
        header.addWidget(title)
        header.addStretch(1)
        lay.addLayout(header)

        body = QLabel(
            "Would you like BMO to be your default PDF reader?\n\n"
            "Windows asks you to confirm this yourself, so BMO will open the "
            "Settings page where you can pick it for “.pdf” files."
        )
        body.setWordWrap(True)
        lay.addWidget(body)

        self.dont_ask = QCheckBox("Don't ask me again")
        self.dont_ask.setChecked(True)
        lay.addWidget(self.dont_ask)

        buttons = QHBoxLayout()
        buttons.addStretch(1)
        later = QPushButton("Not now")
        later.clicked.connect(self.reject)
        set_btn = QPushButton("Set as default")
        set_btn.setObjectName("Primary")
        set_btn.setDefault(True)
        set_btn.clicked.connect(self.accept)
        buttons.addWidget(later)
        buttons.addWidget(set_btn)
        lay.addLayout(buttons)

    @property
    def remember(self) -> bool:
        return self.dont_ask.isChecked()
