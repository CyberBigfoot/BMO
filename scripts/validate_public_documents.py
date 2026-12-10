"""Exercise public PDF samples without modifying their source files.

Inputs: irs-w9.pdf and nasa-artemis.pdf downloaded from the URLs below.
Outputs are test-only copies in the supplied report directory, never user PDFs.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
SOURCES = {
    "irs-w9.pdf": "https://www.irs.gov/pub/irs-pdf/fw9.pdf",
    "nasa-artemis.pdf": "https://www.nasa.gov/wp-content/uploads/static/artemis-i-press-kit/img/Artemis%20I_Press%20Kit.pdf",
}


def run(source, output, poppler):
    import fitz
    from PyQt6.QtWidgets import QApplication
    from PyQt6.QtPrintSupport import QPrinter
    from pypdf import PdfReader
    from app.state.document_state import DocumentState
    from app.editor.form_automation import fill
    from app.tools.ocr import ocr_to_bytes
    from app.tools.watermark import add_text_watermark
    from app.security import sanitize, redaction
    from app.ui.dialogs.print_dialog import _render
    app=QApplication.instance() or QApplication([])
    report={"passed":False,"documents":[],"checks":[]}
    start=time.perf_counter()
    try:
        for name,url in SOURCES.items():
            path=source/name
            original=path.read_bytes()
            state=DocumentState();state.open_path(path)
            pages=state.page_count
            before=[hashlib.sha256(p.get_pixmap(matrix=fitz.Matrix(.75,.75),alpha=False).samples).hexdigest() for p in state.doc]
            outlines=state.doc.get_toc()
            fields=PdfReader(io.BytesIO(original)).get_fields() or {}
            roundtrip=output/(path.stem+"-roundtrip.pdf")
            state.snapshot();state.save(roundtrip);state.close();state.open_path(roundtrip)
            assert state.page_count == pages and state.doc.get_toc() == outlines
            assert [hashlib.sha256(p.get_pixmap(matrix=fitz.Matrix(.75,.75),alpha=False).samples).hexdigest() for p in state.doc] == before
            assert set(PdfReader(roundtrip).get_fields() or {}) == set(fields)
            subprocess.run([str(poppler),"-f","1","-singlefile","-scale-to","1200","-png",str(roundtrip),str(output/(path.stem+"-roundtrip"))],check=True,capture_output=True,timeout=60)
            report["documents"].append({"name":name,"source":url,"sha256":hashlib.sha256(original).hexdigest(),"pages":pages,"fields":len(fields),"roundtrip_appearance":"all pages identical at 54 DPI","poppler_first_page":True})
            if name == "irs-w9.pdf":
                name_field=next(w.field_name for w in state.doc[0].widgets() if w.field_type == fitz.PDF_WIDGET_TYPE_TEXT)
                data=fill(state.snapshot(),{name_field:"BMO TEST USER"})
                state.begin_edit();state.swap_doc_bytes(data);state.mark_modified()
                sanitize.sanitize(state)
                filled=output/"irs-w9-test-filled.pdf";state.save(filled)
                logical=PdfReader(filled).get_fields()
                assert logical[name_field]["/V"] == "BMO TEST USER"
                assert next(w for w in state.doc[0].widgets() if w.field_name==name_field).field_value == "BMO TEST USER"
                report["checks"].append("real AcroForm fill, sanitize, saved canonical field values and widgets")
                with fitz.open() as scan:
                    pix=state.doc[0].get_pixmap(matrix=fitz.Matrix(2,2),annots=True)
                    p=scan.new_page(width=state.doc[0].rect.width,height=state.doc[0].rect.height)
                    p.insert_image(p.rect,pixmap=pix)
                    scan_data,count=ocr_to_bytes(scan,dpi=150)
                assert count==1
                scanned=DocumentState();scanned.load_bytes(scan_data)
                assert "BMO TEST USER" in scanned.doc[0].get_text()
                assert redaction.mark_text(scanned,"BMO TEST USER") > 0
                redaction.apply_redactions(scanned);sanitize.sanitize(scanned)
                cleaned=output/"irs-w9-scan-redacted.pdf";scanned.save(cleaned);scanned.close();scanned.open_path(cleaned)
                assert "BMO TEST USER" not in scanned.doc[0].get_text()
                assert len(scanned.doc[0].get_text("words")) > 100
                subprocess.run([str(poppler),"-f","1","-singlefile","-scale-to","1200","-png",str(cleaned),str(output/"irs-w9-redacted")],check=True,capture_output=True,timeout=60)
                report["checks"].append("real scanned form: OCR, text extraction, area redaction, sanitize, save and reopen")
                scanned.close()
            else:
                add_text_watermark(state,"BMO TEST COPY",fontsize=32,position="corner",rotation=0)
                sanitize.sanitize(state)
                edited=output/"nasa-artemis-watermarked.pdf";state.save(edited);state.close();state.open_path(edited)
                assert state.page_count == pages
                assert all("BMO TEST COPY" in p.get_text() for p in state.doc)
                report["checks"].append("real illustrated publication: watermark and sanitize all pages, save and reopen")
            printer=QPrinter();printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
            printer.setOutputFileName(str(output/(path.stem+"-print-preview.pdf")))
            printer.setFromTo(1,1);printer.setPrintRange(QPrinter.PrintRange.PageRange)
            errors=[];_render(printer,state,errors)
            assert not errors, errors
            report["checks"].append(name+": Qt print path to PDF (no physical printer)")
            assert path.read_bytes() == original
            state.close()
        report["passed"]=True
    except Exception:
        import traceback
        report["error"]=traceback.format_exc()
    report["seconds"]=round(time.perf_counter()-start,2)
    (output/"public-document-validation.json").write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(json.dumps(report,indent=2))
    return 0 if report["passed"] else 1


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--source",required=True);parser.add_argument("--output",required=True);parser.add_argument("--poppler",required=True)
    args=parser.parse_args();output=Path(args.output);output.mkdir(parents=True,exist_ok=True)
    os.environ["QT_QPA_PLATFORM"]="offscreen"
    with tempfile.TemporaryDirectory(prefix="bmo-public-profile-") as profile:
        os.environ["APPDATA"]=profile;os.environ["PROGRAMDATA"]=profile
        raise SystemExit(run(Path(args.source),output,Path(args.poppler)))
