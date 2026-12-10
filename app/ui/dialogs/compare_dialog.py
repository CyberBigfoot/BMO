"""A local visual workspace for comparing two PDF revisions."""
from __future__ import annotations

from pathlib import Path
from functools import partial
import fitz
from app.state.document_job import DocumentJob

from PyQt6.QtCore import Qt, QSizeF
from PyQt6.QtGui import QImage, QPainter
from PyQt6.QtWidgets import (
    QComboBox,
    QSpinBox,
    QDoubleSpinBox,
    QCheckBox,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.tools import compare as compare_tool
from app.ui.pdf_preview import PdfPagePreview
from app.ui import messages

_PDF_FILTER = "PDF documents (*.pdf);;All files (*.*)"
_REPORT_FILTER = (
    "HTML report (*.html);;CSV report (*.csv);;PDF summary (*.pdf)"
)


class CompareDialog(QDialog):
    """Compare local PDFs with linked page navigation and visual preview modes."""

    def __init__(self, parent=None, initial_a: str | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Compare PDFs")
        self.resize(1150, 780)
        self._job = None
        self._result: compare_tool.CompareResult | None = None
        self._paths = ("", "")
        self._preview_cache: dict[tuple[str, int], QImage] = {}

        lay = QVBoxLayout(self)
        self.path_a = self._file_row(lay, "Older version:", initial_a or "",
                                     "Choose the original PDF…")
        self.path_b = self._file_row(lay, "Newer version:", "",
                                     "Choose the changed PDF to check against it…")

        controls = QHBoxLayout()
        self.run_btn = QPushButton("Compare")
        self.run_btn.clicked.connect(self._run)
        controls.addWidget(self.run_btn)

        self.mode = QComboBox()
        self.mode.addItem("Side by side", "side_by_side")
        self.mode.addItem("Overlay", "overlay")
        self.mode.addItem("Difference", "difference")
        self.mode.setToolTip(
            "Overlay blends both revisions. Difference shows changed pixels on black.")
        self.mode.setEnabled(False)
        self.mode.currentIndexChanged.connect(self._refresh_preview)
        controls.addWidget(self.mode)

        self.export_btn = QPushButton("Export report…")
        self.export_btn.setEnabled(False)
        self.export_btn.clicked.connect(self._export_report)
        controls.addWidget(self.export_btn)
        controls.addStretch(1)
        # Fine-tuning stays out of the way until asked for, as in the OCR dialog.
        self.more = QPushButton("More options")
        self.more.setCheckable(True)
        self.more.setToolTip("Fine-tune what counts as a change")
        controls.addWidget(self.more)
        lay.addLayout(controls)

        self.filters_box = QWidget()
        filters = QHBoxLayout(self.filters_box)
        filters.setContentsMargins(0, 0, 0, 0)
        self.margin = QSpinBox()
        self.margin.setRange(0, 144)
        self.margin.setSuffix(" pt")
        self.margin.setAccessibleName("Ignore top and bottom margins")
        self.margin.setToolTip("Skip this much at the top and bottom of every page, "
                               "such as headers, footers and page numbers. 72 pt is one inch.")
        filters.addWidget(QLabel("Skip at top and bottom:"))
        filters.addWidget(self.margin)
        self.tolerance = QSpinBox()
        self.tolerance.setRange(0, 255)
        self.tolerance.setValue(18)
        self.tolerance.setAccessibleName("Pixel channel tolerance")
        self.tolerance.setToolTip("How different a color must be to count as changed. "
                                  "Raise it if scans or re-exports show noise everywhere.")
        filters.addWidget(QLabel("Color tolerance:"))
        filters.addWidget(self.tolerance)
        self.minimum = QDoubleSpinBox()
        self.minimum.setRange(0, 10)
        self.minimum.setDecimals(2)
        self.minimum.setSuffix(" %")
        self.minimum.setAccessibleName("Ignore changed pixel percentage below")
        self.minimum.setToolTip("Pages where less than this share of the page changed are "
                                "listed as unchanged.")
        filters.addWidget(QLabel("Ignore changes smaller than:"))
        filters.addWidget(self.minimum)
        self.whitespace = QCheckBox("Ignore spacing in the text report")
        filters.addWidget(self.whitespace)
        filters.addStretch(1)
        self.filters_box.setVisible(False)
        self.more.toggled.connect(self.filters_box.setVisible)
        lay.addWidget(self.filters_box)

        self.summary = QLabel("Choose two local PDFs to compare.")
        self.summary.setObjectName("Muted")
        lay.addWidget(self.summary)

        split = QSplitter(Qt.Orientation.Horizontal)
        self.page_list = QListWidget()
        self.page_list.setMinimumWidth(210)
        self.page_list.setToolTip("Compared pages. Changed pages appear first.")
        self.page_list.setAccessibleName("Compared pages")
        self.page_list.currentItemChanged.connect(self._on_page_selected)
        self.page_list.itemActivated.connect(lambda item: self._on_page_selected(item, None))
        split.addWidget(self.page_list)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_visual_tab(), "Visual compare")
        self.report = QTextBrowser()
        self.report.setOpenExternalLinks(False)
        self.tabs.addTab(self.report, "Text report")
        self.view = self.report
        split.addWidget(self.tabs)
        split.setStretchFactor(1, 1)
        split.setSizes([240, 780])
        lay.addWidget(split, 1)
        from app.ui.dialogs.responsive import fit_dialog
        fit_dialog(self)

    def _file_row(self, parent_lay, label: str, value: str, placeholder: str = "") -> QLineEdit:
        row = QHBoxLayout()
        text = QLabel(label)
        text.setMinimumWidth(110)
        edit = QLineEdit(value)
        edit.setPlaceholderText(placeholder or label)
        browse = QPushButton("Browse…")
        browse.clicked.connect(lambda: self._browse(edit))
        row.addWidget(text)
        row.addWidget(edit, 1)
        row.addWidget(browse)
        parent_lay.addLayout(row)
        return edit

    def _build_visual_tab(self) -> QWidget:
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(0, 0, 0, 0)
        self.preview_caption = QLabel("Select a compared page to inspect it.")
        self.preview_caption.setWordWrap(True)
        self.preview_caption.setObjectName("Muted")
        lay.addWidget(self.preview_caption)

        self.preview_host = QWidget()
        self.preview_layout = QHBoxLayout(self.preview_host)
        self.preview_layout.setContentsMargins(12, 12, 12, 12)
        self.preview_layout.setSpacing(12)

        self.left_column, self.left_heading, self.left_preview = self._preview_column(
            "Older version")
        self.right_column, self.right_heading, self.right_preview = self._preview_column(
            "Newer version")
        self.preview_layout.addWidget(self.left_column)
        self.preview_layout.addWidget(self.right_column)
        lay.addWidget(self.preview_host, 1)
        return tab

    @staticmethod
    def _preview_column(title: str) -> tuple[QWidget, QLabel, PdfPagePreview]:
        column = QWidget()
        lay = QVBoxLayout(column)
        lay.setContentsMargins(0, 0, 0, 0)
        heading = QLabel(title)
        heading.setAlignment(Qt.AlignmentFlag.AlignCenter)
        preview = PdfPagePreview()
        preview.setAccessibleName(title + " comparison preview")
        lay.addWidget(heading)
        lay.addWidget(preview, 1)
        return column, heading, preview

    def _browse(self, edit: QLineEdit) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose PDF", "", _PDF_FILTER)
        if path:
            edit.setText(path)

    def _run(self) -> None:
        if self._job and self._job.isRunning():
            self._job.cancel()
            self.summary.setText("Cancelling comparison…")
            return
        a, b = self.path_a.text().strip(), self.path_b.text().strip()
        if not a or not b:
            QMessageBox.information(self, "Compare PDFs", "Choose both PDF files first.")
            return
        if not Path(a).exists() or not Path(b).exists():
            QMessageBox.warning(self, "Compare PDFs", "One of the files could not be found.")
            return
        options = dict(margin=self.margin.value(), tolerance=self.tolerance.value(),
                       minimum_ratio=self.minimum.value()/100, ignore_whitespace=self.whitespace.isChecked())
        self._pending_paths = (a, b)
        self._job = DocumentJob(0, None, None, partial(compare_tool.compare_work,
                                 path_a=a, path_b=b, options=options), parent=self)
        self._job.progressed.connect(lambda done, total, label: self.summary.setText(f"{label}: {done}/{total}"))
        self._job.completed.connect(self._completed)
        self.run_btn.setText("Cancel")
        self.summary.setText("Aligning document pages…")
        self._job.start()

    def _completed(self, revision, outcome):
        self.run_btn.setText("Compare")
        if not outcome.ok:
            self.summary.setText("Comparison cancelled." if outcome.cancelled else outcome.message)
            return
        result = outcome.payload
        a, b = self._pending_paths
        self._result = result
        self._paths = (a, b)
        self._preview_cache.clear()
        self.mode.setEnabled(True)
        self.export_btn.setEnabled(True)
        self.summary.setText(
            f"{result.pages_a} vs {result.pages_b} pages · "
            f"{result.changed_count} page(s) differ")
        self.report.setHtml(compare_tool.diff_html(result, Path(a).name, Path(b).name))
        self._populate_pages()

    def _populate_pages(self) -> None:
        self.page_list.clear()
        if self._result is None:
            return
        ordered = self._result.changed_pages + [
            diff for diff in self._result.diffs if diff.same
        ]
        for diff in ordered:
            if diff.same:
                detail = "identical"
            else:
                changes: list[str] = []
                if diff.text_changed:
                    changes.append("text")
                if diff.visual_changed:
                    changes.append("visual")
                detail = " + ".join(changes) or diff.status
            item = QListWidgetItem(f"{diff.label}  ·  {diff.status} ({detail})")
            item.setData(Qt.ItemDataRole.UserRole, diff)
            item.setToolTip(f"{diff.label}: {detail}")
            self.page_list.addItem(item)

        if self.page_list.count():
            self.page_list.setCurrentRow(0)
        else:
            self.preview_caption.setText("Neither PDF contains pages to compare.")
            self._set_preview(self.left_preview, None, "No preview")
            self._set_preview(self.right_preview, None, "No preview")

    def _on_page_selected(
        self,
        item: QListWidgetItem | None,
        _previous: QListWidgetItem | None = None,
    ) -> None:
        if item is None:
            return
        diff = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(diff, compare_tool.PageDiff):
            self._refresh_preview(diff)

    def _refresh_preview(self, selected=None) -> None:
        if self._result is None:
            return
        if isinstance(selected, compare_tool.PageDiff):
            diff = selected
        else:
            item = self.page_list.currentItem()
            diff = item.data(Qt.ItemDataRole.UserRole) if item else None
        if not isinstance(diff, compare_tool.PageDiff):
            return

        image_a = self._page_image(self._paths[0], diff.a_page, self._result.pages_a, diff.a_changes if self.mode.currentData() == "side_by_side" else ())
        image_b = self._page_image(self._paths[1], diff.b_page, self._result.pages_b, diff.b_changes if self.mode.currentData() == "side_by_side" else ())
        mode = self.mode.currentData()
        changes: list[str] = []
        if diff.text_changed:
            changes.append("text")
        if diff.visual_changed:
            changes.append("visual")
        description = "identical" if not changes else " + ".join(changes) + " difference"

        if mode == "side_by_side":
            self.left_column.show()
            self.right_column.show()
            self.left_heading.setText("Older version")
            self.right_heading.setText("Newer version")
            self._set_preview(
                self.left_preview, image_a,
                "This page is not present in the original PDF.",
                self._zoom_renderer(self._paths[0], diff.a_page, image_a, diff.a_changes))
            self._set_preview(
                self.right_preview, image_b,
                "This page is not present in the revised PDF.",
                self._zoom_renderer(self._paths[1], diff.b_page, image_b, diff.b_changes))
            self.preview_caption.setText(
                f"{diff.label}: {description}. Select Overlay or Difference "
                "to inspect the revisions in one view.")
        else:
            combined = self._combined_image(image_a, image_b, mode)
            self.left_column.show()
            self.right_column.hide()
            self.left_heading.setText("Overlay" if mode == "overlay" else "Difference")
            absent = "This page exists in only one PDF."
            render_a = self._zoom_renderer(self._paths[0], diff.a_page, image_a)
            render_b = self._zoom_renderer(self._paths[1], diff.b_page, image_b)
            def render_combined(scale):
                return self._combined_image(render_a(scale) if render_a else None,
                                            render_b(scale) if render_b else None, mode)
            self._set_preview(self.left_preview, combined, absent, render_combined)
            if mode == "difference":
                self.preview_caption.setText(
                    f"{diff.label}: {description}. Black pixels are unchanged; "
                    "bright pixels mark visual differences.")
            else:
                self.preview_caption.setText(
                    f"{diff.label}: {description}. Original and revised pages "
                    "are blended together.")

    def _page_image(self, path: str, page: int, page_count: int, changes=()) -> QImage | None:
        if not path or page is None or page > page_count:
            return None
        key = (path, page, changes)
        if key in self._preview_cache:
            return self._preview_cache[key]
        try:
            image = QImage.fromData(
                compare_tool.render_page_png(path, page, max_dimension=1100, changes=changes), "PNG")
        except Exception:
            return None
        if image.isNull():
            return None
        if len(self._preview_cache) >= 16:
            self._preview_cache.pop(next(iter(self._preview_cache)))
        self._preview_cache[key] = image
        return image

    @staticmethod
    def _zoom_renderer(path, page_number, image, changes=()):
        if image is None or image.isNull() or page_number is None:
            return None
        width = image.width()
        def render(scale):
            with compare_tool._open_pdf(path) as doc:
                page = doc[page_number-1]
                for rect in changes:
                    page.add_highlight_annot(fitz.Rect(rect))
                factor = scale * width / page.rect.width
                pix = page.get_pixmap(matrix=fitz.Matrix(factor, factor), colorspace=fitz.csRGB, alpha=False)
                return QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format.Format_RGB888).copy()
        return render

    @staticmethod
    def _set_preview(preview: PdfPagePreview, image: QImage | None, empty_text: str, renderer=None) -> None:
        if image is None or image.isNull():
            preview.clear(empty_text)
            return
        if renderer:
            preview.set_renderer(QSizeF(image.size()), renderer)
        else:
            preview.set_image(image)

    @staticmethod
    def _combined_image(
        image_a: QImage | None,
        image_b: QImage | None,
        mode: str,
    ) -> QImage | None:
        if image_a is None:
            return image_b
        if image_b is None:
            return image_a
        width = max(image_a.width(), image_b.width())
        height = max(image_a.height(), image_b.height())

        def centered(image: QImage) -> QImage:
            canvas = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
            canvas.fill(Qt.GlobalColor.white)
            painter = QPainter(canvas)
            painter.drawImage((width - image.width()) // 2,
                              (height - image.height()) // 2, image)
            painter.end()
            return canvas

        a, b = centered(image_a), centered(image_b)
        output = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
        if mode == "difference":
            output.fill(Qt.GlobalColor.black)
            painter = QPainter(output)
            painter.drawImage(0, 0, a)
            painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Difference)
            painter.drawImage(0, 0, b)
        else:
            output.fill(Qt.GlobalColor.white)
            painter = QPainter(output)
            painter.setOpacity(0.5)
            painter.drawImage(0, 0, a)
            painter.drawImage(0, 0, b)
        painter.end()
        return output

    def _export_report(self) -> None:
        if self._result is None:
            return
        target, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Export comparison report",
            "comparison-report.html",
            _REPORT_FILTER,
        )
        if not target:
            return
        path = Path(target)
        if not path.suffix:
            if "CSV" in selected_filter:
                path = path.with_suffix(".csv")
            elif "PDF" in selected_filter:
                path = path.with_suffix(".pdf")
            else:
                path = path.with_suffix(".html")
        try:
            compare_tool.export_report(
                self._result, path, Path(self._paths[0]).name, Path(self._paths[1]).name)
        except Exception as exc:
            messages.report(self, "Compare PDFs", "Couldn't save the report.", exc, "critical")
            return
        QMessageBox.information(self, "Compare PDFs", f"Report exported to:\n{path}")

    def done(self, result):
        if self._job and self._job.isRunning():
            self._job.cancel()
            if not self._job.wait(5000):
                self.summary.setText("Waiting for comparison to stop…")
                return
        super().done(result)
