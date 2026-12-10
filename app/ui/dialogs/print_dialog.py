"""Print: an Acrobat-style Print dialog with a live preview.

The dialog offers what an Acrobat Pro user looks for:

* **Printer**: printer, copies and collating, paper, grayscale, save ink/toner,
  and Page setup (tray, margins).
* **Pages to print**: all, current, a typed range or the selected thumbnails;
  odd or even pages only; reverse order.
* **Page sizing & handling**: Size (fit, actual size, shrink oversized,
  custom scale), Poster (tile scale, overlap, cut marks, labels), Multiple
  (2 to 16 pages per sheet, page order, borders) and Booklet (subset,
  binding); orientation; printing on both sides.
* **Comments & forms**: document and markups, document only, form fields
  only, or document and stamps.
* **More options**: print as image, page information on each sheet, and a
  print-only watermark.

Where pages land is worked out by :mod:`app.tools.print_layout`; this module
paints it. Supported PDF artwork is painted as vectors. Other pages use a
MuPDF display list, rasterised in bounded tiles at the selected physical
scale. :func:`_render` runs as a Qt signal handler (``paintRequested``):
PyQt aborts the whole process via ``qFatal`` if an exception escapes a slot,
so nothing in it may raise. Errors are collected and reported afterwards.

The watermark and every other print setting change the printed output only;
the PDF is never modified.
"""
from __future__ import annotations

import math
import re
import sys
from contextlib import ExitStack, contextmanager
from dataclasses import asdict, dataclass
from datetime import datetime

import fitz
from PyQt6.QtCore import QByteArray, QPointF, QRectF, Qt, QTimer
from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPageLayout, QPageSize, QPen
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import (
    QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFormLayout,
    QFrame, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton, QRadioButton,
    QScrollArea, QSizePolicy, QSpinBox, QStackedWidget, QVBoxLayout, QWidget,
)

from app.state.settings import get_settings
from app.tools import print_layout
from app.tools.page_manager import format_page_range
from app.ui import messages

RASTER_DPI = 300
TILE_PIXELS = 1536


@dataclass(frozen=True)
class PrintOptions:
    # The first four stay positional, as earlier callers pass them that way.
    sizing: str = "fit"              # fit | actual | shrink | custom (| poster, earlier name)
    percent: int = 100               # custom scale, or the poster tile scale
    auto_rotate: bool = True         # Auto portrait/landscape
    content: str = "markups"         # markups | document | fields | stamps
    mode: str = "size"               # size | poster | multiple | booklet
    pages: tuple[int, ...] | None = None   # 0-based, in order; None: the printer's range
    subset: str = "all"              # all | odd | even
    reverse: bool = False
    overlap: float = 0.0             # poster overlap, in points
    cut_marks: bool = False
    labels: bool = False
    large_only: bool = False
    per_sheet: tuple[int, int] = (2, 1)    # Multiple: columns × rows
    order: str = "horizontal"
    border: bool = False
    booklet_subset: str = "both"     # both | front | back
    binding: str = "left"            # left | right
    grayscale: bool = False
    save_ink: bool = False
    as_image: bool = False
    image_dpi: int = 300
    page_info: bool = False
    watermark: str | None = None     # None: Settings ▸ Watermark on print


# =========================================================================
#  Painting
# =========================================================================
def _render(printer, state, errors: list[str] | None = None,
            options: PrintOptions = PrintOptions()) -> None:
    """Paint the requested pages onto ``printer``. Never raises."""
    painter = QPainter(printer)
    if not painter.isActive():
        _record(errors, "Could not start the print job — no printer is available.")
        return
    try:
        _paint_pages(painter, printer, state, options)
    except Exception as exc:
        _record(errors, f"{type(exc).__name__}: {exc}")
    finally:
        painter.end()


def _record(errors: list[str] | None, message: str) -> None:
    if errors is not None and not errors:
        errors.append(message)


@contextmanager
def _print_page(doc, number, content):
    if content == "markups":
        yield doc[number]
        return
    # Use a private single-page copy so hiding markups or the page background
    # cannot alter the open PDF. Every mode keeps filled form fields.
    with fitz.open() as copy:
        copy.insert_pdf(doc, from_page=number, to_page=number, links=False,
                        annots=content == "stamps", widgets=True)
        page = copy[0]
        if content == "fields":
            stream = copy.get_new_xref()
            copy.update_object(stream, "<<>>")
            copy.update_stream(stream, b"")
            page.set_contents(stream)
        elif content == "stamps":
            others = [a.xref for a in page.annots() if a.type[0] != fitz.PDF_ANNOT_STAMP]
            for xref in others:
                page.delete_annot(page.load_annot(xref))
        yield page


def _vector_page(page):
    # Qt SVG implements a subset of SVG. In particular, silently ignoring a
    # clip or blend can expose objects outside the visible area of a PDF.
    # Avoid materialising large inline images in SVG just to rasterise them.
    if any(image["width"] * image["height"] > 4_000_000 for image in page.get_image_info()):
        return None
    try:
        svg = page.get_svg_image(text_as_path=True)
    except (ValueError, RuntimeError):
        return None
    tags = set(re.findall(r"<([\w:-]+)", svg))
    if tags - {"svg", "defs", "path", "g", "use", "image"} or "style=" in svg:
        return None
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    return renderer if renderer.isValid() else None


def _paint_raster(painter, display, visible, zoom, grayscale=False):
    # Align all tiles to one pixel grid. pix.x / pix.y include MuPDF's
    # rounding at the page boundary, including on rotated/cropped pages.
    bounds = (fitz.Rect(visible.left(), visible.top(), visible.right(), visible.bottom())
              * fitz.Matrix(zoom, zoom)).irect
    matrix = fitz.Matrix(zoom, zoom)
    for y in range(bounds.y0, bounds.y1, TILE_PIXELS):
        for x in range(bounds.x0, bounds.x1, TILE_PIXELS):
            clip = fitz.Rect(x, y, min(x + TILE_PIXELS, bounds.x1),
                             min(y + TILE_PIXELS, bounds.y1)) / matrix
            pix = display.get_pixmap(matrix=matrix, clip=clip, alpha=False)
            if pix.width and pix.height:
                image = QImage(pix.samples, pix.width, pix.height, pix.stride,
                               QImage.Format.Format_RGB888)
                if grayscale:
                    image = image.convertToFormat(QImage.Format.Format_Grayscale8)
                painter.drawImage(QRectF(pix.x / zoom, pix.y / zoom, pix.width / zoom,
                                         pix.height / zoom), image)


def _resolve_pages(printer, state, options) -> list[int]:
    if options.pages is not None:
        pages = [p for p in options.pages if 0 <= p < state.page_count]
    else:
        pages = [n - 1 for n in _pages_to_print(printer, state.page_count)]
    return print_layout.choose_pages(pages, options.subset, options.reverse)


def _paint_pages(painter: QPainter, printer, state, options) -> None:
    doc = state.doc
    watermark = (options.watermark if options.watermark is not None
                 else str(get_settings().get("watermark_on_print", ""))).strip()
    # The painter's origin already sits at the top-left of the printable area,
    # so work in viewport coordinates — pageRect() would apply the margin twice.
    target = QRectF(painter.viewport())
    unit = printer.resolution() / 72
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    painter.setRenderHint(QPainter.RenderHint.LosslessImageRendering, True)

    pages = _resolve_pages(printer, state, options)
    sheets = print_layout.plan(lambda i: (doc[i].rect.width, doc[i].rect.height), pages,
                               target.width(), target.height(), unit, options)
    high_quality = state.allows(fitz.PDF_PERM_PRINT_HQ)
    vectors = high_quality and not options.as_image and not options.grayscale
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    with ExitStack() as stack:
        current = None              # (page index, page, svg renderer, display list)
        for index, sheet in enumerate(sheets):
            if index and not printer.newPage():
                raise OSError("The printer could not start the next sheet")
            painter.save()
            try:
                painter.translate(target.center())
                if sheet.rotated:
                    painter.rotate(90)
                painter.translate(-sheet.width / 2, -sheet.height / 2)
                for placement in sheet.placements:
                    if current is None or current[0] != placement.page:
                        current = None          # drop the display list before its page
                        stack.close()
                        page = stack.enter_context(
                            _print_page(doc, placement.page, options.content))
                        renderer = _vector_page(page) if vectors else None
                        current = (placement.page, page, renderer,
                                   None if renderer else page.get_displaylist())
                    _paint_placement(painter, printer, current, placement, options, high_quality)
                _paint_sheet_marks(painter, sheet, unit, options, state, stamp)
            finally:
                painter.restore()
            if watermark:
                _draw_watermark(painter, target, watermark)
        current = None


def _paint_placement(painter, printer, current, placement, options, high_quality) -> None:
    _number, page, renderer, display = current
    width, height = page.rect.width, page.rect.height
    page_rect = QRectF(0, 0, width, height)
    visible = page_rect
    if placement.clip is not None:
        x0, y0, x1, y1 = placement.clip
        visible = QRectF(QPointF(x0, y0), QPointF(x1, y1)).intersected(page_rect)
    if visible.isEmpty():
        return
    painter.save()
    try:
        painter.translate(placement.x, placement.y)
        if placement.turn:
            painter.translate(height * placement.scale, 0)
            painter.rotate(90)
        painter.scale(placement.scale, placement.scale)
        painter.setClipRect(visible, Qt.ClipOperation.IntersectClip)
        if renderer:
            renderer.render(painter, page_rect)
        else:
            dpi = options.image_dpi if options.as_image else RASTER_DPI
            if not high_quality:
                dpi = min(dpi, 150)
            zoom = placement.scale * min(1.0, dpi / printer.resolution())
            if not high_quality:
                zoom = min(zoom, dpi / 72)
            _paint_raster(painter, display, visible, zoom, options.grayscale)
        if options.save_ink:
            # Lighter output uses less ink or toner, as Acrobat's option does.
            painter.fillRect(visible, QColor(255, 255, 255, 96))
        if placement.border:
            painter.setClipping(False)
            painter.setPen(QPen(QColor(0, 0, 0), 0.75))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(page_rect)
    finally:
        painter.restore()


def _paint_sheet_marks(painter, sheet, unit, options, state, stamp) -> None:
    font = QFont()
    font.setPixelSize(max(6, int(7 * unit)))
    if sheet.marks:
        x0, y0, x1, y1 = sheet.marks
        painter.setPen(QPen(QColor(0, 0, 0), max(1.0, 0.5 * unit)))
        gap, length = 3 * unit, 10 * unit
        for x, dx in ((x0, -1), (x1, 1)):
            for y, dy in ((y0, -1), (y1, 1)):
                painter.drawLine(QPointF(x + dx * gap, y), QPointF(x + dx * (gap + length), y))
                painter.drawLine(QPointF(x, y + dy * gap), QPointF(x, y + dy * (gap + length)))
    if sheet.label:
        band = print_layout.POSTER_BAND * unit
        painter.setFont(font)
        painter.setPen(QColor(60, 60, 60))
        painter.drawText(QRectF(band, 0, sheet.width - 2 * band, band),
                         Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                         f"{state.display_name} — {sheet.label}")
    if options.page_info and sheet.placements:
        numbers = sorted({p.page for p in sheet.placements})
        which = (f"Page {numbers[0] + 1}" if len(numbers) == 1
                 else f"Pages {format_page_range(numbers)}")
        band = print_layout.INFO_BAND * unit
        painter.setFont(font)
        painter.setPen(QColor(60, 60, 60))
        painter.drawText(QRectF(0, sheet.height - band, sheet.width, band),
                         Qt.AlignmentFlag.AlignCenter,
                         f"{state.display_name}  ·  {which} of {state.page_count}  ·  {stamp}")


def _pages_to_print(printer, page_count: int) -> list[int]:
    """1-based page numbers the user asked for, clamped to the document."""
    try:
        ranges = printer.pageRanges()
    except Exception:
        ranges = None
    if ranges is not None and not ranges.isEmpty():
        # Honours discontinuous selections ("2-3,7") typed in the print dialog.
        return [n for n in range(1, page_count + 1) if ranges.contains(n)]
    first = max(1, printer.fromPage() or 1)
    last = min(printer.toPage() or page_count, page_count)
    return list(range(first, last + 1))


def _draw_watermark(painter: QPainter, rect: QRectF, text: str) -> None:
    painter.save()
    painter.setPen(QColor(120, 120, 120, 90))
    font = QFont("Inter")
    # Size in device pixels: setPointSize() would have the printer's DPI applied
    # on top of a value that is already derived from device pixels.
    font.setPixelSize(max(12, int(rect.width() / 18)))
    painter.setFont(font)
    painter.translate(rect.center())
    painter.rotate(-35)
    painter.drawText(QRectF(-rect.width() / 2, -rect.height() / 2,
                            rect.width(), rect.height()),
                     Qt.AlignmentFlag.AlignCenter, text)
    painter.restore()


# =========================================================================
#  The dialog
# =========================================================================
_STANDARD_PAPERS = (QPageSize.PageSizeId.Letter, QPageSize.PageSizeId.Legal,
                    QPageSize.PageSizeId.Tabloid, QPageSize.PageSizeId.Executive,
                    QPageSize.PageSizeId.A3, QPageSize.PageSizeId.A4, QPageSize.PageSizeId.A5)
_MODES = (("size", "Size", "One page on each sheet of paper"),
          ("poster", "Poster", "Enlarge each page across several sheets, to tape together"),
          ("multiple", "Multiple", "Several pages on each sheet"),
          ("booklet", "Booklet", "Pages in folding order, two on each side, to fold into a booklet"))
_PER_SHEET = (("2", (2, 1)), ("4", (2, 2)), ("6", (3, 2)), ("9", (3, 3)), ("16", (4, 4)),
              ("Custom", None))
_ORDERS = (("Across, then down", "horizontal"), ("Across from the right, then down", "horizontal_reversed"),
           ("Down, then across", "vertical"), ("Down, then across from the right", "vertical_reversed"))
_CONTENT = (("Document and markups", "markups"), ("Document", "document"),
            ("Document and stamps", "stamps"), ("Form fields only", "fields"))


def _row(*widgets, stretch=True) -> QWidget:
    holder = QWidget()
    lay = QHBoxLayout(holder)
    lay.setContentsMargins(0, 0, 0, 0)
    for widget in widgets:
        lay.addWidget(widget)
    if stretch:
        lay.addStretch(1)
    return holder


def _note(text: str) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Muted")
    label.setWordWrap(True)
    return label


class PrintDialog(QDialog):
    """Acrobat-style print settings beside a live preview of the sheets."""

    def __init__(self, parent, state, selected_pages=None) -> None:
        from PyQt6.QtPrintSupport import QPrinter, QPrinterInfo, QPrintPreviewWidget
        super().__init__(parent)
        self.state = state
        self.window_ = parent
        self.setWindowTitle(f"Print — {state.display_name}")
        self._info = QPrinterInfo
        self.printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        self.printer.setDocName(state.display_name)
        self.preview_errors: list[str] = []
        self._last_good = PrintOptions()
        self._ready = False             # controls fire signals while they are built
        saved = get_settings().get("print_last", {}) or {}
        if not isinstance(saved, dict):
            saved = {}
        self._booklet_seen = saved.get("mode") == "booklet"
        selected = sorted(set(selected_pages or []))

        outer = QVBoxLayout(self)
        body = QHBoxLayout()
        outer.addLayout(body, 1)

        column = QWidget()
        col = QVBoxLayout(column)
        col.setContentsMargins(0, 0, 8, 0)
        scroll = QScrollArea()
        scroll.setWidget(column)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(410)
        body.addWidget(scroll, 0)

        col.addWidget(self._printer_box(saved))
        col.addWidget(self._pages_box(selected))
        col.addWidget(self._handling_box(saved))
        col.addWidget(self._content_box(saved))
        col.addWidget(self._more_box(saved))
        col.addStretch(1)
        self._scroll, self._column = scroll, column
        self._fit_column()
        self.more_toggle.toggled.connect(lambda _on: QTimer.singleShot(0, self._fit_column))

        # Preview -----------------------------------------------------------
        right = QVBoxLayout()
        self.summary = QLabel("")
        self.summary.setWordWrap(True)
        right.addWidget(self.summary)
        self.preview = QPrintPreviewWidget(self.printer, self)
        self.preview.setViewMode(QPrintPreviewWidget.ViewMode.SinglePageView)
        self.preview.setZoomMode(QPrintPreviewWidget.ZoomMode.FitInView)
        self.preview.paintRequested.connect(self._paint_preview)
        self.preview.previewChanged.connect(self._update_navigation)
        self.preview.setMinimumSize(380, 420)
        right.addWidget(self.preview, 1)
        nav = QHBoxLayout()
        self.prev_sheet = QPushButton("‹ Previous")
        self.next_sheet = QPushButton("Next ›")
        self.sheet_label = QLabel("")
        self.prev_sheet.clicked.connect(lambda: self._go_sheet(-1))
        self.next_sheet.clicked.connect(lambda: self._go_sheet(1))
        nav.addStretch(1)
        nav.addWidget(self.prev_sheet)
        nav.addWidget(self.sheet_label)
        nav.addWidget(self.next_sheet)
        nav.addStretch(1)
        right.addLayout(nav)
        body.addLayout(right, 1)

        # Buttons -----------------------------------------------------------
        footer = QHBoxLayout()
        setup = QPushButton("Page setup…")
        setup.setToolTip("Paper size, paper tray and margins for this printer")
        setup.clicked.connect(self._page_setup)
        footer.addWidget(setup)
        footer.addStretch(1)
        self.print_button = QPushButton("Print")
        self.print_button.setObjectName("Primary")
        self.print_button.setDefault(True)
        self.print_button.clicked.connect(self._print)
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        footer.addWidget(self.print_button)
        footer.addWidget(cancel)
        outer.addLayout(footer)

        self._refresh = QTimer(self, singleShot=True, interval=150)
        self._refresh.timeout.connect(self._update_preview)
        self._printer_changed(apply_saved=saved)
        self._mode_changed(saved.get("mode", "size"))
        if not self.printer_combo.isEnabled():
            self.print_button.setToolTip("Add a printer in Windows Settings to print." if sys.platform == "win32"
                                          else "Add a printer in your system's printer settings to print.")
        self._ready = True
        self._sync_controls()
        self._update_preview()
        self.resize(1080, 760)
        from app.ui.dialogs.responsive import enable_dialog_resize
        enable_dialog_resize(self)

    # ------------------------------------------------------------ sections
    def _printer_box(self, saved) -> QGroupBox:
        box = QGroupBox("Printer")
        form = QFormLayout(box)
        self.printer_combo = QComboBox()
        names = self._info.availablePrinterNames()
        default = self._info.defaultPrinterName()
        if names:
            self.printer_combo.addItems(names)
            wanted = saved.get("printer") if saved.get("printer") in names else default
            if wanted in names:
                self.printer_combo.setCurrentIndex(names.index(wanted))
        else:
            self.printer_combo.addItem("No printer is set up on this computer")
            self.printer_combo.setEnabled(False)
        self.printer_combo.currentIndexChanged.connect(lambda _i: self._printer_changed())
        form.addRow("Printer:", self.printer_combo)

        self.copies = QSpinBox()
        self.copies.setRange(1, 999)
        self.collate = QCheckBox("Collate")
        self.collate.setChecked(True)
        self.collate.setToolTip("Print each copy in page order (1, 2, 3, 1, 2, 3) "
                                "instead of all page 1s first")
        self.copies.valueChanged.connect(lambda _v: self._changed())
        form.addRow("Copies:", _row(self.copies, self.collate))

        self.paper = QComboBox()
        self.paper.currentIndexChanged.connect(self._paper_changed)
        form.addRow("Paper:", self.paper)

        self.grayscale = QCheckBox("Print in grayscale (black and white)")
        self.grayscale.setChecked(bool(saved.get("grayscale")))
        self.save_ink = QCheckBox("Save ink/toner (prints lighter)")
        self.save_ink.setChecked(bool(saved.get("save_ink")))
        for check in (self.grayscale, self.save_ink):
            check.toggled.connect(lambda _c: self._changed())
            form.addRow("", check)
        return box

    def _pages_box(self, selected) -> QGroupBox:
        count = self.state.page_count
        box = QGroupBox("Pages to print")
        lay = QVBoxLayout(box)
        self.page_group = QButtonGroup(self)
        self.pages_all = QRadioButton(f"All {count} page{'s' if count != 1 else ''}")
        self.pages_current = QRadioButton(f"Current page ({self.state.current_page + 1})")
        self.pages_range = QRadioButton("Pages:")
        self.range_edit = QLineEdit(f"1-{count}")
        self.range_edit.setPlaceholderText("for example 1-3, 8")
        self.range_edit.textEdited.connect(lambda _t: (self.pages_range.setChecked(True), self._changed()))
        self.pages_selected = None
        options = [self.pages_all, self.pages_current]
        lay.addWidget(self.pages_all)
        lay.addWidget(self.pages_current)
        if len(selected) > 1:
            self.pages_selected = QRadioButton(f"Selected pages ({format_page_range(selected)})")
            self.pages_selected.setProperty("pages", selected)
            options.append(self.pages_selected)
            lay.addWidget(self.pages_selected)
        lay.addWidget(_row(self.pages_range, self.range_edit, stretch=False))
        options.append(self.pages_range)
        for button in options:
            self.page_group.addButton(button)
            button.toggled.connect(lambda on: on and self._changed())
        (self.pages_selected or self.pages_all).setChecked(True)
        self.range_error = QLabel("")
        self.range_error.setStyleSheet("color: #C62828;")
        self.range_error.hide()
        lay.addWidget(self.range_error)

        more = QFormLayout()
        self.subset = QComboBox()
        for label, value in (("All pages in the range", "all"), ("Odd pages only", "odd"),
                             ("Even pages only", "even")):
            self.subset.addItem(label, value)
        self.subset.currentIndexChanged.connect(lambda _i: self._changed())
        more.addRow("Odd or even:", self.subset)
        self.reverse = QCheckBox("Reverse pages (print the last page first)")
        self.reverse.toggled.connect(lambda _c: self._changed())
        more.addRow("", self.reverse)
        lay.addLayout(more)
        return box

    def _handling_box(self, saved) -> QGroupBox:
        box = QGroupBox("Page sizing && handling")
        lay = QVBoxLayout(box)
        segments = QHBoxLayout()
        segments.setSpacing(4)
        self.mode_group = QButtonGroup(self)
        self.mode_buttons = {}
        for key, label, tip in _MODES:
            button = QPushButton(label)
            button.setObjectName("Segment")
            button.setCheckable(True)
            button.setToolTip(tip)
            button.clicked.connect(lambda _c=False, k=key: self._mode_changed(k))
            self.mode_group.addButton(button)
            segments.addWidget(button)
            self.mode_buttons[key] = button
        lay.addLayout(segments)
        self.mode_stack = QStackedWidget()
        self.mode_stack.setObjectName("PrintModes")
        self.mode_stack.setStyleSheet("QStackedWidget#PrintModes { background: transparent; }")
        self.mode_stack.addWidget(self._size_page(saved))
        self.mode_stack.addWidget(self._poster_page(saved))
        self.mode_stack.addWidget(self._multiple_page(saved))
        self.mode_stack.addWidget(self._booklet_page(saved))
        lay.addWidget(self.mode_stack)

        form = QFormLayout()
        self.orientation = QComboBox()
        for label, value in (("Auto (turn each page to fit)", "auto"), ("Portrait", "portrait"),
                             ("Landscape", "landscape")):
            self.orientation.addItem(label, value)
        self.orientation.setCurrentIndex(max(0, self.orientation.findData(saved.get("orientation", "auto"))))
        self.orientation.currentIndexChanged.connect(lambda _i: self._orientation_changed())
        form.addRow("Orientation:", self.orientation)
        self.duplex = QCheckBox("Print on both sides of paper")
        self.duplex.setChecked(bool(saved.get("duplex")))
        self.duplex_edge = QComboBox()
        self.duplex_edge.addItem("Flip on long edge", "long")
        self.duplex_edge.addItem("Flip on short edge", "short")
        self.duplex_edge.setToolTip("Long edge suits normal documents; short edge suits "
                                    "booklets and pages read top to bottom like a calendar.")
        self.duplex_edge.setCurrentIndex(max(0, self.duplex_edge.findData(saved.get("duplex_edge", "long"))))
        self.duplex.toggled.connect(lambda _c: self._changed())
        self.duplex_edge.currentIndexChanged.connect(lambda _i: self._changed())
        form.addRow("", self.duplex)
        form.addRow("", self.duplex_edge)
        lay.addLayout(form)
        return box

    def _size_page(self, saved) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 4, 0, 4)
        self.size_group = QButtonGroup(self)
        self.size_buttons = {}
        self.custom_scale = QSpinBox()
        self.custom_scale.setRange(1, 1000)
        self.custom_scale.setSuffix(" %")
        self.custom_scale.setValue(int(saved.get("percent", 100)) if str(saved.get("percent", "")).isdigit() else 100)
        self.custom_scale.setAccessibleName("Print scale")
        self.custom_scale.valueChanged.connect(lambda _v: (self.size_buttons["custom"].setChecked(True),
                                                           self._changed()))
        for key, label, tip in (
                ("fit", "Fit", "Make each page as large as the printable area allows"),
                ("actual", "Actual size", "Print at the page's real size; parts outside the "
                                          "paper are cut off"),
                ("shrink", "Shrink oversized pages", "Actual size, but shrink pages that are "
                                                     "bigger than the paper"),
                ("custom", "Custom scale:", "Print at a percentage of the real size")):
            button = QRadioButton(label)
            button.setToolTip(tip)
            self.size_group.addButton(button)
            self.size_buttons[key] = button
            button.toggled.connect(lambda on: on and self._changed())
            lay.addWidget(_row(button, self.custom_scale) if key == "custom" else button)
        self.size_buttons.get(saved.get("sizing"), self.size_buttons["fit"]).setChecked(True)
        return page

    def _poster_page(self, saved) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(0, 4, 0, 4)
        self.tile_scale = QSpinBox()
        self.tile_scale.setRange(10, 1000)
        self.tile_scale.setSuffix(" %")
        self.tile_scale.setValue(int(saved.get("tile_percent", 100)))
        self.tile_scale.setToolTip("How big the poster is: 200 % prints each page twice as wide and tall")
        form.addRow("Tile scale:", self.tile_scale)
        self.overlap = QDoubleSpinBox()
        self.overlap.setRange(0.0, 2.0)
        self.overlap.setSingleStep(0.05)
        self.overlap.setDecimals(2)
        self.overlap.setSuffix(" in")
        self.overlap.setValue(float(saved.get("overlap_in", 0.0)))
        self.overlap.setToolTip("Repeat this much of the picture on neighboring sheets, "
                                "so they are easy to line up and tape")
        form.addRow("Overlap:", self.overlap)
        self.cut_marks = QCheckBox("Cut marks")
        self.labels = QCheckBox("Labels (file name and tile position)")
        self.large_only = QCheckBox("Tile only large pages")
        self.large_only.setToolTip("Pages that already fit on one sheet print normally")
        for check, key in ((self.cut_marks, "cut_marks"), (self.labels, "labels"),
                           (self.large_only, "large_only")):
            check.setChecked(bool(saved.get(key)))
            check.toggled.connect(lambda _c: self._changed())
            form.addRow("", check)
        self.tile_scale.valueChanged.connect(lambda _v: self._changed())
        self.overlap.valueChanged.connect(lambda _v: self._changed())
        return page

    def _multiple_page(self, saved) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(0, 4, 0, 4)
        self.per_sheet = QComboBox()
        for label, grid in _PER_SHEET:
            self.per_sheet.addItem(label, grid)
        self.cols = QSpinBox()
        self.cols.setRange(1, 8)
        self.rows = QSpinBox()
        self.rows.setRange(1, 8)
        grid = tuple(saved.get("per_sheet", (2, 1)))
        index = next((i for i, (_l, g) in enumerate(_PER_SHEET) if g == grid), None)
        self.per_sheet.setCurrentIndex(index if index is not None else len(_PER_SHEET) - 1)
        self.cols.setValue(grid[0] if len(grid) == 2 else 2)
        self.rows.setValue(grid[1] if len(grid) == 2 else 2)
        self.custom_grid = _row(self.cols, QLabel("across by"), self.rows, QLabel("down"))
        form.addRow("Pages per sheet:", self.per_sheet)
        form.addRow("", self.custom_grid)
        self.order = QComboBox()
        for label, value in _ORDERS:
            self.order.addItem(label, value)
        self.order.setCurrentIndex(max(0, self.order.findData(saved.get("order", "horizontal"))))
        form.addRow("Page order:", self.order)
        self.border = QCheckBox("Print page border")
        self.border.setChecked(bool(saved.get("border")))
        form.addRow("", self.border)
        self.per_sheet.currentIndexChanged.connect(lambda _i: self._changed())
        for spin in (self.cols, self.rows):
            spin.valueChanged.connect(lambda _v: self._changed())
        self.order.currentIndexChanged.connect(lambda _i: self._changed())
        self.border.toggled.connect(lambda _c: self._changed())
        return page

    def _booklet_page(self, saved) -> QWidget:
        page = QWidget()
        form = QFormLayout(page)
        form.setContentsMargins(0, 4, 0, 4)
        self.booklet_subset = QComboBox()
        for label, value in (("Both sides", "both"), ("Front side only", "front"),
                             ("Back side only", "back")):
            self.booklet_subset.addItem(label, value)
        self.booklet_subset.setToolTip("Without two-sided printing: print the fronts, put the "
                                       "stack back in the tray, then print the backs")
        self.booklet_subset.setCurrentIndex(max(0, self.booklet_subset.findData(saved.get("booklet_subset", "both"))))
        form.addRow("Booklet subset:", self.booklet_subset)
        self.binding = QComboBox()
        self.binding.addItem("Left (reads left to right)", "left")
        self.binding.addItem("Right (reads right to left)", "right")
        self.binding.setCurrentIndex(max(0, self.binding.findData(saved.get("binding", "left"))))
        form.addRow("Binding:", self.binding)
        form.addRow(_note("Two pages go on each side of a sheet. Print on both sides, flipping "
                          "on the short edge, then fold the stack in half."))
        self.booklet_subset.currentIndexChanged.connect(lambda _i: self._changed())
        self.binding.currentIndexChanged.connect(lambda _i: self._changed())
        return page

    def _content_box(self, saved) -> QGroupBox:
        box = QGroupBox("Comments && forms")
        form = QFormLayout(box)
        self.content = QComboBox()
        for label, value in _CONTENT:
            self.content.addItem(label, value)
        self.content.setCurrentIndex(max(0, self.content.findData(saved.get("content", "markups"))))
        self.content.setToolTip("Markups are comments, highlights, drawings and stamps. "
                                "Filled-in form fields always print.")
        self.content.currentIndexChanged.connect(lambda _i: self._changed())
        form.addRow("Print:", self.content)
        if hasattr(self.window_, "export_comment_summary"):
            summary = QPushButton("Summarize comments…")
            summary.setToolTip("Save a list of every comment, by page, to print or share")
            summary.clicked.connect(self.window_.export_comment_summary)
            form.addRow("", _row(summary))
        return box

    def _more_box(self, saved) -> QWidget:
        holder = QWidget()
        lay = QVBoxLayout(holder)
        lay.setContentsMargins(0, 0, 0, 0)
        self.more_toggle = QPushButton("More options")
        self.more_toggle.setCheckable(True)
        lay.addWidget(self.more_toggle, 0, Qt.AlignmentFlag.AlignLeft)
        box = QGroupBox("More options")
        form = QFormLayout(box)
        self.as_image = QCheckBox("Print as image")
        self.as_image.setToolTip("Sends each page as a picture. Try this if a page prints "
                                 "wrongly or a printer struggles with the file.")
        self.as_image.setChecked(bool(saved.get("as_image")))
        self.image_dpi = QComboBox()
        for label, dpi in (("150 dpi (faster)", 150), ("300 dpi", 300), ("600 dpi (sharpest)", 600)):
            self.image_dpi.addItem(label, dpi)
        self.image_dpi.setCurrentIndex(max(0, self.image_dpi.findData(int(saved.get("image_dpi", 300)))))
        form.addRow("", _row(self.as_image, self.image_dpi))
        self.page_info = QCheckBox("Page info at the bottom of each sheet")
        self.page_info.setToolTip("Prints the file name, page number and date and time "
                                  "in a thin strip under the page")
        self.page_info.setChecked(bool(saved.get("page_info")))
        form.addRow("", self.page_info)
        self.watermark = QLineEdit(str(get_settings().get("watermark_on_print", "")))
        self.watermark.setPlaceholderText("None")
        self.watermark.setToolTip("Printed diagonally across each sheet; the PDF is not changed. "
                                  "The default comes from Settings.")
        form.addRow("Watermark text:", self.watermark)
        self.as_image.toggled.connect(lambda _c: self._changed())
        self.image_dpi.currentIndexChanged.connect(lambda _i: self._changed())
        self.page_info.toggled.connect(lambda _c: self._changed())
        self.watermark.textChanged.connect(lambda _t: self._changed())
        box.setVisible(False)
        self.more_toggle.toggled.connect(box.setVisible)
        lay.addWidget(box)
        return holder

    def _fit_column(self) -> None:
        """Keep the settings column wide enough for every control, scroll bar included."""
        self._column.adjustSize()
        needed = (self._column.minimumSizeHint().width()
                  + self._scroll.verticalScrollBar().sizeHint().width() + 6)
        self._scroll.setMinimumWidth(max(410, needed))

    # ------------------------------------------------------------ state
    def _changed(self) -> None:
        if not self._ready:
            return
        self._sync_controls()
        self._refresh.start()

    def _sync_controls(self) -> None:
        self.collate.setEnabled(self.copies.value() > 1)
        self.custom_scale.setEnabled(self.size_buttons["custom"].isChecked())
        self.custom_grid.setVisible(self.per_sheet.currentData() is None)
        self.image_dpi.setEnabled(self.as_image.isChecked())
        self.duplex_edge.setEnabled(self.duplex.isChecked() and self.duplex.isEnabled())

    def _mode_changed(self, mode: str) -> None:
        keys = [key for key, _l, _t in _MODES]
        mode = mode if mode in keys else "size"
        self.mode_buttons[mode].setChecked(True)
        self.mode_stack.setCurrentIndex(keys.index(mode))
        # Size the box to the chosen mode's settings, not the tallest mode's.
        for index in range(self.mode_stack.count()):
            self.mode_stack.widget(index).setSizePolicy(
                QSizePolicy.Policy.Preferred,
                QSizePolicy.Policy.Preferred if index == keys.index(mode) else QSizePolicy.Policy.Ignored)
        self.mode_stack.adjustSize()
        if mode == "booklet" and self.duplex.isEnabled() and not self._booklet_seen:
            # Booklets are printed on both sides and flipped on the short edge.
            self._booklet_seen = True
            self.duplex.setChecked(True)
            self.duplex_edge.setCurrentIndex(self.duplex_edge.findData("short"))
        self._changed()

    def mode(self) -> str:
        return next(key for key, button in self.mode_buttons.items() if button.isChecked())

    def _printer_changed(self, apply_saved=None) -> None:
        from PyQt6.QtPrintSupport import QPrinter
        if self.printer_combo.isEnabled():
            self.printer.setPrinterName(self.printer_combo.currentText())
        info = self._info(self.printer)
        papers = list(info.supportedPageSizes()) if not info.isNull() else []
        if not papers:
            papers = [QPageSize(paper) for paper in _STANDARD_PAPERS]
        current = self.printer.pageLayout().pageSize()
        wanted = (apply_saved or {}).get("paper")
        self.paper.blockSignals(True)
        self.paper.clear()
        self._papers = papers
        chosen = 0
        for index, paper in enumerate(papers):
            self.paper.addItem(paper.name())
            if paper.name() == wanted or (wanted is None and paper.isEquivalentTo(current)):
                chosen = index
        self.paper.setCurrentIndex(chosen)
        self.paper.blockSignals(False)
        self._paper_changed(chosen)
        modes = list(info.supportedDuplexModes()) if not info.isNull() else []
        can_duplex = any(m not in (QPrinter.DuplexMode.DuplexNone,) for m in modes)
        self.duplex.setEnabled(can_duplex)
        self.duplex.setText("Print on both sides of paper" if can_duplex
                            else "Print on both sides (this printer can't)")
        self.duplex.setToolTip("" if can_duplex else "Choose a printer that prints on both sides, "
                               "or use Booklet ▸ Front side only, then Back side only.")
        if not can_duplex:
            self.duplex.setChecked(False)
        self._orientation_changed()

    def _paper_changed(self, index: int) -> None:
        if 0 <= index < len(getattr(self, "_papers", [])):
            self.printer.setPageSize(self._papers[index])
            self._changed()

    def _orientation_changed(self) -> None:
        self._apply_orientation()
        self._changed()

    def _apply_orientation(self) -> None:
        """Set the paper's orientation. In Auto, a booklet or a Multiple layout
        that reads best across the paper is printed landscape, as in Acrobat,
        so the preview shows the sheet the right way up."""
        value = self.orientation.currentData()
        landscape = value == "landscape"
        if value == "auto" and self._ready:
            mode = self.mode()
            if mode == "booklet":
                landscape = True
            elif mode == "multiple":
                self.printer.setPageOrientation(QPageLayout.Orientation.Portrait)
                try:
                    sheets = self.sheet_plan()[1]
                except Exception:
                    sheets = []
                landscape = bool(sheets) and sheets[0].rotated
        self.printer.setPageOrientation(QPageLayout.Orientation.Landscape if landscape
                                        else QPageLayout.Orientation.Portrait)

    def _page_setup(self) -> None:
        from PyQt6.QtPrintSupport import QPageSetupDialog
        if QPageSetupDialog(self.printer, self).exec():
            current = self.printer.pageLayout().pageSize()
            for index, paper in enumerate(self._papers):
                if paper.isEquivalentTo(current):
                    self.paper.blockSignals(True)
                    self.paper.setCurrentIndex(index)
                    self.paper.blockSignals(False)
            landscape = self.printer.pageLayout().orientation() == QPageLayout.Orientation.Landscape
            if landscape and self.orientation.currentData() != "landscape":
                self.orientation.setCurrentIndex(self.orientation.findData("landscape"))
            self._changed()

    def chosen_pages(self) -> list[int]:
        """0-based pages from "Pages to print" (before odd/even and reverse)."""
        count = self.state.page_count
        if self.pages_current.isChecked():
            return [self.state.current_page]
        if self.pages_selected is not None and self.pages_selected.isChecked():
            return list(self.pages_selected.property("pages"))
        if self.pages_range.isChecked():
            return print_layout.parse_page_range(self.range_edit.text(), count)
        return list(range(count))

    def options(self) -> PrintOptions:
        """The current choices. Raises ValueError when the page range is not valid."""
        mode = self.mode()
        sizing = next(key for key, button in self.size_buttons.items() if button.isChecked())
        grid = self.per_sheet.currentData() or (self.cols.value(), self.rows.value())
        orientation = self.orientation.currentData()
        return PrintOptions(
            sizing=sizing,
            percent=self.tile_scale.value() if mode == "poster" else self.custom_scale.value(),
            auto_rotate=orientation == "auto",
            content=self.content.currentData(),
            mode=mode,
            pages=tuple(self.chosen_pages()),
            subset=self.subset.currentData(),
            reverse=self.reverse.isChecked(),
            overlap=self.overlap.value() * 72,
            cut_marks=self.cut_marks.isChecked(),
            labels=self.labels.isChecked(),
            large_only=self.large_only.isChecked(),
            per_sheet=tuple(grid),
            order=self.order.currentData(),
            border=self.border.isChecked(),
            booklet_subset=self.booklet_subset.currentData(),
            binding=self.binding.currentData(),
            grayscale=self.grayscale.isChecked(),
            save_ink=self.save_ink.isChecked(),
            as_image=self.as_image.isChecked(),
            image_dpi=self.image_dpi.currentData(),
            page_info=self.page_info.isChecked(),
            watermark=self.watermark.text(),
        )

    # ------------------------------------------------------------ preview
    def _update_preview(self) -> None:
        try:
            self._last_good = self.options()
            self.range_error.hide()
        except ValueError as exc:
            self.range_error.setText(str(exc))
            self.range_error.show()
            self.print_button.setEnabled(False)
            return
        self._apply_orientation()
        self._update_summary(self._last_good)
        self.preview.updatePreview()

    def _paint_preview(self, printer) -> None:
        self.preview_errors.clear()
        _render(printer, self.state, self.preview_errors, self._last_good)

    def sheet_plan(self, options: PrintOptions | None = None):
        """(pages, sheets) for *options*, by default the dialog's current choices."""
        if options is None:
            try:
                options = self.options()
            except ValueError:
                options = self._last_good
        resolution = self.printer.resolution()
        rect = self.printer.pageLayout().paintRectPixels(resolution)
        doc = self.state.doc
        pages = print_layout.choose_pages([p for p in options.pages or ()
                                           if 0 <= p < self.state.page_count],
                                          options.subset, options.reverse)
        return pages, print_layout.plan(lambda i: (doc[i].rect.width, doc[i].rect.height), pages,
                                        rect.width(), rect.height(), resolution / 72, options)

    def _update_summary(self, options) -> None:
        pages, sheets = self.sheet_plan(options)
        if not sheets:
            self.summary.setText("Nothing to print: no pages match these choices.")
            self.print_button.setEnabled(False)
            return
        both = self.duplex.isChecked() and self.duplex.isEnabled()
        paper = math.ceil(len(sheets) / 2) if both else len(sheets)
        copies = self.copies.value()
        text = (f"{len(pages)} page{'s' if len(pages) != 1 else ''} on {paper} sheet"
                f"{'s' if paper != 1 else ''} of {self.paper.currentText()} paper"
                f"{', both sides' if both else ''}")
        if copies > 1:
            text += f", {copies} copies ({paper * copies} sheets in all)"
        self.summary.setText(text + ".")
        self.print_button.setEnabled(self.printer_combo.isEnabled())

    def _update_navigation(self) -> None:
        count = self.preview.pageCount()
        current = self.preview.currentPage()
        self.sheet_label.setText(f"Sheet {current} of {count}" if count else "No sheets")
        self.prev_sheet.setEnabled(current > 1)
        self.next_sheet.setEnabled(current < count)

    def _go_sheet(self, step: int) -> None:
        self.preview.setCurrentPage(self.preview.currentPage() + step)
        self._update_navigation()

    # ------------------------------------------------------------ print
    def _apply_printer(self) -> None:
        from PyQt6.QtPrintSupport import QPrinter
        self.printer.setCopyCount(self.copies.value())
        self.printer.setCollateCopies(self.collate.isChecked())
        both = self.duplex.isChecked() and self.duplex.isEnabled()
        edge = self.duplex_edge.currentData()
        self.printer.setDuplex(QPrinter.DuplexMode.DuplexNone if not both
                               else QPrinter.DuplexMode.DuplexShortSide if edge == "short"
                               else QPrinter.DuplexMode.DuplexLongSide)
        self.printer.setColorMode(QPrinter.ColorMode.GrayScale if self.grayscale.isChecked()
                                  else QPrinter.ColorMode.Color)

    def _remember(self, options: PrintOptions) -> None:
        saved = {key: value for key, value in asdict(options).items()
                 if key in ("mode", "sizing", "content", "order", "border", "booklet_subset",
                            "binding", "grayscale", "save_ink", "as_image", "image_dpi",
                            "page_info", "cut_marks", "labels", "large_only")}
        saved.update(printer=self.printer_combo.currentText(), paper=self.paper.currentText(),
                     percent=self.custom_scale.value(), tile_percent=self.tile_scale.value(),
                     overlap_in=self.overlap.value(), per_sheet=list(options.per_sheet),
                     orientation=self.orientation.currentData(), duplex=self.duplex.isChecked(),
                     duplex_edge=self.duplex_edge.currentData())
        try:
            get_settings().set("print_last", saved)
        except Exception:
            pass        # remembering choices must never stop a print

    def _print(self) -> None:
        try:
            options = self.options()
        except ValueError as exc:
            messages.report(self, "Print", "", exc)
            return
        if not self.sheet_plan(options)[1]:
            QMessageBox.information(self, "Print", "No pages match these choices, so there is "
                                                   "nothing to print.")
            return
        self._apply_orientation()
        self._apply_printer()
        self._remember(options)
        errors: list[str] = []
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            _render(self.printer, self.state, errors, options)
        finally:
            QApplication.restoreOverrideCursor()
        if errors:
            messages.report(self, "Print", "The document could not be printed.", errors[0])
            return
        self.accept()


def print_document(parent, state, selected_pages=None) -> None:
    if not state or not state.is_open:
        return
    try:
        from PyQt6.QtPrintSupport import QPrintPreviewWidget  # noqa: F401
    except Exception:
        QMessageBox.warning(parent, "Print", "Printing support is not available in this build.")
        return
    PrintDialog(parent, state, selected_pages).exec()
