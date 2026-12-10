import json
from pathlib import Path
import fitz
import pytest
from app.tools import recipes, compress, scan_cleanup
from app.editor.content_editor import text_at, replace_text


def test_recipe_resume_verifies_content_and_does_not_store_passwords(make_pdf, tmp_path):
    source = make_pdf(("Recipe source",))
    steps = [{"operation": "bates", "options": {"prefix": "TEST", "start": 50}},
             {"operation": "compress", "options": {}}]
    folder = tmp_path/"results"
    first = recipes.run_recipe([source], steps, folder)
    second = recipes.run_recipe([source], steps, folder)
    assert first[0].ok and second[0].ok
    assert first[0].output == second[0].output
    assert "verified" in second[0].message
    first[0].output.write_bytes(b"corrupted")
    third = recipes.run_recipe([source], steps, folder)
    assert third[0].output != first[0].output
    assert recipes.public_steps([{"operation":"encrypt", "options":{"user_pw":"secret"}}]) == [{"operation":"encrypt", "options":{}}]
    with pytest.raises(ValueError, match="cannot follow encryption"):
        recipes.validate([{"operation":"encrypt"}, {"operation":"extract_text"}])


def test_optimization_downsamples_and_preserves_catalog():
    from PIL import Image
    import io
    image = Image.effect_noise((1200,1200), 80).convert("RGB")
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    doc = fitz.open()
    page = doc.new_page()
    page.insert_image(fitz.Rect(50,50,250,250), stream=buffer.getvalue())
    page.insert_text((50,300), "Keep editable text")
    doc.set_toc([[1,"Chapter",1]])
    before, after, data = compress.optimize_doc(doc, preset="Balanced — 150 DPI")
    assert after < before*.6
    with fitz.open(stream=data,filetype="pdf") as result:
        assert result.get_toc() == [[1,"Chapter",1]]
        assert "Keep editable text" in result[0].get_text()
        assert result[0].get_image_info()[0]["width"] < 500


def test_invisible_ocr_correction_does_not_change_visual_content():
    doc = fitz.open()
    page = doc.new_page()
    page.draw_rect(fitz.Rect(50,50,250,150), color=(.2,.3,.5), fill=(.8,.9,1))
    page.insert_text((60,90), "Wrong OCR", fontsize=12, render_mode=3)
    before = page.get_pixmap().samples
    block = text_at(page, fitz.Point(70,85))
    assert block.invisible
    data = replace_text(doc.tobytes(),0,block,"Right OCR",rect=(60,75,250,105))
    with fitz.open(stream=data,filetype="pdf") as result:
        assert "Right OCR" in result[0].get_text()
        assert "Wrong OCR" not in result[0].get_text()
        assert result[0].get_pixmap().samples == before


def test_scan_cleanup_preserves_document_metadata_and_text_pages():
    doc = fitz.open()
    source = fitz.open()
    source.new_page().insert_text((70,90), "A scanned heading", fontsize=20)
    image = source[0].get_pixmap()
    doc.new_page().insert_image(fitz.Rect(0,0,595,842),pixmap=image)
    doc.new_page().insert_text((50,50), "Unchanged text")
    doc.set_metadata({"title":"Scan record"})
    doc.set_toc([[1,"Scan",1],[1,"Text",2]])
    data,count = scan_cleanup.clean_document(doc,lambda *a:False,lambda:False,deskew=False,dpi=100)
    assert count == 1
    with fitz.open(stream=data,filetype="pdf") as result:
        assert result.metadata["title"] == "Scan record"
        assert len(result.get_toc()) == 2
        assert "Unchanged text" in result[1].get_text()


def test_managed_preferences_and_private_diagnostics(tmp_path, monkeypatch):
    from app.state.settings import Settings
    from app.utils.diagnostics import report
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path/"user"))
    policy = tmp_path/"BMO/policy.json"
    policy.parent.mkdir()
    policy.write_text(json.dumps({"check_for_updates":False,"block_open_url":True}))
    settings = Settings()
    settings.set("check_for_updates", True)
    settings.set("last_file", "PRIVATE-FILENAME.pdf")
    assert settings.get("check_for_updates") is False
    assert settings.is_managed("block_open_url")
    assert "PRIVATE-FILENAME" not in json.dumps(report(settings))


def test_redirect_host_checked_before_contact(monkeypatch):
    from app.utils.network_policy import fetch
    calls = []
    class Response:
        status_code = 302
        headers = {"Location":"https://unapproved.example/document.pdf"}
        def close(self): pass
    def get(url, **kwargs):
        calls.append(url)
        return Response()
    monkeypatch.setattr("app.utils.network_policy.requests.get",get)
    with pytest.raises(ValueError,match="allowlist"):
        fetch("https://approved.example/a",allowed_hosts=["approved.example"])
    assert calls == ["https://approved.example/a"]


def test_recipe_pauses_until_redaction_review_is_approved(make_pdf, tmp_path):
    source = make_pdf(("CONFIDENTIAL customer detail",))
    steps = [{"operation":"redact_review"}, {"operation":"bates", "options":{"prefix":"REVIEWED"}}]
    folder = tmp_path/"results"
    paused = recipes.run_recipe([source], steps, folder)[0]
    assert not paused.ok and paused.output.exists()
    assert not recipes.run_recipe([source], steps, folder)[0].ok
    with fitz.open(paused.output) as doc:
        for rect in doc[0].search_for("CONFIDENTIAL"):
            doc[0].add_redact_annot(rect)
        pending = tmp_path/"pending.pdf"
        doc.save(pending)
        with pytest.raises(ValueError, match="pending redactions"):
            recipes.approve_review(folder, steps, str(source.resolve()), pending)
        doc[0].apply_redactions()
        reviewed = tmp_path/"reviewed.pdf"
        doc.save(reviewed, garbage=4)
    recipes.approve_review(folder, steps, str(source.resolve()), reviewed)
    final = recipes.run_recipe([source], steps, folder)[0]
    assert final.ok
    with fitz.open(final.output) as doc:
        assert "CONFIDENTIAL" not in doc[0].get_text()
        assert "REVIEWED" in doc[0].get_text()


def test_table_export_treats_extracted_formula_as_text(tmp_path):
    from app.tools.tables import TableInfo, export_xlsx
    from openpyxl import load_workbook
    path = export_xlsx([TableInfo(0, (0,0,100,100), 1, 1, [['=HYPERLINK("https://example.invalid")']])], tmp_path/"cells.xlsx")
    cell = load_workbook(path).active["A1"]
    assert cell.data_type == "s" and cell.value.startswith("=")
