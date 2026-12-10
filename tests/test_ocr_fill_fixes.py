"""OCR on mixed pages and useful filling workflows for flat PDFs."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from types import SimpleNamespace
import fitz
import pytest
from PyQt6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLabel, QLineEdit, QPushButton, QWidget
from app.editor.forms_controller import FormsController
from app.tools.ocr import ocr_to_bytes
from app.state.document_job import DocumentJob
from app.ui.dialogs.ocr_dialog import OcrDialog


@pytest.fixture
def qt_app():
    return QApplication.instance() or QApplication([])


def _mixed_pdf():
    with fitz.open() as picture:
        p = picture.new_page(width=500, height=200)
        p.insert_text((40, 90), "Scanned invoice total 12345", fontsize=22)
        image = p.get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes("png")
    source = fitz.open()
    p = source.new_page()
    p.insert_text((40, 50), "Existing reference ABC987", fontsize=18)
    p.insert_image(fitz.Rect(40, 100, 540, 300), stream=image)
    return source


def test_ocr_mixed_page_keeps_existing_text_without_duplicate_and_appearance():
    with _mixed_pdf() as source:
        before = source[0].get_pixmap().samples
        data, count = ocr_to_bytes(source, dpi=150)
    with fitz.open(stream=data, filetype="pdf") as out:
        text = out[0].get_text()
        assert count == 1 and "invoice total 12345" in text
        assert text.count("ABC987") == 1
        # MuPDF can round existing glyph antialiasing by one intensity level
        # when a page's contents are wrapped to append the invisible overlay.
        after = out[0].get_pixmap().samples
        assert len(after) == len(before)
        assert max(abs(a-b) for a, b in zip(after, before)) <= 1
        repeated, count = ocr_to_bytes(out, dpi=150)
        assert count == 0


def test_ocr_empty_page_does_not_report_searchable():
    with fitz.open() as source:
        source.new_page()
        data, count = ocr_to_bytes(source, dpi=150)
        assert data and count == 0


def test_ocr_skip_remains_an_explicit_option():
    with _mixed_pdf() as source:
        data, count = ocr_to_bytes(source, dpi=150, skip_text_pages=True)
    with fitz.open(stream=data, filetype="pdf") as out:
        assert count == 0 and "invoice" not in out[0].get_text()


def test_ocr_dialog_defaults_to_include_mixed_pages(qt_app):
    dialog = OcrDialog()
    assert dialog.run_button.isEnabled()
    assert dialog.values()["language"] == "eng"
    assert not dialog.values()["skip_text_pages"]


def _host(state):
    host = QWidget()
    host.current_state = lambda: state
    host.actions = []
    host.set_tool = lambda tool: host.actions.append(tool)
    host.start_add_field = lambda kind: host.actions.append(kind)
    host.status = SimpleNamespace(showMessage=lambda *args: None)
    return host


@pytest.mark.parametrize("choice,expected", [("Type on this form", "textbox"), ("Add a fillable text field", "text")])
def test_flat_form_has_working_actions_without_modifying_document(qt_app, make_state, monkeypatch, choice, expected):
    state = make_state()
    before, revision = state.snapshot(), state.revision
    host = _host(state)
    def execute(dialog):
        dialog.show(); qt_app.processEvents()
        assert any("no fillable fields" in label.text() and label.isVisible() for label in dialog.findChildren(QLabel))
        button = next(b for b in dialog.findChildren(QPushButton) if b.text() == choice)
        assert button.isVisible()
        button.click()
        return dialog.result()
    monkeypatch.setattr(QDialog, "exec", execute)
    FormsController(host).fill()
    assert host.actions == [expected]
    assert state.revision == revision and state.snapshot() == before


def test_fillable_form_displays_and_saves_fields(qt_app, make_state, monkeypatch):
    state = make_state()
    widget = fitz.Widget()
    widget.field_name = "Full name"
    widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
    widget.rect = fitz.Rect(72, 150, 300, 180)
    state.doc[0].add_widget(widget)
    host = _host(state)
    def execute(dialog):
        dialog.show(); qt_app.processEvents()
        field = next(c for c in dialog.findChildren(QLineEdit) if c.accessibleName() == "Full name")
        assert field.isVisible() and field.height() > 10
        field.setText("Ada Lovelace")
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Apply).click()
        return dialog.result()
    monkeypatch.setattr(QDialog, "exec", execute)
    FormsController(host).fill()
    assert next(state.doc[0].widgets()).field_value == "Ada Lovelace"
    assert state.undo()
    assert not next(state.doc[0].widgets()).field_value


def test_worker_import_failure_is_reported(qt_app, monkeypatch):
    import builtins
    real_import = builtins.__import__
    def importing(name, *args, **kwargs):
        if name == "app.state.process_worker":
            raise ImportError("Missing worker dependency")
        return real_import(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", importing)
    result = []
    job = DocumentJob(0, None, None, lambda *args: None)
    job.completed.connect(lambda revision, outcome: result.append(outcome))
    job.run()
    assert len(result) == 1 and not result[0].ok
    assert "Missing worker dependency" in result[0].message
