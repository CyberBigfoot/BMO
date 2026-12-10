"""Opt-in packaged-runtime smoke check using only generated test documents."""
import json
import os
from pathlib import Path
import tempfile
import time


def _check_recovery_and_print(state, folder):
    import fitz
    from PyQt6.QtPrintSupport import QPrinter
    from PyQt6.QtWidgets import QApplication
    from app.state import crash_recovery
    from app.state.recovery_writer import RecoveryWriter
    from app.ui.dialogs.print_dialog import PrintOptions, _render

    profile = {"APPDATA": str(folder), "XDG_CONFIG_HOME": str(folder),
               "PROGRAMDATA": str(folder), "QT_QPA_PLATFORM": "offscreen"}
    previous = {key: os.environ.get(key) for key in profile}
    os.environ.update(profile)
    try:
        application = QApplication.instance() or QApplication([])
        state.doc[0].draw_line((100, 200), (172, 200), color=(1, 0, 0))
        state.mark_modified()
        state.snapshot()
        writer = RecoveryWriter()
        writer.submit("1" * 32, state.recovery_snapshot())
        writer.shutdown()
        entry, = crash_recovery.pending()
        assert not entry.document.read_bytes().startswith(b"%PDF")
        with fitz.open(stream=entry.read_bytes(), filetype="pdf") as recovered:
            assert recovered.needs_pass and recovered.authenticate("owner") & 4
            assert recovered[0].get_drawings()
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(folder / "scale.pdf"))
        errors = []
        _render(printer, state, errors, PrintOptions("actual", auto_rotate=False))
        assert not errors, errors
        with fitz.open(folder / "scale.pdf") as printed:
            ruler = next(d["rect"] for d in printed[0].get_drawings() if d["color"] == (1, 0, 0))
            assert abs(ruler.width - 72) < 0.25 and not printed[0].get_images()
        application.processEvents()
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def run(output):
    result={"passed":False,"checks":[]}
    started=time.perf_counter()
    try:
        import fitz
        from app.state.document_state import DocumentState
        from app.state.process_worker import isolated_document
        from app.editor.content_editor import text_at, text_blocks, replace_text, transform_image
        from app.tools.ocr import ocr_to_bytes
        from app.main_window import MainWindow
        result["pymupdf"]=fitz.VersionBind
        with tempfile.TemporaryDirectory(prefix="bmo-runtime-check-") as folder:
            folder=Path(folder)
            source=folder/"sample.pdf"
            with fitz.open() as doc:
                doc.new_page().insert_text((72,100),"BMO packaged runtime test",fontsize=16)
                doc.set_toc([[1,"Sample",1]])
                doc.save(source,encryption=fitz.PDF_ENCRYPT_AES_256,user_pw="test",owner_pw="owner")
            state=DocumentState();state.open_path(source,"test")
            state.snapshot();state.save(folder/"saved.pdf")
            with fitz.open(folder/"saved.pdf") as saved:
                assert saved.needs_pass and saved.authenticate("owner")
            result["checks"].append("encrypted snapshot and save")
            def work(doc, report, cancelled):
                return {"pid":os.getpid(),"text":doc[0].get_text(),"pixels":len(doc[0].get_pixmap().samples)}
            worker=isolated_document(work,state.snapshot())
            assert worker["pid"] != os.getpid() and worker["pixels"] > 0 and "BMO" in worker["text"]
            result["checks"].append("spawned render/document worker")
            block=text_at(state.doc[0],fitz.Point(85,95))
            edited=replace_text(state.snapshot(),0,block,"BMO edited runtime test",rect=(72,75,450,120))
            with fitz.open(stream=edited,filetype="pdf") as doc:
                assert "edited runtime" in doc[0].get_text()
                assert doc.get_toc()==[[1,"Sample",1]]
                with fitz.open() as scan:
                    pix=doc[0].get_pixmap(matrix=fitz.Matrix(2,2))
                    page=scan.new_page();page.insert_image(page.rect,pixmap=pix)
                    def recognize(doc, report, cancelled):
                        return ocr_to_bytes(doc, dpi=150, progress=lambda n, total: report(n, total, "OCR"))
                    ocr_data,count=isolated_document(recognize, scan.tobytes())
                with fitz.open(stream=ocr_data,filetype="pdf") as searchable:
                    assert count==1 and "BMO" in searchable[0].get_text()
            result["checks"].extend(["existing text edit and outlines","bundled OCR engine and English model"])
            from app.security import redaction, sanitize
            from app.tools.watermark import add_text_watermark
            review = DocumentState(); review.load_bytes(ocr_data)
            public = review.doc[0].search_for("runtime")[0]
            before = review.doc[0].get_pixmap(clip=public).samples
            assert redaction.mark_text(review, "edited") == 1
            redaction.apply_redactions(review)
            assert "edited" not in review.doc[0].get_text()
            assert review.doc[0].get_pixmap(clip=public).samples == before
            add_text_watermark(review, "REVIEW", position="corner")
            assert "REVIEW" in review.doc[0].get_text()
            review.doc.embfile_add("test.txt", b"test attachment")
            review.mark_modified()
            sanitize.sanitize(review)
            assert not review.doc.embfile_count() and "runtime" in review.doc[0].get_text()
            review.close()
            result["checks"].append("OCR area redaction, watermark and sanitization")
            with fitz.open() as sample:
                page=sample.new_page()
                page.insert_text((72,100),"Status: ",fontname="helv",fontsize=12)
                x=72+fitz.get_text_length("Status: ",fontsize=12)
                page.insert_text((x,100),"PAID",fontname="hebo",fontsize=12,color=(0,0,1))
                block=text_blocks(page)[0]
                styled=replace_text(sample.tobytes(),0,block,"Status: DUE",rect=(70,80,300,120))
            with fitz.open(stream=styled,filetype="pdf") as sample:
                spans=[s for b in sample[0].get_text("dict")["blocks"] for line in b.get("lines",[]) for s in line["spans"]]
                assert any("DUE" in s["text"] and s["font"]=="Helvetica-Bold" and s["color"]==255 for s in spans)
                pix=fitz.Pixmap(fitz.csRGB,fitz.IRect(0,0,40,30),False);pix.clear_with(100)
                xref=sample[0].insert_image(fitz.Rect(70,200,190,290),pixmap=pix)
                sample[0].insert_image(fitz.Rect(320,400,440,490),xref=xref)
                images=sample[0].get_image_info(xrefs=True)
                transformed=transform_image(sample.tobytes(),0,images[0],fitz.Rect(100,180,280,315))
            with fitz.open(stream=transformed,filetype="pdf") as sample:
                images_after=sample[0].get_image_info(hashes=True)
                assert images_after[0]["bbox"]==(100,180,280,315)
                assert images_after[0]["digest"]==images[0]["digest"]
                assert images_after[1]["bbox"]==images[1]["bbox"]
            result["checks"].append("mixed-style text editing and shared-image movement/resizing")
            _check_recovery_and_print(state, folder)
            result["checks"].extend(["protected background recovery", "actual-size vector printing"])
            state.close()
        result["passed"]=True
    except Exception as exc:
        import traceback
        result["error"]=str(exc)
        result["traceback"]=traceback.format_exc()
    result["elapsed_seconds"]=round(time.perf_counter()-started,2)
    Path(output).write_text(json.dumps(result,indent=2),encoding="utf-8")
    return 0 if result["passed"] else 1
