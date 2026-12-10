"""First-run welcome tour — a short, skippable walkthrough of BMO.

Shown once after install (gated by the ``welcome_shown`` setting) and replayable
any time from Help → Welcome Tour. It's a simple step carousel: each step has a
title, one sentence of guidance, and a row of feature chips. The user can leave
at any point — the Skip button, the Esc key, or the window close box all close
it — so it never gets in the way.
"""
from __future__ import annotations

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app.state.settings import get_settings
from app.ui import icons, theme as theme_mod

# Each step: title, body sentence, and up to four (icon, label) feature chips.
# ``hero`` shows the big logo + tagline; ``final`` is the closing step.
_STEPS: list[dict] = [
    {
        "title": "Welcome to BMO",
        "subtitle": "Your Digital Document Companion",
        "body": "A fast, friendly, and secure PDF viewer & editor. Here's a "
                "20-second tour of what you can do — feel free to skip it.",
        "hero": True,
    },
    {
        "title": "View & navigate",
        "body": "Open one or many PDFs in tabs. Zoom, fit to the page or width, "
                "jump to any page, and search across the whole document.",
        "features": [("open", "Open"), ("search", "Search"),
                     ("fit_width", "Fit width"), ("thumbnails", "Thumbnails")],
    },
    {
        "title": "Annotate & mark up",
        "body": "Highlight text, add sticky notes, draw freehand, and drop "
                "shapes or stamps. Pick a tool from the Comment tab.",
        "features": [("highlight", "Highlight"), ("note", "Notes"),
                     ("pen", "Draw"), ("stamp", "Stamp")],
    },
    {
        "title": "Edit & organize pages",
        "body": "Use Edit PDF to change text and images. Use Pages to reorder, "
                "rotate, crop, split, add watermarks or number pages.",
        "features": [("merge", "Merge"), ("split", "Split"),
                     ("rotate_cw", "Rotate"), ("crop", "Crop")],
    },
    {
        "title": "Keep it secure",
        "body": "Use Protect for passwords, redaction and sanitization. "
                "Use Forms & Sign for form filling and signatures.",
        "features": [("lock", "Encrypt"), ("redact", "Redact"),
                     ("sign", "Sign"), ("shield", "Sanitize")],
    },
    {
        "title": "You're all set!",
        "body": "Find OCR and exports under Convert, and comparisons under Review. "
                "Press Ctrl+K to find any tool. Replay this tour from Help → Welcome Tour.",
        "final": True,
    },
]


class WelcomeDialog(QDialog):
    """Skippable first-run walkthrough. After ``exec()``, check
    :attr:`open_requested` to see whether the user asked to open a PDF."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._c = theme_mod.palette(get_settings().get("theme", "dark"))
        self.open_requested = False
        self._index = 0

        self.setWindowTitle("Welcome to BMO")
        self.setMinimumSize(560, 460)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 16)
        root.setSpacing(16)

        self.stack = QStackedWidget()
        for step in _STEPS:
            self.stack.addWidget(self._build_page(step))
        root.addWidget(self.stack, 1)

        # Step indicator dots, centered between Skip (left) and the nav buttons.
        dots_row = QHBoxLayout()
        dots_row.setSpacing(6)
        self._dots: list[QLabel] = []
        for _ in _STEPS:
            dot = QLabel()
            dot.setFixedSize(8, 8)
            self._dots.append(dot)
            dots_row.addWidget(dot)

        self.skip_btn = QPushButton("Skip tour")
        self.skip_btn.clicked.connect(self.reject)
        self.back_btn = QPushButton("Back")
        self.back_btn.clicked.connect(self._go_back)
        self.next_btn = QPushButton("Next")
        self.next_btn.setObjectName("Primary")
        self.next_btn.setDefault(True)
        self.next_btn.clicked.connect(self._go_next)

        footer = QHBoxLayout()
        footer.addWidget(self.skip_btn)
        footer.addStretch(1)
        footer.addLayout(dots_row)
        footer.addStretch(1)
        footer.addWidget(self.back_btn)
        footer.addWidget(self.next_btn)
        root.addLayout(footer)

        self._update_step(0)

    # ------------------------------------------------------------------ build
    def _build_page(self, step: dict) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(8, 4, 8, 4)
        lay.setSpacing(12)

        if step.get("hero"):
            logo = QLabel()
            logo.setPixmap(icons.pixmap("logo", 96, "accent"))
            logo.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(logo)

        title = QLabel(step["title"])
        title.setObjectName("TitleText")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(title)

        if step.get("subtitle"):
            sub = QLabel(step["subtitle"])
            sub.setObjectName("Muted")
            sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(sub)

        body = QLabel(step["body"])
        body.setWordWrap(True)
        body.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(body)

        features = step.get("features") or []
        if features:
            row = QHBoxLayout()
            row.setSpacing(10)
            row.addStretch(1)
            for name, label in features:
                row.addWidget(self._feature_chip(name, label))
            row.addStretch(1)
            lay.addLayout(row)

        lay.addStretch(1)
        return page

    def _feature_chip(self, name: str, label: str) -> QFrame:
        chip = QFrame()
        chip.setFixedWidth(98)
        chip.setStyleSheet(
            f"QFrame {{ background-color: {self._c['surface_alt']}; "
            f"border: 1px solid {self._c['border']}; border-radius: 8px; }}"
        )
        v = QVBoxLayout(chip)
        v.setContentsMargins(12, 12, 12, 10)
        v.setSpacing(6)
        ico = QLabel()
        ico.setPixmap(icons.pixmap(name, 30, "accent"))
        ico.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(ico)
        text = QLabel(label)
        text.setObjectName("Muted")
        text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(text)
        return chip

    # --------------------------------------------------------------- navigate
    def _go_next(self) -> None:
        if self._index < len(_STEPS) - 1:
            self._update_step(self._index + 1)
        else:
            self.open_requested = True
            self.accept()

    def _go_back(self) -> None:
        if self._index > 0:
            self._update_step(self._index - 1)

    def _update_step(self, index: int) -> None:
        self._index = index
        self.stack.setCurrentIndex(index)
        last = index == len(_STEPS) - 1
        self.back_btn.setEnabled(index > 0)
        self.next_btn.setText("Open a PDF" if last else "Next")
        self.skip_btn.setText("Maybe later" if last else "Skip tour")
        for i, dot in enumerate(self._dots):
            color = self._c["accent"] if i == index else self._c["border"]
            dot.setStyleSheet(f"background-color: {color}; border-radius: 4px;")
