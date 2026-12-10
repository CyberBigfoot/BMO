"""Exercise the real OCR action and render form/icon UI using synthetic PDFs."""
import argparse
import json
import multiprocessing
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(output):
    import fitz
    from PyQt6.QtCore import QCoreApplication, QEvent, QEventLoop, QTimer
    from PyQt6.QtGui import QFontDatabase
    from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox
    from app.main_window import MainWindow
    from app.ui import theme
    from app.ui.dialogs.ocr_dialog import OcrDialog

    app = QApplication([])
    for name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf"):
        QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"])/"Fonts"/name))
    theme.apply_theme(app, "dark", 100)
    with fitz.open() as picture:
        p = picture.new_page(width=500, height=200)
        p.insert_text((40, 90), "Scanned invoice total 12345", fontsize=22)
        image = p.get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes("png")
    with fitz.open() as doc:
        p = doc.new_page()
        p.insert_text((40, 50), "Existing reference ABC987", fontsize=18)
        p.insert_image(fitz.Rect(40, 100, 540, 300), stream=image)
        doc.save(output/"mixed-ocr-input.pdf")
        w = fitz.Widget()
        w.field_name = "Full name"
        w.field_type = fitz.PDF_WIDGET_TYPE_TEXT
        w.field_value = "Ada Lovelace"
        w.rect = fitz.Rect(60, 330, 400, 360)
        p.add_widget(w)
        doc.save(output/"fillable-input.pdf")
    window = MainWindow()
    window.resize(1366, 768)
    window.show()
    window.open_path(output/"mixed-ocr-input.pdf")
    window.select_ribbon_tab("Forms")
    app.processEvents()
    window.title_bar.grab().save(str(output/"title-bar.png"))
    report = {"errors": []}
    original_exec = QDialog.exec
    capture_name = "flat-form"
    def capture(dialog):
        dialog.show(); app.processEvents()
        dialog.grab().save(str(output/f"{capture_name}.png"))
        dialog.hide()
        return QDialog.DialogCode.Accepted if isinstance(dialog, OcrDialog) else QDialog.DialogCode.Rejected
    QDialog.exec = capture
    QMessageBox.critical = lambda parent, title, text, *args: report["errors"].append(text)
    QMessageBox.information = lambda parent, title, text, *args: report["errors"].append(text)
    try:
        window.form_commands.fill()
        capture_name = "ocr-options"
        window.ocr_document()
        loop = QEventLoop()
        results = []
        job = window._jobs[-1]
        job.completed.connect(lambda revision, result: (results.append(result), loop.quit()))
        QTimer.singleShot(30000, loop.quit)
        loop.exec()
        assert results and results[0].ok, report["errors"] or "OCR action did not complete"
        state = window.current_state()
        text = state.doc[0].get_text()
        assert "invoice total 12345" in text and text.count("ABC987") == 1
        assert state.undo() and "invoice" not in state.doc[0].get_text()
        assert state.redo() and "invoice total 12345" in state.doc[0].get_text()
        state.save(output/"ocr-result.pdf")
        report["ocr_action_with_worker_apply_undo_redo"] = True
        window.open_path(output/"fillable-input.pdf")
        capture_name = "fillable-form"
        window.form_commands.fill()
        report["form_and_brand_captures"] = True
    finally:
        QDialog.exec = original_exec
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()
    (output/"ui-check.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    with tempfile.TemporaryDirectory(prefix="bmo-ocr-forms-profile-") as profile:
        os.environ["APPDATA"] = profile
        os.environ["PROGRAMDATA"] = profile
        policy = Path(profile)/"BMO/policy.json"
        policy.parent.mkdir()
        policy.write_text('{"check_for_updates":false}')
        run(output)
