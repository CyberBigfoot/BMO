"""Regression tests for copying, links, movement, redaction and sanitization."""
import io
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from types import SimpleNamespace
import fitz
import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QComboBox, QDoubleSpinBox, QVBoxLayout, QDialog
from pypdf import PdfReader, PdfWriter
from pypdf.generic import DictionaryObject, NameObject, TextStringObject
from app.state.document_state import DocumentState
from app.editor.content_editor import image_at, move_image
from app.security import redaction, sanitize
from app.security.links import normalize_uri
from app.tools.ocr import ocr_to_bytes
from app.tools.watermark import add_text_watermark
from app.viewer.pdf_canvas import PdfCanvas, Tool


@pytest.fixture(scope="module")
def qt_app():
    return QApplication.instance() or QApplication([])


def _scan():
    with fitz.open() as doc:
        p = doc.new_page(width=400, height=400)
        p.insert_text((40, 80), "SECRET123", fontsize=22)
        p.insert_text((40, 250), "PUBLIC remainder", fontsize=22)
        image = p.get_pixmap(matrix=fitz.Matrix(2,2))
    doc = fitz.open()
    p = doc.new_page(width=400, height=400)
    p.insert_image(p.rect, pixmap=image)
    return doc


@pytest.mark.parametrize("rotation", [0,90,180,270])
def test_redaction_keeps_scan_outside_mark_and_removes_ocr(rotation):
    with _scan() as source:
        source[0].set_rotation(rotation)
        data, _ = ocr_to_bytes(source, dpi=150)
    state = DocumentState(); state.load_bytes(data)
    page = state.doc[0]
    public = page.search_for("PUBLIC")[0]
    before = page.get_pixmap(clip=public * page.rotation_matrix).samples
    page.add_redact_annot(fitz.Rect(30,50,205,88), fill=(0,0,0)); state.mark_modified()
    assert redaction.apply_redactions(state) == 1
    assert "SECRET123" not in state.doc[0].get_text()
    assert "PUBLIC" in state.doc[0].get_text()
    assert state.doc[0].get_pixmap(clip=public * state.doc[0].rotation_matrix).samples == before
    with fitz.open(stream=state.export_bytes(), filetype="pdf") as saved:
        assert "SECRET123" not in saved[0].get_text()
    state.close()


def test_redaction_removes_covered_interactive_secrets(make_state):
    state = make_state(texts=("PUBLIC",))
    page = state.doc[0]
    secret = fitz.Rect(70,150,290,210)
    widget = fitz.Widget(); widget.field_name = "Secret field"; widget.field_value = "SECRET_VALUE"
    widget.field_type = fitz.PDF_WIDGET_TYPE_TEXT; widget.rect = secret
    page.add_widget(widget)
    page.add_text_annot((100,170), "SECRET_COMMENT")
    page.add_redact_annot(secret, fill=(0,0,0)); state.mark_modified()
    redaction.apply_redactions(state)
    data = state.export_bytes()
    with fitz.open(stream=data, filetype="pdf") as doc:
        raw = "\n".join(doc.xref_object(x) for x in range(1,doc.xref_length()))
        assert "SECRET_VALUE" not in raw and "SECRET_COMMENT" not in raw
        assert not list(doc[0].widgets())
        assert "PUBLIC" in doc[0].get_text()


def test_redaction_repairs_transparent_placeholder_from_older_ocr():
    with _scan() as source:
        data, _ = ocr_to_bytes(source, dpi=150)
    state = DocumentState(); state.load_bytes(data)
    page = state.doc[0]
    # Old OCR used delete_image(), which actually painted a 1x1 transparent
    # image over the full page. Reproduce that saved-file structure.
    with fitz.open() as overlay:
        p = overlay.new_page(width=400,height=400)
        image = fitz.Pixmap(fitz.csRGB,fitz.IRect(0,0,12,12),False);image.clear_with(120)
        xref=p.insert_image(p.rect,pixmap=image);p.delete_image(xref)
        page.show_pdf_page(page.rect,overlay,0)
    before=page.get_pixmap(clip=fitz.Rect(30,220,300,265)).samples
    page.add_redact_annot(fitz.Rect(30,50,205,88),fill=(0,0,0));state.mark_modified()
    redaction.apply_redactions(state)
    assert state.doc[0].get_pixmap(clip=fitz.Rect(30,220,300,265)).samples == before
    assert not any(item[2:4] == (1,1) for item in state.doc[0].get_images())
    state.close()


def test_redaction_crossing_vector_path_preserves_outside_appearance(make_state):
    state = make_state(texts=("PUBLIC",))
    page = state.doc[0]
    page.draw_rect(fitz.Rect(30,130,500,600), color=(.1,.2,.7), fill=(.2,.4,.8))
    outside = fitz.Rect(320,300,400,380)
    before = page.get_pixmap(clip=outside).samples
    page.add_redact_annot(fitz.Rect(60,160,180,220), fill=(0,0,0));state.mark_modified()
    redaction.apply_redactions(state)
    assert state.doc[0].get_pixmap(clip=outside).samples == before
    assert not any(fitz.Rect(d["rect"]).contains(outside) for d in state.doc[0].get_drawings())
    assert "PUBLIC" in state.doc[0].get_text()


@pytest.mark.parametrize("rotation", [0,90,270])
def test_move_inserted_image_preserves_shared_pixels_and_rotation(rotation):
    with fitz.open() as doc:
        p = doc.new_page()
        pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0,0,60,40),False);pix.clear_with(90)
        xref = p.insert_image(fitz.Rect(60,80,180,160),pixmap=pix,rotate=90)
        p.insert_image(fitz.Rect(280,80,400,160),xref=xref)
        p.set_rotation(rotation)
        images = p.get_image_info(xrefs=True)
        info = images[0]; other = images[1]
        data = move_image(doc.tobytes(),0,info,35,70)
    with fitz.open(stream=data,filetype="pdf") as result:
        moved = result[0].get_image_info(xrefs=True)
        assert moved[0]["bbox"][0] == pytest.approx(info["bbox"][0]+35)
        assert moved[0]["bbox"][1] == pytest.approx(info["bbox"][1]+70)
        assert moved[0]["transform"][:4] == pytest.approx(info["transform"][:4])
        assert moved[1]["bbox"] == other["bbox"]
        assert moved[0]["digest"] == info["digest"]


def test_select_can_drag_image_and_undo(qt_app,make_state):
    state = make_state(texts=("PUBLIC",))
    pix = fitz.Pixmap(fitz.csRGB,fitz.IRect(0,0,60,40),False);pix.clear_with(50)
    state.doc[0].insert_image(fitz.Rect(70,200,190,280),pixmap=pix);state.mark_modified()
    canvas = PdfCanvas();canvas.resize(800,650);canvas.set_document(state)
    try:
        slot = canvas._slots[0]
        point = QPointF(slot.rect.x()+100*canvas.zoom,slot.rect.y()+235*canvas.zoom)
        assert canvas._begin_move(0,point)
        canvas._finish_move(point+QPointF(40*canvas.zoom,30*canvas.zoom))
        assert state.doc[0].get_image_info()[0]["bbox"][0] == pytest.approx(110)
        assert state.undo()
        assert state.doc[0].get_image_info()[0]["bbox"][0] == pytest.approx(70)
    finally:
        canvas.shutdown();canvas.close()


def test_copy_after_ocr_leaves_edit_mode_and_uses_selection(qt_app):
    from app.main_window import MainWindow
    with _scan() as doc:
        data,_ = ocr_to_bytes(doc,dpi=150)
    state = DocumentState();state.load_bytes(data)
    canvas = PdfCanvas();canvas.set_document(state);canvas.set_tool(Tool.EDIT_TEXT)
    host = SimpleNamespace(current_state=lambda:state, current_canvas=lambda:canvas,
                           _require=lambda s:True, _permitted=lambda s,p:s.allows(p),
                           set_tool=canvas.set_tool,
                           status=SimpleNamespace(showMessage=lambda *args:None))
    try:
        MainWindow.copy_page_text(host)
        assert canvas.tool == Tool.SELECT
        assert "PUBLIC remainder" in QApplication.clipboard().text()
        canvas._set_selection(canvas._page_words(0)[:1])
        MainWindow.copy_page_text(host)
        assert QApplication.clipboard().text() == "SECRET123"
    finally:
        canvas.shutdown();canvas.close();state.close()


@pytest.mark.parametrize("rotation", [0,90,180,270])
def test_link_hit_testing_uses_display_coordinates(qt_app,make_state,rotation,monkeypatch):
    from app import main_window
    opened = []
    monkeypatch.setattr(main_window.QDesktopServices, "openUrl", lambda url: opened.append(url.toString()) or True)
    monkeypatch.setattr(main_window, "get_settings", lambda: {})
    state=make_state(texts=("Link",))
    p=state.doc[0];p.insert_link({"kind":fitz.LINK_URI,"from":fitz.Rect(70,150,260,190),"uri":"https://example.com"})
    p.set_rotation(rotation);state.mark_modified()
    canvas=PdfCanvas();canvas.resize(950,950);canvas.set_document(state)
    canvas.link_activated.connect(lambda link: main_window.MainWindow.open_document_link(SimpleNamespace(),link))
    canvas.show();qt_app.processEvents()
    try:
        rect=state.doc[0].get_links()[0]["from"]
        slot=canvas._slots[0]
        point=QPointF(slot.rect.x()+(rect.x0+rect.x1)/2*canvas.zoom,slot.rect.y()+(rect.y0+rect.y1)/2*canvas.zoom)
        assert canvas._link_at(point)["uri"] == "https://example.com"
        QTest.mouseClick(canvas.viewport(),Qt.MouseButton.LeftButton,pos=canvas.mapFromScene(point))
        assert opened == ["https://example.com"]
    finally:
        canvas.shutdown();canvas.close()


@pytest.mark.parametrize("bad",["file:///C:/Windows/cmd.exe","javascript:alert(1)","https://u:pass@example.com","ms-settings:privacy"])
def test_links_reject_executable_or_credential_schemes(bad):
    with pytest.raises(ValueError): normalize_uri(bad)


def _active_document(state):
    state.doc.set_metadata({"author":"PRIVATE_AUTHOR"})
    state.doc.embfile_add("secret.txt",b"PRIVATE_ATTACHMENT")
    p=state.doc[0]
    p.add_file_annot((200,200),b"ANNOT_ATTACHMENT","note.txt")
    p.insert_link({"kind":fitz.LINK_URI,"from":fitz.Rect(50,130,200,160),"uri":"https://example.com"})
    p.insert_text((50,180),"OCR retained",render_mode=3)
    field=fitz.Widget();field.field_name="Applicant";field.field_value="Ada Lovelace"
    field.field_type=fitz.PDF_WIDGET_TYPE_TEXT;field.rect=fitz.Rect(70,300,260,330)
    p.add_widget(field)
    state.doc.set_toc([[1,"First",1],[1,"Second",1]])
    writer=PdfWriter(clone_from=io.BytesIO(state.doc.tobytes()))
    writer.add_js("PRIVATE_SCRIPT")
    action=DictionaryObject({NameObject("/S"):NameObject("/Launch"),NameObject("/F"):TextStringObject("PRIVATE_EXECUTABLE")})
    writer.pages[0][NameObject("/AA")]=DictionaryObject({NameObject("/O"):action})
    direct=DictionaryObject({NameObject("/S"):NameObject("/JavaScript"),NameObject("/JS"):TextStringObject("NESTED_SCRIPT")})
    writer.pages[0][NameObject("/OpenAction")]=direct
    out=io.BytesIO();writer.write(out);state.load_bytes(out.getvalue())


def test_sanitize_removes_nested_actions_and_all_attachments(make_state):
    state=make_state(texts=("PUBLIC text",));_active_document(state)
    assert sanitize.analyze(state.doc)["javascript"] >= 2
    before=state.doc[0].get_pixmap(annots=False).samples
    found=sanitize.sanitize(state)
    assert found["embedded_files"] == 2
    assert not any(sanitize.analyze(state.doc).values())
    assert state.doc[0].get_pixmap(annots=False).samples == before
    assert "OCR retained" in state.doc[0].get_text()
    assert next(state.doc[0].widgets()).field_value == "Ada Lovelace"
    assert state.doc.get_toc() == [[1,"First",1],[1,"Second",1]]
    assert state.doc[0].get_links()[0]["uri"] == "https://example.com"
    data=state.export_bytes()
    with fitz.open(stream=data,filetype="pdf") as doc:
        payload=b"\n".join(doc.xref_object(i).encode()+ (doc.xref_stream(i) or b"") for i in range(1,doc.xref_length()))
        for secret in (b"PRIVATE_AUTHOR",b"PRIVATE_ATTACHMENT",b"ANNOT_ATTACHMENT",b"PRIVATE_SCRIPT",b"NESTED_SCRIPT",b"PRIVATE_EXECUTABLE"):
            assert secret not in payload
    assert state.undo()
    assert sanitize.analyze(state.doc)["javascript"] >= 2


def test_sanitize_respects_unselected_categories(make_state):
    state=make_state();_active_document(state)
    sanitize.sanitize(state,scripts=False,attachments=False,metadata=True)
    assert sanitize.analyze(state.doc)["javascript"] >= 2
    assert state.doc.embfile_count() == 1
    assert not state.doc.metadata["author"]


@pytest.mark.parametrize("rotation",[0,90,270])
def test_corner_watermark_stays_inside_crop(make_state,rotation):
    state=make_state(texts=("PUBLIC",))
    p=state.doc[0];p.set_cropbox(fitz.Rect(20,20,550,700));p.set_rotation(rotation);state.mark_modified()
    before=p.get_pixmap().samples
    add_text_watermark(state,"CONFIDENTIAL",position="corner",rotation=45)
    p=state.doc[0]
    assert p.get_pixmap().samples != before
    assert "CONFIDENTIAL" in p.get_text()
    assert p.rect.contains(p.search_for("CONFIDENTIAL")[0] * p.rotation_matrix)


def test_embedded_editors_have_room_for_text(qt_app):
    from app.ui.theme import apply_theme
    for scale in (100,150,200):
        apply_theme(qt_app,"dark",scale)
        dialog=QDialog();layout=QVBoxLayout(dialog)
        spin=QDoubleSpinBox();spin.setRange(0,100000);spin.setValue(1234.56)
        combo=QComboBox();combo.setEditable(True);combo.addItem("Fit width")
        layout.addWidget(spin);layout.addWidget(combo)
        dialog.show();qt_app.processEvents();qt_app.processEvents()
        for control in (spin,combo):
            assert control.lineEdit().contentsRect().height() >= control.lineEdit().fontMetrics().height()
        dialog.close()
