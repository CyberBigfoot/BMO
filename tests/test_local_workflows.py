"""Exercise the local workflows through their window commands and real PDF outputs."""
from pathlib import Path

import fitz
import pytest
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFileDialog, QListWidget, QMessageBox
from PIL import Image

from app.editor import fill_profile
from app.tools import packet, pdf_folders
from app.ui.dialogs import folder_search_dialog as folders
from app.ui.dialogs import packet_dialog as packets
from app.ui.dialogs import profile_fill_dialog as profiles
from app.ui.dialogs import sharing_check_dialog as sharing
from test_window_layout_state import qt_app, window


def report(*_):
    return False


@pytest.fixture
def app_window(window, monkeypatch):
    win, _ = window({"check_for_updates": False, "welcome_shown": True,
                     "default_prompt_shown": True, "auto_save_interval": 0})
    monkeypatch.setattr(QMessageBox, "question", lambda *args: QMessageBox.StandardButton.Discard)
    monkeypatch.setattr(QMessageBox, "warning", lambda _, title, msg, *args: pytest.fail(f"{title}: {msg}"))
    return win


def test_build_packet_from_home_review_order_template_and_clickable_contents(app_window, make_pdf, tmp_path, monkeypatch):
    source = make_pdf(("Terms", "Terms", " ", "Fees"), name="Agreement.pdf")
    image = tmp_path / "Receipt.png"
    Image.new("RGB", (180, 100), "blue").save(image)
    before = source.read_bytes()
    target = tmp_path / "Submission.pdf"
    template = tmp_path / "packet.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda _, title, *args:
                        (str(template if "template" in title else target), ""))
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *_: (str(template), ""))

    opened = []
    def sources(dlg):
        if opened:
            return False
        opened.append(True)
        dlg.add_paths([source, image])
        dlg.title.setText("Bid documents")
        dlg.save_template()
        dlg.files.clear()
        dlg.load_template()
        assert dlg.paths() == list(map(str, (source, image)))
        return True

    def review(dlg):
        assert "Looks like" in dlg.pages.item(1).text()
        assert "Possibly blank" in dlg.pages.item(2).text()
        for i in (1, 2):
            dlg.pages.item(i).setCheckState(Qt.CheckState.Unchecked)
        dlg.pages.setCurrentRow(4)
        packets.move_selected(dlg.pages, -1)
        assert dlg.order() == [0, 4, 3]
        return True

    monkeypatch.setattr(packets.PacketSources, "exec", sources)
    monkeypatch.setattr(packets.PageReview, "exec", review)
    app_window.home.packet_button.click()
    assert app_window.current_state().path == target
    assert source.read_bytes() == before
    with fitz.open(target) as doc:
        assert doc.metadata["title"] == "Bid documents"
        assert len(doc) == 4 and "Terms" in doc[1].get_text() and doc[2].get_images() and "Fees" in doc[3].get_text()
        assert [link["page"] for link in doc[0].get_links()] == [1, 2, 3]
        assert [row[2] for row in doc.get_toc()] == [1, 2, 3, 4]


def test_profile_confirmations_private_storage_and_undo(app_window, tmp_path, monkeypatch):
    source = tmp_path / "form.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        for i, (name, value, flags) in enumerate([("emailAddress", "", 0), ("Company", "Existing", 0),
                                                  ("First name", "", 1), ("Password", "", 8192)]):
            field = fitz.Widget()
            field.field_type = fitz.PDF_WIDGET_TYPE_TEXT
            field.field_name, field.field_value, field.field_flags = name, value, flags
            field.rect = fitz.Rect(20, 30+45*i, 260, 55+45*i)
            page.add_widget(field)
        doc.save(source)
    app_window.open_path(source)

    def edit(dlg):
        dlg.inputs["Email"].setText("morgan@example.test")
        dlg.inputs["Company"].setText("BMO Ltd")
        dlg.accept()
        return dlg.result()

    def review(dlg):
        assert dlg.values() == {"emailAddress": "morgan@example.test"}
        assert len(dlg.rows) == 2
        return True

    monkeypatch.setattr(profiles.ProfileDialog, "exec", edit)
    monkeypatch.setattr(profiles.FieldReview, "exec", review)
    app_window.fill_from_profile()
    state = app_window.current_state()
    assert fill_profile.fields(state.doc)["emailAddress"][2] == "morgan@example.test"
    assert fill_profile.fields(state.doc)["Company"][2] == "Existing"
    target = tmp_path / "filled.pdf"
    state.save(target)
    with fitz.open(target) as saved:
        assert fill_profile.fields(saved)["emailAddress"][2] == "morgan@example.test"
    assert state.undo() and not fill_profile.fields(state.doc)["emailAddress"][2]
    assert b"morgan" not in fill_profile.profile_path("Personal").read_bytes()
    assert fill_profile.load("Personal")["Email"] == "morgan@example.test"


def test_sharing_check_reads_the_saved_copy_and_locates_findings(app_window, tmp_path, monkeypatch):
    source = tmp_path / "share.pdf"
    with fitz.open() as doc:
        doc.new_page()
        page = doc.new_page()
        page.insert_text((42, 80), "Private reference")
        page.add_text_annot((40, 90), "Review this")
        page.add_redact_annot(fitz.Rect(40, 60, 130, 86))
        field = fitz.Widget()
        field.field_type = fitz.PDF_WIDGET_TYPE_TEXT
        field.field_name, field.field_value, field.rect = "Name", "Morgan", fitz.Rect(30, 140, 280, 170)
        page.add_widget(field)
        doc.embfile_add("memo.txt", b"test")
        doc.set_metadata({"author": "Saved Author"})
        doc.save(source)
    app_window.open_path(source)
    state = app_window.current_state()
    original = source.read_bytes()
    state.doc.set_metadata({"author": "Unsaved Author"})
    state.sharing_terms.add("Private reference")
    state.mark_modified()

    def choose(dlg):
        assert Path(dlg.path.text()) == source and "Private reference" in dlg.terms.toPlainText()
        return True

    def review(dlg):
        listing = dlg.findChild(QListWidget)
        items = [listing.item(i).text() for i in range(listing.count())]
        text = "\n".join(items)
        for label in ["Saved Author", "memo.txt", "p. 2 · Unapplied redaction", "p. 2 · Filled field",
                      "p. 2 · Annotation", "p. 2 · Searchable term"]:
            assert label in text
        assert "Unsaved Author" not in text
        listing.setCurrentRow(next(i for i, s in enumerate(items) if "Searchable term" in s))
        return True

    monkeypatch.setattr(sharing.SharingSource, "exec", choose)
    monkeypatch.setattr(sharing.SharingReport, "exec", review)
    app_window.check_before_sharing()
    assert source.read_bytes() == original
    state.undo()
    state.mark_saved()


def test_folder_search_opens_the_matching_page(app_window, make_pdf, tmp_path, monkeypatch, qt_app):
    nested = tmp_path / "selected" / "subfolder"
    nested.mkdir(parents=True)
    source = Path(make_pdf(("Opening", "Water heater warranty"), name="manual.pdf")).rename(nested/"Scan0047.PDF")
    make_pdf(("Water heater warranty",), name="outside.pdf")
    def search(dlg):
        dlg.folders.addItem(str(nested.parent))
        dlg.folders_changed()
        dlg.query.setText("WATER heater")
        dlg.search()
        assert dlg.results.count() == 1
        assert str(source) in dlg.results.item(0).toolTip()
        assert "warranty" in dlg.results.item(0).text()
        return True

    monkeypatch.setattr(folders.FolderSearch, "exec", search)
    app_window.home.folder_search_button.click()
    qt_app.processEvents()
    assert app_window.current_state().path == source
    assert app_window.current_canvas().current_page == 1


def test_ocr_search_and_packet_respect_copy_restrictions(tmp_path):
    source = tmp_path / "scan.pdf"
    with fitz.open() as text:
        text.new_page(width=350, height=150).insert_text((15, 65), "Warranty registration", fontsize=20)
        image = text[0].get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes("png")
    with fitz.open() as doc:
        page = doc.new_page(width=350, height=150)
        page.insert_image(page.rect, stream=image)
        doc.save(source)
        restricted = tmp_path / "locked.pdf"
        doc.save(restricted, encryption=fitz.PDF_ENCRYPT_AES_256, owner_pw="owner", permissions=0)
    hits, count, files, skipped, _ = pdf_folders.search(None, report, report, folders=[str(tmp_path)],
                                                       query="warranty", recognize=True)
    assert len(hits) == count == skipped == 1 and files == 2 and hits[0][0] == str(source)
    with pytest.raises(ValueError, match="restricts copying"):
        packet.prepare(None, report, report, paths=[restricted])
    prepared = packet.prepare(None, report, report, paths=[source], recognize=True)
    with fitz.open(stream=prepared.data, filetype="pdf") as doc:
        assert "warranty" in doc[0].get_text().lower()


def test_flat_form_creates_only_approved_fields(app_window, tmp_path, monkeypatch):
    source = tmp_path / "flat.pdf"
    with fitz.open() as doc:
        page = doc.new_page()
        for label, y in [("Email", 80), ("Company", 125)]:
            page.insert_text((25, y), label)
            page.draw_rect(fitz.Rect(110, y-16, 300, y+3))
        doc.save(source)
    app_window.open_path(source)
    def edit(dlg):
        dlg.inputs["Email"].setText("office@example.test")
        dlg.accept()
        return dlg.result()
    monkeypatch.setattr(profiles.ProfileDialog, "exec", edit)
    monkeypatch.setattr(profiles.FieldReview, "exec", lambda dlg: bool(dlg.values()))
    app_window.fill_from_profile()
    state = app_window.current_state()
    assert list(fill_profile.fields(state.doc)) == ["Email"]
    assert fill_profile.fields(state.doc)["Email"][2] == "office@example.test"
    assert state.undo() and not state.doc.is_form_pdf
    state.mark_saved()


def test_filling_one_field_does_not_require_finishing_the_form():
    from app.editor import form_automation
    with fitz.open() as doc:
        page = doc.new_page()
        for i, name in enumerate(["Email", "Visit date"]):
            w = fitz.Widget()
            w.field_name, w.field_type = name, fitz.PDF_WIDGET_TYPE_TEXT
            w.rect = fitz.Rect(40, 40+50*i, 290, 65+50*i)
            page.add_widget(w)
        data = doc.tobytes()
    rules = {"Visit date": {"kind": "date", "required": True}}
    result = form_automation.fill(data, {"Email": "office@example.test"}, config=rules, partial=True)
    with fitz.open(stream=result, filetype="pdf") as doc:
        assert fill_profile.fields(doc)["Visit date"][2] == ""
    with pytest.raises(ValueError, match="Visit date"):
        form_automation.fill(data, {"Email": "office@example.test"}, config=rules)
    with pytest.raises(ValueError, match="Visit date"):
        form_automation.fill(data, {"Visit date": "incorrect"}, config=rules, partial=True)


def test_packet_contents_links_span_two_pages():
    with fitz.open() as doc:
        names = [f"Section {n} & notes" for n in range(30)]
        pages = []
        for i, name in enumerate(names):
            doc.new_page().insert_text((50, 80), name)
            pages.append(packet.PacketPage(i, 0, ""))
        data = packet.assemble(doc, report, report, pages=pages, names=names,
                               order=list(range(len(doc))), title="Packet")
    with fitz.open(stream=data, filetype="pdf") as doc:
        assert len(doc) == 32
        assert [link["page"] for link in doc[1].get_links()] == [30, 31]
        assert "Section 29 & notes" in doc[1].get_text()
