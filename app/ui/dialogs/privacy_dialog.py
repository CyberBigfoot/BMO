"""Privacy policy dialog (Help → Privacy Policy, also linked from About).

The canonical policy text lives in PRIVACY.md at the project root; this dialog
mirrors it as scrollable rich text so users can read it without leaving the app.
"""
from __future__ import annotations

from PyQt6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QTextBrowser,
    QVBoxLayout,
)



class PrivacyDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("BMO Privacy Policy")
        self.resize(560, 540)
        lay = QVBoxLayout(self)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        from app.utils.paths import resource_path
        try:
            browser.setMarkdown(resource_path("PRIVACY.md").read_text(encoding="utf-8"))
        except OSError:
            browser.setPlainText("The privacy document is unavailable. See PRIVACY.md in the source or installed package.")
        lay.addWidget(browser)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        buttons.accepted.connect(self.accept)
        lay.addWidget(buttons)
