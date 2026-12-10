"""Reusable read-only page preview with zoom, fit controls and panning."""
from __future__ import annotations

import math
import fitz
from PyQt6.QtCore import QPointF, QRectF, QSize, QSizeF, Qt, QTimer
from PyQt6.QtGui import QImage, QPainter, QPixmap, QTransform
from PyQt6.QtWidgets import (QDoubleSpinBox, QGraphicsScene, QGraphicsView,
                            QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget)
from app.utils.plain_errors import plain


class _PreviewView(QGraphicsView):
    def __init__(self, preview):
        super().__init__(preview)
        self.preview = preview
        self.setScene(QGraphicsScene(self))
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(120, 120)
        self.setToolTip("Drag to pan. Ctrl+mouse wheel to zoom.")

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.preview.set_zoom(self.preview.zoom * (1.25 if event.angleDelta().y() > 0 else .8))
            event.accept()
            return
        super().wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.preview.mode != "custom":
            self.preview.update_view()


class PdfPagePreview(QWidget):
    """Render afresh at the requested scale, capped to bound preview memory.

    ``set_renderer`` also supports composed previews such as a revision overlay.
    Scene coordinates stay independent of raster resolution, so enlarging the
    dialog and changing zoom never change the PDF or a field's coordinates.
    """
    MAX_RENDER_PIXELS = 8_000_000

    def __init__(self, parent=None):
        super().__init__(parent)
        self.mode, self.zoom = "page", 1.0
        self._size = QSizeF()
        self._renderer = None
        self._item = None
        self._pixmap = QPixmap()
        self._render_key = None
        self._generation = 0
        self._updating = False
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(80)
        self.timer.timeout.connect(self.render_now)
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)
        zoom_row = QHBoxLayout()
        self.zoom_out = QPushButton("−")
        self.zoom_out.setAccessibleName("Zoom out")
        self.zoom_out.setToolTip("Zoom out")
        self.zoom_out.clicked.connect(lambda: self.set_zoom(self.zoom / 1.25))
        self.percent = QDoubleSpinBox()
        self.percent.setRange(1, 800)
        self.percent.setDecimals(0)
        self.percent.setSuffix(" %")
        self.percent.setValue(100)
        self.percent.setKeyboardTracking(False)
        self.percent.setAccessibleName("Preview zoom percentage")
        self.percent.valueChanged.connect(lambda value: self.set_zoom(value / 100))
        self.zoom_in = QPushButton("+")
        self.zoom_in.setAccessibleName("Zoom in")
        self.zoom_in.setToolTip("Zoom in")
        self.zoom_in.clicked.connect(lambda: self.set_zoom(self.zoom * 1.25))
        for button in (self.zoom_out, self.zoom_in):
            button.setAutoDefault(False)
            button.setMaximumWidth(48)
        zoom_row.addWidget(self.zoom_out)
        zoom_row.addWidget(self.percent)
        zoom_row.addWidget(self.zoom_in)
        zoom_row.addStretch()
        root.addLayout(zoom_row)
        fit_row = QHBoxLayout()
        self.fit_page_button = QPushButton("Fit page")
        self.fit_width_button = QPushButton("Fit width")
        self.fit_page_button.clicked.connect(self.fit_page)
        self.fit_width_button.clicked.connect(self.fit_width)
        for button in (self.fit_page_button, self.fit_width_button):
            button.setAutoDefault(False)
            fit_row.addWidget(button)
        root.addLayout(fit_row)
        self.view = _PreviewView(self)
        self.view.setAccessibleName("PDF preview — drag to pan")
        root.addWidget(self.view, 1)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.message.hide()
        root.addWidget(self.message)
        self._enable_controls(False)

    def sizeHint(self):
        return QSize(400, 480)

    def _enable_controls(self, enabled):
        for control in (self.percent, self.zoom_in, self.zoom_out, self.fit_page_button, self.fit_width_button):
            control.setEnabled(enabled)

    def set_renderer(self, size, renderer):
        self._size = QSizeF(size)
        self._renderer = renderer
        self._generation += 1
        self._enable_controls(True)
        self.view.setSceneRect(QRectF(QPointF(), self._size))
        self.update_view()
        self.render_now()

    def set_pdf(self, data, page_index=0, rectangles=()):
        # Only this private snapshot receives the candidate outlines.
        with fitz.open(stream=data, filetype="pdf") as doc:
            page = doc[page_index]
            size = QSizeF(page.rect.width, page.rect.height)
        def render(scale):
            with fitz.open(stream=data, filetype="pdf") as doc:
                page = doc[page_index]
                for rect in rectangles:
                    page.draw_rect(fitz.Rect(rect), color=(0, .4, 1), width=1.5)
                pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), colorspace=fitz.csRGB, alpha=False)
                return QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
        self.set_renderer(size, render)

    def set_image(self, image, empty_text="No preview"):
        if image is None or image.isNull():
            self.clear(empty_text)
        else:
            self.set_renderer(QSizeF(image.size()), lambda scale: image)

    def clear(self, text="No preview"):
        self.timer.stop()
        self._renderer = None
        self._size = QSizeF()
        self._render_key = None
        self._item = None
        self._pixmap = QPixmap()
        self.view.scene().clear()
        self.view.setSceneRect(QRectF())
        self._enable_controls(False)
        self.message.setText(text)
        self.message.show()

    def pixmap(self):
        return self._pixmap

    def set_zoom(self, scale):
        self.zoom = max(.01, min(float(scale), 8))
        self.mode = "custom"
        self.update_view()

    def fit_page(self):
        self.mode = "page"
        self.update_view()

    def fit_width(self):
        self.mode = "width"
        self.update_view()

    def update_view(self):
        if self._updating or self._size.isEmpty():
            return
        self._updating = True
        try:
            center = self.view.mapToScene(self.view.viewport().rect().center())
            if self.mode != "custom":
                area = self.view.viewport().size()
                scale = max(1, area.width()-24) / self._size.width()
                if self.mode == "page":
                    scale = min(scale, max(1, area.height()-24) / self._size.height())
                self.zoom = max(.01, min(scale, 8))
            self.view.setTransform(QTransform.fromScale(self.zoom, self.zoom))
            self.view.centerOn(self.view.sceneRect().center() if self.mode == "page" else center)
            self.percent.blockSignals(True)
            self.percent.setValue(self.zoom * 100)
            self.percent.blockSignals(False)
            self.timer.start()
        finally:
            self._updating = False

    def center_on_pdf_rect(self, rect):
        rect = fitz.Rect(rect)
        self.view.centerOn((rect.x0+rect.x1)/2, (rect.y0+rect.y1)/2)

    def render_now(self):
        self.timer.stop()
        if self._renderer is None:
            return
        scale = min(self.zoom * self.devicePixelRatioF(),
                    math.sqrt(self.MAX_RENDER_PIXELS / (self._size.width()*self._size.height())))
        key = (self._generation, round(scale, 5))
        if key == self._render_key:
            return
        try:
            image = self._renderer(scale)
            if image is None or image.isNull():
                raise ValueError("No page image was produced.")
            self._pixmap = QPixmap.fromImage(image)
            if self._item is None:
                self._item = self.view.scene().addPixmap(self._pixmap)
            else:
                self._item.setPixmap(self._pixmap)
            self._item.setTransform(QTransform.fromScale(self._size.width()/image.width(),
                                                        self._size.height()/image.height()))
            self._render_key = key
            self.message.hide()
        except Exception as exc:
            self._pixmap = QPixmap()
            if self._item is not None:
                self._item.setPixmap(self._pixmap)
            self.message.setText(f"The preview isn't available. {plain(exc, 'Preview')}")
            self.message.show()
