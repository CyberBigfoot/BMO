"""Generate synthetic compatibility fixtures and measure local PDF workflows.

Run: python scripts/pdf_benchmark.py --output PATH [--large-pages 500]
No customer documents, network requests or external reader claims are involved.
"""
from __future__ import annotations
import argparse
import ctypes
import io
import json
import os
from pathlib import Path
import platform
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import fitz
from app.state.document_state import DocumentState


def make_corpus(folder, large_pages):
    from app.editor import form_automation as forms
    from app.tools import accessibility
    from app.security import digital_signatures as signatures
    folder.mkdir(parents=True, exist_ok=True)
    entries = []
    def save(name, doc, **kwargs):
        path = folder/(name+".pdf")
        doc.save(path, deflate=True, **kwargs)
        entries.append({"name":name, "file":path.name, "password":kwargs.get("user_pw")})
        return path
    with fitz.open() as text:
        page = text.new_page()
        page.insert_textbox(fitz.Rect(72, 72, 430, 140), "Editable paragraph for BMO compatibility tests.\nSecond line of plain body text.", fontsize=12)
        page.insert_text((72, 210), "A separate heading", fontsize=18)
        text.set_metadata({"title":"Synthetic compatibility document", "author":"BMO test fixture"})
        text.set_toc([[1,"Start",1]])
        text.embfile_add("fixture.txt",b"Synthetic attachment", filename="fixture.txt")
        text[0].add_text_annot((460,90),"Review note")
        page.insert_link({"kind":fitz.LINK_URI,"from":fitz.Rect(72,250,200,275),"uri":"https://example.invalid"})
        basic = save("text_catalog_annotations",text)
        save("aes256",text,encryption=fitz.PDF_ENCRYPT_AES_256,user_pw="fixture-user",owner_pw="fixture-owner")
        tagged = folder/"tagged.pdf"
        tagged.write_bytes(accessibility.add_basic_tags(text.tobytes(),title="Tagged test"))
        entries.append({"name":"tagged", "file":tagged.name})
        with fitz.open() as scan:
            pix = text[0].get_pixmap(matrix=fitz.Matrix(2,2),annots=False)
            scan.new_page().insert_image(scan[0].rect,pixmap=pix)
            save("scan",scan)
            scan.insert_pdf(text)
            scan.set_toc([[1,"Scan",1],[1,"Selectable text",2]])
            scan.set_metadata({"title":"Mixed scans and text"})
            save("mixed_scan_text",scan)
        with fitz.open(stream=text.tobytes(), filetype="pdf") as rotated:
            rotated[0].set_cropbox(fitz.Rect(30,30,550,760))
            rotated[0].set_rotation(90)
            save("rotated_cropped",rotated)
        with fitz.open(stream=text.tobytes(),filetype="pdf") as form:
            for index,name in enumerate(("Quantity","Unit price","Total","Date")):
                widget = fitz.Widget()
                widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT
                widget.field_name = name
                widget.rect = fitz.Rect(72,300+index*35,230,324+index*35)
                form[0].add_widget(widget)
            data = forms.save_rules(form.tobytes(), {"Quantity":{"kind":"number"},"Unit price":{"kind":"number"},
                "Total":{"formula":'field("Quantity") * field("Unit price")'},"Date":{"kind":"date"}})
            data = forms.add_radio_group(data,0,"Delivery",["Mail","Collect"],(72,460,230,510))
            data = forms.fill(data,{"Quantity":"3","Unit price":"12.50","Date":"2026-09-10","Delivery":"Collect"})
            (folder/"forms_calculations.pdf").write_bytes(data)
            entries.append({"name":"forms_calculations","file":"forms_calculations.pdf"})
        identity = folder/"fixture-identity.pfx"
        signatures.create_self_signed_pfx(identity,"Synthetic test identity","fixture-password")
        signatures.sign_pdf(basic,folder/"signed.pdf",identity,"fixture-password")
        entries.append({"name":"signed","file":"signed.pdf"})
        identity.unlink()  # Ephemeral synthetic key is not part of the corpus.
    with fitz.open() as mixed:
        for width,height in ((612,792),(842,595),(1728,2592)):
            page=mixed.new_page(width=width,height=height)
            page.insert_text((72,72),f"Mixed size {width} x {height}")
            for n in range(30):
                page.draw_line((40,100+n*20),(width-40,100+n*20),color=(.2,.3,.5))
        save("mixed_sizes_drawing",mixed)
    with fitz.open() as doc:
        font = Path(os.environ.get("WINDIR","C:/Windows"))/"Fonts/arial.ttf"
        page=doc.new_page()
        if font.exists():
            page.insert_font(fontname="EmbeddedTest",fontfile=font)
            page.insert_text((72,100),"Français Ελληνικά Кириллица",fontname="EmbeddedTest",fontsize=16)
            doc.subset_fonts()
        else:
            page.insert_text((72,100),"Embedded font unavailable on this host")
        save("subset_multilingual",doc)
    with fitz.open() as large:
        for number in range(large_pages):
            page=large.new_page()
            page.insert_text((72,80),f"Large document page {number+1}",fontsize=18)
            page.insert_textbox(fitz.Rect(72,130,500,700),("Representative searchable body paragraph. "*8+"\n")*10,fontsize=10)
        save(f"large_{large_pages}_pages",large)
    (folder/"manifest.json").write_text(json.dumps(entries,indent=2),encoding="utf-8")
    return entries


def memory_mb():
    if os.name != "nt":
        return None
    from ctypes import wintypes as w
    class Counters(ctypes.Structure):
        _fields_=[("cb",w.DWORD),("faults",w.DWORD)]+[(name,ctypes.c_size_t) for name in
            ("peak_working", "working", "peak_paged", "paged", "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile", "private")]
    kernel=ctypes.WinDLL("kernel32")
    kernel.GetCurrentProcess.restype=w.HANDLE
    psapi=ctypes.WinDLL("psapi")
    psapi.GetProcessMemoryInfo.argtypes=[w.HANDLE,ctypes.c_void_p,w.DWORD]
    counters=Counters();counters.cb=ctypes.sizeof(counters)
    return round(counters.peak_working/1024**2,2) if psapi.GetProcessMemoryInfo(kernel.GetCurrentProcess(),ctypes.byref(counters),counters.cb) else None


def measure(folder, entries):
    results=[]
    for entry in entries:
        record={"case":entry["name"]}
        state=DocumentState()
        try:
            start=time.perf_counter();state.open_path(folder/entry["file"],entry.get("password"))
            record.update(open_ms=round((time.perf_counter()-start)*1000,2),pages=state.page_count,bytes=(folder/entry["file"]).stat().st_size)
            timings=[]
            for index in range(min(20,state.page_count)):
                page=state.doc[index];scale=min(1,1000/page.rect.width)
                start=time.perf_counter();pix=page.get_pixmap(matrix=fitz.Matrix(scale,scale));timings.append((time.perf_counter()-start)*1000)
            record.update(first_render_ms=round(timings[0],2),render_median_ms=round(statistics.median(timings),2))
            before=[page.get_text() for page in state.doc]
            outlines=state.doc.get_toc()
            target=folder/(entry["name"]+"-roundtrip.pdf")
            start=time.perf_counter();state.snapshot();state.save(target)
            record["save_ms"]=round((time.perf_counter()-start)*1000,2)
            with fitz.open(target) as restored:
                if restored.needs_pass:
                    assert restored.authenticate(entry.get("password") or "")
                assert [p.get_text() for p in restored]==before
                assert restored.get_toc()==outlines
            if entry["name"]=="signed":
                assert target.read_bytes()==(folder/entry["file"]).read_bytes()
            record["roundtrip"]="pass"
        except Exception as exc:
            record["error"]=str(exc)
        finally:
            state.close()
        results.append(record)
    return results


if __name__=="__main__":
    parser=argparse.ArgumentParser();parser.add_argument("--output",required=True);parser.add_argument("--large-pages",type=int,default=500)
    args=parser.parse_args()
    if not 1<=args.large_pages<=2000:
        parser.error("Choose 1–2000 pages")
    folder=Path(args.output).resolve();entries=make_corpus(folder,args.large_pages)
    report={"host":platform.platform(),"python":platform.python_version(),"pymupdf":fitz.VersionBind,
        "method":"One warm local process; engine timings at up to 1000px page width. Includes no network, printing, independent reader or UI startup measurements. Concurrent activity can affect results.",
        "results":measure(folder,entries),"peak_process_working_set_mb":memory_mb()}
    output=folder/"benchmark.json";output.write_text(json.dumps(report,indent=2),encoding="utf-8")
    print(output)
    print(json.dumps(report,indent=2))
