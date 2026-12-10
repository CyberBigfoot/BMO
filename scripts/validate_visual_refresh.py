"""Capture the real 1.4 UI using synthetic documents and an isolated profile."""
import argparse
import json
import multiprocessing
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def run(output, profile):
    import fitz
    from PyQt6.QtCore import QPointF, Qt
    from PyQt6.QtGui import QFontDatabase
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtTest import QTest
    from app.main_window import MainWindow
    from app.state.settings import get_settings
    from app.ui import theme
    from app.viewer.pdf_canvas import Tool
    from app.editor.object_editor import object_at

    docs = Path(profile)/"Documents"
    docs.mkdir()
    names = ["Workspace proposal", "Brand guidelines", "Project agreement", "Floor plans", "September invoice", "Meeting notes"]
    records = []
    for i, name in enumerate(names):
        doc = fitz.open()
        for n in range(3):
            page = doc.new_page(width=595, height=842)
            page.insert_text((48, 55), "N O R T H L I N E   /   S T U D I O", fontsize=10, color=(.3,.35,.4))
            page.insert_text((48, 115), name, fontsize=27, fontname="hebo", color=(.08,.1,.15))
            page.insert_text((48, 140), "Office renovation / September 2026", fontsize=12, color=(.4,.44,.49))
            page.draw_line((48, 165), (547, 165), color=(.8,.82,.86))
            page.insert_text((48, 205), "01  Project overview", fontsize=18, fontname="hebo")
            page.insert_textbox((48, 223, 547, 276), "A considered workspace for focused work and collaboration.\nReview the proposed layout, scope and next steps for the project.", fontsize=11)
            # An original synthetic plan illustration, never customer content.
            illustration = fitz.open()
            drawing = illustration.new_page(width=490, height=230)
            drawing.draw_rect(drawing.rect, fill=(.92,.95,.97), color=None)
            for x, y, w, h in ((24,24,120,182),(157,24,150,84),(157,122,150,84),(320,24,146,182)):
                drawing.draw_rect((x,y,x+w,y+h), color=(.2,.35,.5), width=2, fill=(1,1,1))
            drawing.insert_text((37,53), "Focus rooms", fontsize=12)
            drawing.insert_text((175,57), "Meeting rooms", fontsize=12)
            drawing.insert_text((174,151), "Shared workspace", fontsize=12)
            drawing.insert_text((336,53), "Open studio", fontsize=12)
            for x in (336, 393):
                for y in (85, 137):
                    drawing.draw_rect((x,y,x+43,y+31), fill=(.74,.85,.97), color=None)
            png = drawing.get_pixmap().tobytes("png")
            illustration.close()
            page.insert_image((48,292,547,526), stream=png)
            page.insert_text((48, 563), "Scope of work", fontsize=14, fontname="hebo")
            page.insert_textbox((48,578,276,665), "Interior refurbishment, furniture, lighting and acoustic improvements with a focus on everyday usability.", fontsize=11)
            page.insert_text((319, 563), "Next steps", fontsize=14, fontname="hebo")
            page.insert_textbox((319,578,547,665), "Review the proposed layout, confirm the project scope and prepare the detailed design.", fontsize=11)
        path = docs/(name+".pdf")
        doc.save(path)
        doc.close()
        records.append({"path":str(path), "pinned":i<2, "ts":time.time()-i*7200, "view":{"page":i%3,"zoom_mode":"fit_page"}})
    config = Path(profile)/"BMO"
    config.mkdir(exist_ok=True)
    (config/"recent.json").write_text(json.dumps(records))
    (config/"settings.json").write_text(json.dumps({"theme":"light","welcome_shown":True,"default_prompt_shown":True,"check_for_updates":False,"last_session":[r["path"] for r in records[:3]],"default_zoom":"fit_page"}))
    app = QApplication([])
    for name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf"):
        QFontDatabase.addApplicationFont(str(Path(os.environ["WINDIR"])/"Fonts"/name))
    win = MainWindow()
    win.resize(1600, 1000)
    win.show()
    QTest.qWait(1800)
    report = []

    def settle():
        for _ in range(5):
            app.processEvents()
        QTest.qWait(80)

    def capture(name):
        settle()
        win.grab().save(str(output/(name+".png")))
        report.append({"screen":name,"width":win.width(),"height":win.height(),"ribbon_height":win.ribbon.height()})

    for mode in ("light", "dark"):
        win.set_theme(mode)
        capture("home-"+mode)
    win.open_path(records[0]["path"])
    win.select_ribbon_tab("Edit PDF")
    QTest.qWait(2200)
    canvas = win.current_canvas()
    canvas.set_tool(Tool.SELECT)
    obj = object_at(win.current_state().doc[0], fitz.Point(280,400))
    canvas.selected_object = obj
    canvas._object_revision = win.current_state().revision
    canvas.draw_object_selection()
    win.right_panel.show_object(obj)
    win.fit_page()
    QTest.qWait(1200)
    for mode in ("light", "dark"):
        win.set_theme(mode)
        canvas.setFocus()
        capture("editor-"+mode)
    for width,height,scale in ((1366,768,100),(900,650,100),(1366,900,200)):
        win.resize(width,height)
        get_settings().set("ui_scale",scale)
        win.apply_theme()
        win.right_panel.show_object(obj)
        win.fit_page()
        canvas.setFocus()
        capture(f"editor-{width}-{scale}")
        win._show_home_workspace()
        capture(f"home-{width}-{scale}")
        win._show_document_workspace()
    (output/"visual-validation.json").write_text(json.dumps(report,indent=2))
    win.close()
    win.deleteLater()
    app.processEvents()
    print(json.dumps(report,indent=2))


if __name__ == "__main__":
    multiprocessing.freeze_support()
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",required=True)
    args=parser.parse_args()
    output=Path(args.output).resolve()
    output.mkdir(parents=True,exist_ok=True)
    os.environ["QT_QPA_PLATFORM"]="offscreen"
    with tempfile.TemporaryDirectory(prefix="bmo-design-profile-") as profile:
        os.environ["APPDATA"]=profile
        os.environ["PROGRAMDATA"]=profile
        run(output,profile)
