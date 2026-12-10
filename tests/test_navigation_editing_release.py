"""User-visible regression coverage for navigation and direct manipulation."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import fitz
import pytest
from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QToolButton
from app.editor.content_editor import text_blocks, replace_text, transform_image
from app.editor.object_editor import object_at, transform_object
from app.viewer.pdf_canvas import PdfCanvas, Tool
from test_window_layout_state import window, qt_app


@pytest.mark.parametrize("rotation", [0,90,180,270])
def test_mixed_style_edits_keep_fonts_colors_sizes_and_rotation(rotation):
    with fitz.open() as doc:
        page = doc.new_page(width=600, height=600)
        position = fitz.Point(250,350)
        for text,font,size,color in (("Invoice ","helv",12,(0,0,0)),("PAID","hebo",16,(0,0,1)),(" today","tiit",12,(0,.5,0))):
            page.insert_text(position,text,fontname=font,fontsize=size,color=color,rotate=rotation)
            advance = fitz.get_text_length(text,fontname=font,fontsize=size)
            delta = {0:(advance,0),90:(0,-advance),180:(-advance,0),270:(0,advance)}[rotation]
            position += fitz.Point(*delta)
        block = next(b for b in text_blocks(page) if "PAID" in b.text)
        assert len({run.font for run in block.runs}) == 3
        assert block.supported and block.rotation == rotation
        rect = fitz.Rect(block.rect) + (-6,-6,30,30)
        data = replace_text(doc.tobytes(),0,block,block.text.replace("PAID","DUE"),rect)
    with fitz.open(stream=data,filetype="pdf") as result:
        assert "PAID" not in result[0].get_text()
        spans = [s for b in result[0].get_text("dict")["blocks"] for line in b.get("lines",[]) for s in line["spans"]]
        due = next(s for s in spans if "DUE" in s["text"])
        assert due["font"] == "Helvetica-Bold" and due["size"] == 16 and due["color"] == 255
        assert any(s["font"] == "Times-Italic" for s in spans)
        assert all(b.rotation == rotation for b in text_blocks(result[0]))


@pytest.mark.parametrize("rotation",[0,90,270])
def test_resize_shared_image_preserves_pixels_and_other_placement(rotation):
    with fitz.open() as doc:
        p=doc.new_page()
        pix=fitz.Pixmap(fitz.csRGB,fitz.IRect(0,0,40,30),True);pix.clear_with(140)
        xref=p.insert_image(fitz.Rect(70,200,190,290),pixmap=pix)
        p.insert_image(fitz.Rect(320,400,440,490),xref=xref)
        p.set_rotation(rotation)
        images=p.get_image_info(xrefs=True)
        before=images[1]["bbox"]
        data=transform_image(doc.tobytes(),0,images[0],fitz.Rect(100,180,280,315))
    with fitz.open(stream=data,filetype="pdf") as out:
        now=out[0].get_image_info(hashes=True)
        assert now[0]["bbox"] == pytest.approx((100,180,280,315))
        assert now[0]["digest"] == images[0]["digest"]
        assert now[1]["bbox"] == before
        assert len(now) == 2


@pytest.mark.parametrize("kind",["line","ink","text"])
@pytest.mark.parametrize("rotation",[0,90])
def test_moving_annotations_preserves_visible_appearance(kind,rotation):
    with fitz.open() as doc:
        p=doc.new_page();p.set_rotation(rotation)
        if kind=="line": a=p.add_line_annot((80,150),(160,220))
        elif kind=="ink": a=p.add_ink_annot([[(80,150),(120,190),(160,155)]])
        else: a=p.add_freetext_annot(fitz.Rect(80,150,200,210),"Move me",fontsize=16)
        a.update()
        original=a.rect
        before=a.get_pixmap(alpha=True).samples
        vertices=a.vertices
        obj={"kind":"annotation","page":0,"xref":a.xref,"rect":tuple(original)}
        data=transform_object(doc.tobytes(),obj,original+(30,40,30,40))
    with fitz.open(stream=data,filetype="pdf") as out:
        p=out[0];a=next(p.annots())
        assert a.rect == fitz.Rect(original+(30,40,30,40))
        assert a.get_pixmap(alpha=True).samples == before
        if kind=="line":
            assert a.vertices[0] == pytest.approx((vertices[0][0]+30,vertices[0][1]+40))


def _canvas_image(state):
    p=state.doc[0]
    pix=fitz.Pixmap(fitz.csRGB,fitz.IRect(0,0,60,40),False);pix.clear_with(80)
    p.insert_image(fitz.Rect(70,200,190,280),pixmap=pix);state.mark_modified()
    canvas=PdfCanvas();canvas.resize(900,950);canvas.set_document(state);canvas.show()
    QApplication.processEvents()
    return canvas


def test_object_selection_resize_nudge_and_escape(qt_app,make_state):
    state=make_state();canvas=_canvas_image(state)
    try:
        slot=canvas._slots[0]
        point=QPointF(slot.rect.x()+100*canvas.zoom,slot.rect.y()+230*canvas.zoom)
        pos=canvas.mapFromScene(point)
        QTest.mouseClick(canvas.viewport(),Qt.MouseButton.LeftButton,pos=pos)
        assert canvas.selected_object["kind"] == "image"
        assert len(canvas._object_items) == 5
        corner=canvas.object_scene_rect().bottomRight()
        assert canvas.begin_object_resize(corner)
        canvas.preview_object_resize(corner+QPointF(30*canvas.zoom,20*canvas.zoom))
        canvas.finish_object_resize()
        assert state.doc[0].get_image_info()[0]["bbox"] == pytest.approx((70,200,220,300))
        QTest.keyClick(canvas.viewport(),Qt.Key.Key_Right)
        assert state.current_page == 0
        assert state.doc[0].get_image_info()[0]["bbox"][0] == pytest.approx(71)
        before=state.snapshot()
        canvas._begin_move(0,point)
        canvas._draw_move_overlay(QPointF(40,50))
        canvas.set_tool(Tool.SELECT)  # MainWindow's Escape command
        canvas._finish_move(point+QPointF(40,50))
        assert state.snapshot() == before and canvas.selected_object is None
        assert state.undo()
        assert state.doc[0].get_image_info()[0]["bbox"][0] == pytest.approx(70)
    finally:
        canvas.shutdown();canvas.close()


def test_navigation_groups_descriptions_and_keyboard(window,qt_app,make_pdf):
    from app.ui.command_palette import CommandPalette
    win,_=window({"check_for_updates":False})
    win.open_path(str(make_pdf()))
    assert win.ribbon_stack.currentIndex() == win.ribbon_tabs["File"][0]
    assert win.ribbon_tabs["Home"] == win.ribbon_tabs["File"]  # earlier name still works
    expected=["File","Edit PDF","Comment","Pages","Convert","Forms & Sign","Protect","Check","View"]
    assert win.ribbon_tabs["Review"] == win.ribbon_tabs["Check"]   # earlier name still works
    buttons=win.ribbon.findChildren(QToolButton,"RibbonTab")
    assert [b.text().replace("&&", "&") for b in buttons] == expected
    for b in buttons: assert b.toolTip() and b.accessibleName()
    win.select_ribbon_tab("File")
    buttons[0].setFocus();QTest.keyClick(buttons[0],Qt.Key.Key_Right)
    assert win.ribbon_stack.currentIndex() == win.ribbon_tabs["Edit PDF"][0]
    assert win._tool_actions[Tool.SELECT].property("command_path") == "Always available"
    from PyQt6.QtGui import QAction
    actions={a.text().replace("&&", "&"):a for a in win.findChildren(QAction)}
    for label,tab in (("Place signature","Forms & Sign"),("Recognize text (OCR)","Convert"),("Batch processing","Convert"),("Apply redactions","Protect"),("Attachments","File")):
        assert actions[label].property("command_path").startswith(tab+" > ")
    palette=CommandPalette(win);palette._refilter("OCR")
    assert any("Recognize text" in palette.list.item(i).text() and "Convert >" in palette.list.item(i).text() for i in range(palette.list.count()))
    palette.close()


def test_sanitize_keeps_usage_rights_permission_lists(make_state):
    import io
    from pypdf import PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject
    from app.security.sanitize import sanitize
    state=make_state()
    writer=PdfWriter(clone_from=io.BytesIO(state.snapshot()))
    writer.root_object[NameObject('/BMOTestPermissions')]=DictionaryObject({NameObject('/Annots'):ArrayObject([NameObject('/Create'),NameObject('/Delete')])})
    data=io.BytesIO();writer.write(data);state.load_bytes(data.getvalue())
    sanitize(state)
    assert "Alpha bravo" in state.doc[0].get_text()


def test_object_inspector_controls_do_not_overlap_at_large_font(window,qt_app,make_pdf):
    from PyQt6.QtWidgets import QWidget
    from app.ui import theme
    win,_=window({"check_for_updates":False})
    win.open_path(str(make_pdf()))
    try:
        theme.apply_theme(qt_app,"dark",200)
        win.set_tool(Tool.SELECT)
        page=win.current_state().doc[0]
        annotation=page.add_text_annot((80,120),"Test note")
        win.right_panel.show_object({"kind":"annotation","name":"Text","page":0,
            "xref":annotation.xref,"rect":tuple(annotation.rect)})
        for _ in range(5): qt_app.processEvents()
        controls=sorted((w for w in win.right_panel._body.findChildren(QWidget,
            options=Qt.FindChildOption.FindDirectChildrenOnly) if not w.isHidden()),key=lambda w:w.y())
        assert len(controls)>=8
        # The refreshed inspector has two-column field groups. Test actual
        # intersections rather than requiring the old one-column structure.
        for i, previous in enumerate(controls):
            for current in controls[i+1:]:
                assert not previous.geometry().intersects(current.geometry()), (previous.objectName(), current.objectName())
    finally:
        theme.apply_theme(qt_app,"dark",100)
