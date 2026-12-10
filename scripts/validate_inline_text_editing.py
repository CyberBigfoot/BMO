"""Capture inline text editing with a synthetic PDF and isolated user profile."""
import argparse
import json
import multiprocessing
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def run(output, profile):
    import fitz
    from PyQt6.QtCore import QEvent, Qt
    from PyQt6.QtGui import QFontDatabase, QTextCursor
    from PyQt6.QtTest import QTest
    from PyQt6.QtWidgets import QApplication
    from app.main_window import MainWindow
    from app.viewer.pdf_canvas import Tool
    from app.state.settings import get_settings

    config = Path(profile) / "BMO"
    config.mkdir()
    (config / "settings.json").write_text(json.dumps({
        "theme": "light", "check_for_updates": False, "welcome_shown": True,
        "default_prompt_shown": True, "auto_save_interval": 0}))
    document = Path(profile) / "Project overview.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((54, 62), "NORTHLINE / STUDIO", fontsize=10, color=(.3, .4, .5))
        page.insert_text((54, 116), "Project overview", fontsize=27, fontname="hebo")
        page.draw_line((54, 145), (540, 145), color=(.8, .83, .86))
        page.insert_text((54, 188), "A workspace that works for everyone.", fontsize=16, fontname="hebo")
        page.insert_text((54, 226), "Review the proposed layout, scope and next steps.", fontsize=13)
        page.insert_text((54, 248), "Fine-tune the wording directly on this page.", fontsize=13)
        page.draw_rect((54, 286, 540, 410), color=None, fill=(.9, .95, .99))
        page.insert_text((74, 322), "Next steps", fontsize=16, fontname="hebo")
        page.insert_text((74, 352), "Confirm the scope and prepare the detailed design.", fontsize=12)
        doc.save(document)
    app = QApplication([])
    for name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "arial.ttf", "arialbd.ttf", "times.ttf", "cour.ttf"):
        QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"]) / "Fonts" / name))
    win = MainWindow()
    win.resize(1440, 960)
    win.show()
    win.open_path(str(document))
    win.select_ribbon_tab("Edit PDF")
    win.set_tool(Tool.EDIT_TEXT)
    QTest.qWait(600)
    win.editing.edit_at(0, fitz.Point(90, 222), "text")
    session = win.current_canvas().inline_editor
    assert session is not None
    cursor = session.editor.textCursor()
    cursor.setPosition(11)
    cursor.setPosition(26, QTextCursor.MoveMode.KeepAnchor)
    session.editor.setTextCursor(cursor)
    assert session.editor.document().firstBlock().layout().lineCount() == 1
    for mode in ("light", "dark"):
        win.set_theme(mode)
        session.editor.setFocus(Qt.FocusReason.MouseFocusReason)
        QTest.qWait(500)
        win.grab().save(str(output / f"inline-text-{mode}.png"))
    win.resize(1100, 850)
    get_settings().set("ui_scale", 200)
    win.apply_theme()
    QTest.qWait(500)
    win.grab().save(str(output / "inline-text-large-ui.png"))
    session.cancel()
    win.close()
    win.deleteLater()
    app.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    app.processEvents()
    print(f"Saved inline editor screenshots to {output}")


if __name__ == "__main__":
    multiprocessing.freeze_support()
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    output = Path(parser.parse_args().output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    with tempfile.TemporaryDirectory(prefix="bmo-inline-profile-") as profile:
        os.environ["APPDATA"] = os.environ["PROGRAMDATA"] = profile
        run(output, profile)
