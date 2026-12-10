"""Headless Qt layout captures and source UI first-render timing on test data."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def run(output, source):
    started=time.perf_counter()
    def record_exception(kind, value, tb):
        import traceback
        (output/"ui-error.txt").write_text("".join(traceback.format_exception(kind,value,tb)),encoding="utf-8")
        sys.__excepthook__(kind,value,tb)
    sys.excepthook=record_exception
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtCore import QTimer, QPointF, Qt
    from app.main_window import MainWindow
    from app.ui import theme
    from app.ui.dialogs.content_edit_dialog import ContentEditDialog
    from app.ui.dialogs.batch_dialog import BatchDialog
    from app.ui.dialogs.watermark_dialog import WatermarkDialog
    from app.ui.dialogs.sanitize_dialog import SanitizeDialog
    from app.editor.content_editor import text_blocks
    app=QApplication([])
    from PyQt6.QtGui import QFontDatabase
    for font_name in ("segoeui.ttf", "segoeuib.ttf", "seguisb.ttf", "arial.ttf"):
        font=Path(os.environ.get("WINDIR", "C:/Windows"))/"Fonts"/font_name
        if font.exists():
            QFontDatabase.addApplicationFont(str(font))
    window=MainWindow()
    window.resize(1366,768)
    window.show()
    app.processEvents()
    report={"method":"Synthetic test document in an isolated profile, headless Qt. Source imports/window construction and first worker image are timed; Python launch and splash delay are excluded. UI font scaling is not a physical monitor DPI test.",
            "window_ready_ms":round((time.perf_counter()-started)*1000,2),"layouts":[]}
    opened=time.perf_counter()
    window.open_path(source)
    received=[]
    canvas=window.current_canvas()
    renderer=canvas._renderer
    def image_ready(*args):
        if not received and not args[5].isNull():
            received.append(time.perf_counter())
            QTimer.singleShot(30,finish)
    def finish():
        if report.get("finished"):
            return
        report["finished"]=True
        report["first_worker_image_ms"]=round((received[0]-opened)*1000,2) if received else None
        state=window.current_state()
        for scale in (100,125,150,200):
            theme.apply_theme(app,"dark",scale)
            window.select_ribbon_tab("Review")
            app.processEvents()
            window.grab().save(str(output/f"review-ui-{scale}.png"))
            content=ContentEditDialog(state.snapshot(),0,text_blocks(state.doc[0])[0],"text",window)
            content.show();app.processEvents()
            content.grab().save(str(output/f"text-dialog-{scale}.png"))
            buttons=content.buttons.geometry()
            report["layouts"].append({"font_scale":scale,"window_size":[window.width(),window.height()],
                "content_dialog_size":[content.width(),content.height()],"buttons_within_dialog":buttons.bottom()<content.height()})
            content.close()
            batch=BatchDialog(window);batch.show();app.processEvents()
            batch.grab().save(str(output/f"batch-dialog-{scale}.png"));batch.close()
            for name,dialog in (("watermark",WatermarkDialog(window)),
                                ("sanitize",SanitizeDialog({"javascript":2,"actions":1,"embedded_files":2},window))):
                dialog.show();app.processEvents();app.processEvents()
                dialog.grab().save(str(output/f"{name}-dialog-{scale}.png"));dialog.close()
            window.select_ribbon_tab("Home");app.processEvents();app.processEvents()
            window.grab().save(str(output/f"home-ui-{scale}.png"))
            if scale in (100,200):
                from app.ui.tool_help import TABS
                from PyQt6.QtWidgets import QToolButton
                from PyQt6.QtCore import QPoint
                for name in TABS:
                    window.select_ribbon_tab(name);app.processEvents();app.processEvents()
                    filename=name.lower().replace(" & ","-").replace(" ","-")
                    window.grab().save(str(output/f"navigation-{filename}-{scale}.png"))
                    viewport=window.ribbon_stack.currentWidget().viewport()
                    clipped=[]
                    for button in window.ribbon_stack.currentWidget().findChildren(QToolButton):
                        if button.isHidden():
                            continue  # File actions now live in the title bar.
                        pos=button.mapTo(viewport,QPoint(0,0))
                        if pos.y()<0 or pos.y()+button.height()>viewport.height(): clipped.append(button.text())
                    report["layouts"].append({"tab":name,"font_scale":scale,"vertically_clipped_buttons":clipped})
                window.select_ribbon_tab("Edit PDF");app.processEvents()
                page=state.doc[0]
                annotation=next(page.annots(),None)
                if annotation:
                    center=annotation.rect.tl+(annotation.rect.br-annotation.rect.tl)/2
                    slot=canvas._slots[0]
                    canvas.select_object_at(0,QPointF(slot.rect.x()+center.x*canvas.zoom,
                                                      slot.rect.y()+center.y*canvas.zoom))
                    # Let queued font sizing propagate through the nested scroll
                    # layouts before capturing the same settled state users see.
                    for _ in range(8): app.processEvents()
                    window.grab().save(str(output/f"selected-object-{scale}.png"))
                    canvas.clear_object_selection()
        theme.apply_theme(app,"dark",100)
        window.resize(900,650);app.processEvents();app.processEvents()
        from PyQt6.QtTest import QTest
        first=window.ribbon_tabs["Home"][1]
        first.setFocus();QTest.keyClick(first,Qt.Key.Key_End)
        app.processEvents();app.processEvents()
        last=window.ribbon_tabs["View"][1]
        viewport=window.ribbon_tab_scroll.viewport()
        visible=viewport.rect().contains(last.mapTo(viewport,last.rect().center()))
        assert visible, "Keyboard navigation did not reveal the last tab"
        window.grab().save(str(output/"navigation-narrow-900.png"))
        report["narrow_window"]={"width":window.width(),"last_tab_visible_after_keyboard_navigation":visible}
        (output/"ui-validation.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
        print(json.dumps(report,indent=2))
        window.close();window.deleteLater();QTimer.singleShot(100,app.quit)
    renderer.image_ready.connect(image_ready)
    QTimer.singleShot(30000,finish)
    app.exec()


if __name__=="__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    parser=argparse.ArgumentParser();parser.add_argument("--output",required=True);parser.add_argument("--pdf",required=True)
    args=parser.parse_args();output=Path(args.output).resolve();output.mkdir(parents=True,exist_ok=True)
    os.environ["QT_QPA_PLATFORM"]="offscreen"
    with tempfile.TemporaryDirectory(prefix="bmo-ui-profile-") as profile:
        os.environ["APPDATA"]=profile
        os.environ["PROGRAMDATA"]=profile
        policy=Path(profile)/"BMO/policy.json";policy.parent.mkdir()
        policy.write_text('{"check_for_updates":false}')
        run(output,Path(args.pdf).resolve())
