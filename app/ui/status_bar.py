"""Bottom status bar — filename, page, zoom, size, modified + security badges."""
from __future__ import annotations

from PyQt6.QtWidgets import QLabel, QStatusBar, QPushButton, QWidget, QHBoxLayout
from PyQt6.QtCore import pyqtSignal

from app.utils.file_utils import human_size


class StatusBar(QStatusBar):
    health_requested = pyqtSignal()
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setSizeGripEnabled(True)  # bottom-right resize handle for frameless window
        # Opens signature validation, password protection and a short
        # document check (it used to be called "Document health").
        self.health = QPushButton("Signatures && security")   # && shows one "&"
        self.health.setAccessibleName("Signatures and security")
        self.health.clicked.connect(self.health_requested.emit)
        self._name = QLabel("No document")
        self._page = QLabel("")
        self._words = QLabel("")
        self._zoom = QLabel("")
        self._size = QLabel("")
        self._modified = QLabel("")
        self._security = QLabel("")
        self._integrity = QLabel("")

        self.addWidget(self._name, 1)
        # Updating the document line while a message shows would draw over it.
        self.messageChanged.connect(lambda message: self._name.setVisible(not message))
        for w in (self._words,
                  self._modified, self._security, self._integrity):
            self.addPermanentWidget(w)
        self._page.hide()
        self._zoom.hide()
        self._size.hide()
        self.addPermanentWidget(self.health)
        from app.ui.ribbon import _chrome_btn
        controls = QWidget()
        row = QHBoxLayout(controls)
        row.setContentsMargins(4, 0, 0, 0)
        row.setSpacing(4)
        row.addWidget(_chrome_btn(parent, "prev", "Previous page", parent.go_prev))
        row.addWidget(parent.page_input)
        row.addWidget(_chrome_btn(parent, "next", "Next page", parent.go_next))
        row.addSpacing(16)
        row.addWidget(_chrome_btn(parent, "minus", "Zoom out", parent.zoom_out))
        row.addWidget(parent.zoom_input)
        row.addWidget(_chrome_btn(parent, "plus", "Zoom in", parent.zoom_in))
        # One button switches between the two fits (the zoom box lists both).
        self.fit = QPushButton("Fit page")
        self.fit.setAccessibleName("Switch between fit page and fit width")
        self.fit.clicked.connect(parent.toggle_fit)
        row.addWidget(self.fit)
        self.update_fit("fit_width")
        row.addWidget(parent.fullscreen_button)
        self.addPermanentWidget(controls)

    def update_fit(self, mode: str) -> None:
        """Offer the fit the page is not in now."""
        if mode == "fit_page":
            self.fit.setText("Fit width")
            self.fit.setToolTip("Fill the window width  (Ctrl+2)")
        else:
            self.fit.setText("Fit page")
            self.fit.setToolTip("Show the whole page  (Ctrl+0)")

    def update_document(self, state, canvas=None) -> None:
        self.health.setEnabled(bool(state and state.is_open))
        if not state or not state.is_open:
            self._name.setText("No document")
            for w in (self._page, self._words, self._zoom, self._size,
                      self._modified, self._security, self._integrity):
                w.setText("")
            return
        self._name.setText(f"{state.page_count} pages")
        self._name.setToolTip(state.display_name)
        self._page.setText(f"Page {state.current_page + 1} / {state.page_count}")
        if canvas:
            self._zoom.setText(f"{int(canvas.zoom * 100)}%")
        if state.path and state.path.exists():
            self._size.setText(human_size(state.path.stat().st_size))
        else:
            self._size.setText("unsaved")
        self._name.setText(f"{state.page_count} pages · {self._size.text()}")
        self._modified.setText("Unsaved changes" if state.is_modified else "Saved locally" if state.path else "Not saved yet")
        self._security.setText("Protection pending" if state.enc or state.remove_encryption else "Protected" if state.was_encrypted else "")
        self.health.setToolTip(state.signature_status)
        if state.is_externally_modified():
            self._integrity.setText("⚠ Changed on disk")
        else:
            self._integrity.setText("")

    def update_page(self, current: int, total: int) -> None:
        self._page.setText(f"Page {current + 1} / {total}")

    def update_zoom(self, zoom: float) -> None:
        self._zoom.setText(f"{int(zoom * 100)}%")

    def set_words(self, count: int) -> None:
        self._words.setText(f"{count:,} words" if count else "")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        compact = self.width() < 1150 * max(1, self.fontMetrics().height()/19)
        self._modified.setVisible(not compact)
        self._words.setVisible(not compact)
        self.health.setText("Security" if compact else "Signatures && security")
