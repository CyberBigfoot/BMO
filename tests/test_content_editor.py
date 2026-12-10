import fitz


def test_editing_two_embedded_fonts_retains_each_font():
    import os
    from pathlib import Path
    import pytest
    from app.editor.content_editor import text_at, replace_text
    folder = Path(os.environ.get("WINDIR", "C:/Windows"))/"Fonts"
    if not all((folder/name).exists() for name in ("arial.ttf", "times.ttf")):
        pytest.skip("Windows reference fonts unavailable")
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_font(fontname="FirstFont", fontfile=folder/"arial.ttf")
        page.insert_font(fontname="SecondFont", fontfile=folder/"times.ttf")
        page.insert_text((72,100), "First embedded font", fontname="FirstFont", fontsize=12)
        page.insert_text((72,200), "Second embedded font", fontname="SecondFont", fontsize=12)
        data = replace_text(doc.tobytes(),0,text_at(page,fitz.Point(80,96)),"First edit",rect=(72,80,300,115))
    with fitz.open(stream=data,filetype="pdf") as doc:
        data = replace_text(data,0,text_at(doc[0],fitz.Point(80,196)),"Second edit",rect=(72,180,300,215))
    with fitz.open(stream=data,filetype="pdf") as doc:
        resources = {font[4] for font in doc[0].get_fonts() if font[4].startswith("BMOFont")}
        assert len(resources) == 2
        fonts = {span["font"] for block in doc[0].get_text("dict")["blocks"] for line in block.get("lines",[]) for span in line["spans"]}
        assert any("Arial" in font for font in fonts)
        assert any("Times" in font for font in fonts)
import pytest
from app.editor.content_editor import text_at, replace_text, replace_image
from app.state.document_state import DocumentState


def fixture_pdf():
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((50, 80), "Original sentence.", fontsize=12)
    page.insert_text((50, 300), "Keep this paragraph.", fontsize=12)
    doc.set_metadata({"title": "Preserve me"})
    doc.set_toc([[1, "Chapter", 1]])
    doc.embfile_add("notes.txt", b"attachment")
    return doc


def test_text_is_real_content_and_undo_retains_catalog():
    doc = fixture_pdf()
    data = doc.tobytes()
    block = text_at(doc[0], fitz.Point(60, 75))
    edited = replace_text(data, 0, block, "A replacement paragraph that wraps across lines.",
                          (50, 65, 280, 180))
    state = DocumentState()
    state.load_bytes(data)
    state.begin_edit()
    state.swap_doc_bytes(edited)
    state.mark_modified()
    assert "Original sentence" not in state.doc[0].get_text()
    assert "replacement paragraph" in state.doc[0].get_text()
    assert "Keep this paragraph" in state.doc[0].get_text()
    assert not list(state.doc[0].annots())
    assert state.doc.metadata["title"] == "Preserve me"
    assert state.doc.get_toc() == [[1, "Chapter", 1]]
    assert state.doc.embfile_get("notes.txt") == b"attachment"
    assert state.undo()
    assert "Original sentence" in state.doc[0].get_text()


def test_failed_edits_preserve_input_and_pending_redactions():
    doc = fixture_pdf()
    block = text_at(doc[0], fitz.Point(60, 75))
    data = doc.tobytes()
    with pytest.raises(ValueError, match="height"):
        replace_text(data, 0, block, "overflow " * 1000)
    # A character the original font lacks is drawn with a font that has it.
    with fitz.open(stream=replace_text(data, 0, block, "漢字", rect=(50, 65, 280, 180)), filetype="pdf") as typed:
        assert "漢字" in typed[0].get_text()
    with pytest.raises(ValueError, match="right-to-left"):
        replace_text(data, 0, block, "שלום", rect=(50, 65, 280, 180))
    doc[0].add_redact_annot(fitz.Rect(50, 280, 250, 320))
    with pytest.raises(ValueError, match="pending redaction"):
        replace_text(doc.tobytes(), 0, block, "change")
    assert "Original sentence" in doc[0].get_text()
    assert len(list(doc[0].annots())) == 1


def test_image_move_preserves_text_and_rejects_shared_resource():
    doc = fixture_pdf()
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 40, 40), False)
    pix.clear_with(120)
    xref = doc[0].insert_image(fitz.Rect(50, 350, 150, 450), pixmap=pix)
    result = replace_image(doc.tobytes(), 0, xref, (250, 350, 350, 450))
    with fitz.open(stream=result, filetype="pdf") as edited:
        assert "Original sentence" in edited[0].get_text()
        assert any(fitz.Rect(i["bbox"]).x0 == 250 for i in edited[0].get_image_info())
    doc.new_page().insert_image(fitz.Rect(50, 50, 150, 150), xref=xref)
    with pytest.raises(ValueError, match="shared"):
        replace_image(doc.tobytes(), 0, xref, (250, 350, 350, 450))


def test_recovery_is_bound_to_windows_user():
    import sys
    if sys.platform != "win32":
        pytest.skip("Windows DPAPI")
    from app.security.local_vault import protect, unprotect, MAGIC
    encrypted = protect(b"sensitive working PDF")
    assert encrypted.startswith(MAGIC)
    assert b"sensitive working PDF" not in encrypted
    assert unprotect(encrypted) == b"sensitive working PDF"
