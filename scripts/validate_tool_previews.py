"""Capture full-window tool previews with a synthetic PDF and isolated settings."""
import argparse
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def run(output):
    import fitz
    from PyQt6.QtCore import Qt
    from PyQt6.QtGui import QFontDatabase
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication, QDialog, QListWidget, QWidget
    from app.editor.forms_controller import FormsController
    from app.state.document_state import DocumentState
    from app.ui.pdf_preview import PdfPagePreview
    from app.ui.dialogs.pdf_preview_dialog import PdfPreviewDialog
    from app.ui.theme import apply_theme

    app = QApplication([])
    for font in ("segoeui.ttf", "segoeuib.ttf", "arial.ttf"):
        QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"]) / "Fonts" / font))
    with fitz.open() as doc:
        page = doc.new_page(width=612, height=792)
        page.insert_text((48, 55), "NORTHLINE / STUDIO", fontsize=10, color=(.3, .4, .5))
        page.insert_text((48, 100), "Project approval", fontsize=26, fontname="hebo")
        page.insert_text((48, 130), "Review the details and complete the fields below.", fontsize=12)
        for index, label in enumerate(("Project name", "Prepared by", "Review date", "Approved by")):
            y = 185 + index*80
            page.insert_text((48, y), label, fontsize=12)
            page.draw_rect((200, y-19, 555, y+7), color=(.4, .45, .5), width=.7)
        page.insert_text((48, 550), "Approval", fontsize=17, fontname="hebo")
        page.draw_rect((48, 575, 61, 588), width=.7)
        page.insert_text((76, 586), "I have reviewed the scope and authorize the next phase.", fontsize=10)
        data = doc.tobytes()
    state = DocumentState()
    state.load_bytes(data)
    host = QWidget()
    host.current_state = lambda: state
    original_exec = QDialog.exec
    def capture(dialog):
        dialog.resize(1280, 860)
        dialog.show()
        preview = dialog.findChild(PdfPagePreview)
        for mode in ("light", "dark"):
            apply_theme(app, mode, 100)
            preview.fit_page()
            QTest.qWait(300)
            dialog.grab().save(str(output / f"detect-fields-{mode}.png"))
        preview.set_zoom(2)
        dialog.findChild(QListWidget).setCurrentRow(1)
        QTest.qWait(300)
        dialog.grab().save(str(output / "detect-fields-zoomed.png"))
        apply_theme(app, "dark", 200)
        dialog.resize(1100, 850)
        QTest.qWait(300)
        dialog.grab().save(str(output / "detect-fields-large-ui.png"))
        dialog.reject()
        return dialog.result()
    QDialog.exec = capture
    try:
        FormsController(host).detect()
    finally:
        QDialog.exec = original_exec
    apply_theme(app, "light", 100)
    dialog = PdfPreviewDialog(data, data, "Review document changes", "Inspect either version before applying changes.")
    dialog.resize(1280, 860)
    dialog.show()
    QTest.qWait(300)
    dialog.grab().save(str(output / "before-after.png"))
    dialog.close()
    host.close()
    state.close()
    print(f"Saved tool preview screenshots to {output}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    output = Path(parser.parse_args().output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    with tempfile.TemporaryDirectory(prefix="bmo-preview-profile-") as profile:
        os.environ["APPDATA"] = os.environ["PROGRAMDATA"] = profile
        run(output)
