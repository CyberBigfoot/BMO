"""Full-window tools expose readable, resizable, read-only PDF previews."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
import pytest
from PyQt6.QtCore import QEvent, QPoint, QPointF, Qt
from PyQt6.QtGui import QMouseEvent, QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QListWidget, QWidget

from app.ui.pdf_preview import PdfPagePreview
from app.ui.dialogs.pdf_preview_dialog import PdfPreviewDialog
from app.ui.dialogs.content_edit_dialog import ContentEditDialog
from app.editor.forms_controller import FormsController


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def sample_pdf(rotation=0):
    with fitz.open() as doc:
        page = doc.new_page(width=612, height=792)
        page.insert_text((48, 60), "Review these fields", fontsize=18)
        page.insert_text((48, 105), "Name", fontsize=10)
        page.draw_rect((125, 85, 385, 110))
        page.insert_text((48, 155), "Approved", fontsize=10)
        page.draw_rect((125, 140, 139, 154))
        page.set_rotation(rotation)
        doc.new_page(width=612, height=792).insert_text((48, 70), "Second page")
        return doc.tobytes()


def settle(app):
    app.processEvents()
    QTest.qWait(220)
    app.processEvents()


def test_preview_zoom_rerenders_and_allows_pan_wheel_and_fit(app):
    preview = PdfPagePreview()
    preview.resize(450, 570)
    preview.set_pdf(sample_pdf())
    preview.show()
    settle(app)
    try:
        fit_width = preview.pixmap().width()
        preview.percent.setValue(200)
        settle(app)
        assert preview.mode == "custom" and preview.zoom == 2
        assert preview.pixmap().width() > fit_width * 2, (preview.message.text(), preview.timer.isActive(), preview._render_key)
        bar = preview.view.verticalScrollBar()
        assert bar.maximum() > 0
        bar.setValue(bar.maximum() // 2)
        before = bar.value()
        viewport = preview.view.viewport()
        start = viewport.rect().center()
        end = start + QPoint(0, -70)
        QTest.mousePress(viewport, Qt.MouseButton.LeftButton, pos=start)
        event = QMouseEvent(QEvent.Type.MouseMove, QPointF(end), QPointF(viewport.mapToGlobal(end)),
                           Qt.MouseButton.NoButton, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
        QApplication.sendEvent(viewport, event)
        QTest.mouseRelease(viewport, Qt.MouseButton.LeftButton, pos=end)
        assert bar.value() > before
        event = QWheelEvent(QPointF(start), QPointF(viewport.mapToGlobal(start)), QPoint(), QPoint(0, 120),
                            Qt.MouseButton.NoButton, Qt.KeyboardModifier.ControlModifier,
                            Qt.ScrollPhase.NoScrollPhase, False)
        QApplication.sendEvent(viewport, event)
        assert preview.zoom == 2.5
        preview.fit_width_button.click()
        settle(app)
        assert preview.mode == "width"
        assert preview.view.horizontalScrollBar().maximum() == 0
        preview.fit_page_button.click()
        settle(app)
        assert preview.view.verticalScrollBar().maximum() == 0
        zoom = preview.zoom
        preview.resize(750, 820)
        settle(app)
        assert preview.zoom > zoom
    finally:
        preview.close()


def test_large_page_zoom_has_bounded_raster_memory(app):
    with fitz.open() as doc:
        doc.new_page(width=3000, height=4000)
        data = doc.tobytes()
    preview = PdfPagePreview()
    preview.set_pdf(data)
    preview.set_zoom(8)
    preview.render_now()
    assert preview.pixmap().width()*preview.pixmap().height() <= preview.MAX_RENDER_PIXELS + 10000
    assert preview.view.sceneRect().width() == 3000
    preview.close()


def test_render_failure_clears_previous_page_image(app):
    preview = PdfPagePreview()
    preview.set_pdf(sample_pdf())
    assert not preview.pixmap().isNull()
    def fail(scale):
        raise ValueError("Could not read this page")
    preview.set_renderer(preview._size, fail)
    assert preview.pixmap().isNull()
    assert "Could not read this page" in preview.message.text()
    preview.close()


def test_detection_without_candidates_still_has_zoomable_page(app, make_state, monkeypatch):
    state = make_state()
    data, revision = state.snapshot(), state.revision
    host = QWidget()
    host.current_state = lambda: state
    def execute(dialog):
        assert dialog.findChild(QListWidget).count() == 0
        preview = dialog.findChild(PdfPagePreview)
        assert preview.percent.isEnabled()
        preview.set_zoom(2)
        preview.render_now()
        assert not preview.pixmap().isNull()
        dialog.reject()
        return dialog.result()
    monkeypatch.setattr(QDialog, "exec", execute)
    FormsController(host).detect()
    assert state.snapshot() == data and state.revision == revision
    host.close()


@pytest.mark.parametrize("rotation", [0, 90])
def test_detection_zoom_and_resize_do_not_modify_candidates_or_pdf(app, make_state, monkeypatch, rotation):
    state = make_state()
    state.load_bytes(sample_pdf(rotation))
    data, revision = state.snapshot(), state.revision
    host = QWidget()
    host.current_state = lambda: state
    def execute(dialog):
        preview = dialog.findChild(PdfPagePreview)
        listing = dialog.findChild(QListWidget)
        assert listing.count() == 2
        assert dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
        assert dialog.isSizeGripEnabled()
        dialog.show()
        settle(app)
        preview.percent.setValue(250)
        settle(app)
        listing.setCurrentRow(1)
        assert preview.zoom == 2.5
        assert all(listing.item(i).checkState() == Qt.CheckState.Checked for i in range(2))
        assert state.revision == revision and state.snapshot() == data
        assert preview.view.sceneRect().width() == (792 if rotation else 612)
        dialog.showMaximized()
        settle(app)
        assert dialog.isMaximized()
        assert preview.zoom == 2.5
        listing.item(1).setCheckState(Qt.CheckState.Unchecked)
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Apply).click()
        return dialog.result()
    monkeypatch.setattr(QDialog, "exec", execute)
    FormsController(host).detect()
    assert len(list(state.doc[0].widgets())) == 1
    assert state.undo()
    assert not list(state.doc[0].widgets())
    with fitz.open(stream=data, filetype="pdf") as original:
        assert state.doc[0].get_pixmap().samples == original[0].get_pixmap().samples
    host.close()


def test_before_after_preserves_zoom_across_page_changes_and_grows(app):
    data = sample_pdf()
    dialog = PdfPreviewDialog(data, data, "Review", "Check the result")
    dialog.show()
    settle(app)
    try:
        assert dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
        left, right = dialog.images
        left.set_zoom(2)
        right.set_zoom(1.5)
        dialog.page.setValue(2)
        settle(app)
        assert left.zoom == 2 and right.zoom == 1.5
        assert not left.pixmap().isNull() and not right.pixmap().isNull()
        left.fit_page()
        before = left.zoom
        dialog.showMaximized()
        settle(app)
        assert left.zoom >= before
        dialog.reject()
        assert dialog._documents == (data, data)
    finally:
        dialog.close()


def test_image_edit_preview_keeps_zoom_when_result_changes(app):
    from app.editor.content_editor import image_at
    with fitz.open() as doc:
        page = doc.new_page()
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 30), False)
        pix.clear_with(160)
        page.insert_image((70, 150, 190, 240), pixmap=pix)
        info = image_at(page, (100, 180))
        data = doc.tobytes()
    dialog = ContentEditDialog(data, 0, info, "image")
    dialog.show()
    settle(app)
    try:
        dialog.preview.set_zoom(2)
        dialog.geometry_inputs[0].setValue(90)
        dialog._preview()
        assert dialog.output
        assert dialog.preview.zoom == 2
        assert dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
        assert dialog.preview.pixmap().width() > 1000
    finally:
        dialog.close()


def test_compare_zoom_retains_modes_and_sharp_details(app, tmp_path):
    from app.ui.dialogs.compare_dialog import CompareDialog
    from app.tools.compare import compare
    paths = [tmp_path / name for name in ("a.pdf", "b.pdf")]
    for path in paths:
        path.write_bytes(sample_pdf())
    dialog = CompareDialog()
    dialog._paths = tuple(str(path) for path in paths)
    dialog._result = compare(*paths)
    dialog._populate_pages()
    dialog.show()
    settle(app)
    try:
        original_width = dialog.left_preview.pixmap().width()
        dialog.left_preview.set_zoom(2)
        dialog.left_preview.render_now()
        assert dialog.left_preview.pixmap().width() > original_width * 2
        dialog.mode.setCurrentIndex(2)
        assert dialog.right_column.isHidden()
        assert dialog.left_preview.zoom == 2
        assert not dialog.left_preview.pixmap().isNull()
        dialog.mode.setCurrentIndex(0)
        assert not dialog.right_column.isHidden()
        assert dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
    finally:
        dialog.close()
