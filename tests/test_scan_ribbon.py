"""Operate the real modal dialogs and workers behind the scan ribbon buttons."""
import time
import zlib

import fitz
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QLabel, QMessageBox, QToolButton

from app.security import redaction
from app.ui.job_progress import JobProgressDialog
from test_window_layout_state import qt_app, window


def scanned_sample(path):
    with fitz.open() as drawing:
        page = drawing.new_page(width=400, height=110)
        page.draw_rect(fitz.Rect(2, 2, 22, 22), fill=(0.2, 0.4, 1))
        page.insert_text((30, 68), "scan@example.com", fontsize=25)
        pixels = page.get_pixmap(matrix=fitz.Matrix(2, 2))
    with fitz.open() as pdf:
        page = pdf.new_page(width=400, height=110)
        # Several scanners embed the pixels inline without an image xref.
        prefix = (f"q 400 0 0 110 0 0 cm BI /W {pixels.width} /H {pixels.height} "
                  "/BPC 8 /CS /RGB /F [/AHx /Fl] ID\n").encode()
        stream = prefix + zlib.compress(pixels.samples).hex().encode() + b">\nEI Q"
        xref = pdf.get_new_xref()
        pdf.update_object(xref, "<<>>")
        pdf.update_stream(xref, stream)
        page.set_contents(xref)
        assert page.get_image_info() and not page.get_images()
        pdf.new_page().insert_text((36, 72), "desk@example.com")
        pdf.save(path)


def test_scan_tools_from_the_ribbon(window, qt_app, tmp_path, monkeypatch):
    source = tmp_path / "Scanned contact sheet.pdf"
    scanned_sample(source)
    win, _ = window({"check_for_updates": False})
    assert win.open_path(source)
    state = win.current_state()
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Discard)
    monkeypatch.setattr("app.ui.job_progress.SHOW_DELAY_MS", 0)
    messages = []
    for kind in ("information", "warning", "critical"):
        monkeypatch.setattr(QMessageBox, kind, lambda _, title, text, *args: messages.append((title, text)))

    # Keep QDialog.exec and its nested event loop. Replacing exec with an
    # immediate acceptance misses dialogs that disappear upon their first show.
    original_exec = QDialog.exec
    steps = []
    errors = []

    def operate(dialog):
        timer = QTimer(dialog)
        timer.setSingleShot(True)

        def click():
            try:
                title, button_name, inspect = steps.pop(0)
                assert dialog.windowTitle() == title
                assert dialog.isVisible() and QApplication.activeModalWidget() is dialog
                assert not any(d.isVisible() for d in win.findChildren(JobProgressDialog))
                if inspect:
                    inspect(dialog)
                box = dialog.findChild(QDialogButtonBox)
                button = next(b for b in box.buttons() if b.text().replace("&", "") == button_name)
                assert button.isVisible() and button.isEnabled()
                QTest.mouseClick(button, Qt.MouseButton.LeftButton)
            except Exception as exc:
                errors.append(exc)
                dialog.reject()

        timer.timeout.connect(click)
        timer.start(80)
        result = original_exec(dialog)
        timer.stop()
        return result

    monkeypatch.setattr(QDialog, "exec", operate)

    def run(tab, label, *dialogs):
        steps.extend(dialogs)
        win.select_ribbon_tab(tab)
        qt_app.processEvents()
        button = next(b for b in win.findChildren(QToolButton) if b.accessibleName() == label)
        assert button.isEnabled()
        if button.isVisible():
            QTest.mouseClick(button, Qt.MouseButton.LeftButton)
        else:
            # A narrow window folds the group into a dropdown named for it;
            # the command is one click away there.
            group = next(g for g in win.ribbon_stack.currentWidget().groups if button in g.buttons)
            assert group.collapsed_button.isVisible()
            group.collapsed_menu.aboutToShow.emit()
            assert button.defaultAction() in group.collapsed_menu.actions()
            button.defaultAction().trigger()
        deadline = time.monotonic() + 30
        while win._jobs and time.monotonic() < deadline:
            qt_app.processEvents()
            time.sleep(.01)
        qt_app.processEvents()
        assert not win._jobs
        if errors:
            raise errors[0]
        assert not messages, messages
        assert not steps, f"Dialogs closed before input or never appeared: {steps}"

    def initial_findings(dialog):
        assert dialog.table.rowCount() == 1
        assert any("Page 1 had no searchable text" in label.text() for label in dialog.findChildren(QLabel))

    def choose_scanned_email(dialog):
        assert dialog.table.rowCount() == 2
        for row in range(2):
            address = dialog.table.item(row, 3).text()
            assert address in ("desk@example.com", "scan@example.com")
            check = Qt.CheckState.Checked if address.startswith("scan@") else Qt.CheckState.Unchecked
            dialog.table.item(row, 0).setCheckState(check)

    choose_patterns = ("Find sensitive data", "Scan", None)
    cleanup_options = ("Clean scanned pages", "Prepare preview", None)
    run("Protect", "Find sensitive", choose_patterns, ("Review matches", "Cancel", initial_findings))
    run("Convert", "Clean scans", cleanup_options, ("Review scan cleanup", "Cancel", None))
    assert not state.is_modified
    run("Convert", "Clean scans", cleanup_options, ("Review scan cleanup", "Apply", None))
    assert len(set(state.doc[0].get_pixmap().pixel(10, 10))) == 1
    assert "desk@example.com" in state.doc[1].get_text()
    run("Convert", "Recognize text (OCR)", ("Recognize text", "Recognize text", None))
    assert "scan@example.com" in state.doc[0].get_text()
    run("Protect", "Find sensitive", choose_patterns, ("Review matches", "Mark selected", choose_scanned_email))
    assert redaction.count_pending(state) == 1
    assert state.undo() and redaction.count_pending(state) == 0
    assert state.redo()
    output = tmp_path / "Reviewed.pdf"
    state.save(output)
    with fitz.open(output) as reopened:
        assert "scan@example.com" in reopened[0].get_text()
        assert len(list(reopened[0].annots(types=[fitz.PDF_ANNOT_REDACT]))) == 1
        assert not list(reopened[1].annots() or [])


def test_ocr_picker_uses_bundled_models_with_read_only_profile(qt_app, monkeypatch):
    from app.tools import ocr_languages
    from app.ui.dialogs.ocr_dialog import OcrDialog

    def read_only():
        raise PermissionError("Read-only profile")

    monkeypatch.setattr(ocr_languages, "data_dir", read_only)
    dialog = OcrDialog()
    assert dialog.run_button.isEnabled()
    assert dialog.values()["language"] == "eng"


def test_sensitive_scan_skipped_pages_and_stale_results(window, make_pdf, monkeypatch):
    from app.security import redaction_patterns
    from app.state.document_job import JobResult

    win, _ = window({"check_for_updates": False})
    assert win.open_path(make_pdf(texts=("",)))
    state = win.current_state()
    messages = []
    monkeypatch.setattr(QMessageBox, "information", lambda _, title, text: messages.append(text))
    monkeypatch.setattr(QMessageBox, "warning", lambda _, title, text: messages.append(text))
    outcome = JobResult(payload=redaction_patterns.scan(state.doc))
    win._on_scan_done(state, state.revision, outcome)
    assert "Page 1 had no searchable text" in messages.pop()

    state.doc[0].insert_text((20, 40), "desk@example.com")
    state.mark_modified()
    revision = state.revision
    outcome = JobResult(payload=redaction_patterns.scan(state.doc))
    assert outcome.payload.findings
    state.doc[0].set_rotation(90)
    state.mark_modified()
    win._on_scan_done(state, revision, outcome)
    assert "changed during the scan" in messages.pop()
    assert redaction.count_pending(state) == 0
    state.mark_saved()
