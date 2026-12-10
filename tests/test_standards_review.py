"""Real document round trips for tags, standards and coordinated signing."""
import io
import shutil
import fitz
import pytest
from pypdf import PdfReader
from app.tools import accessibility as tags, standards
from app.tools.shared_review import Project, ReviewConflict
from app.security import digital_signatures as ds


def source_pdf():
    with fitz.open() as doc:
        page = doc.new_page()
        page.insert_text((72, 72), "First paragraph")
        page.insert_text((72, 120), "Second paragraph")
        page.draw_rect(fitz.Rect(72, 150, 180, 200), color=(1, 0, 0))
        doc.set_metadata({"title": "Test document"})
        doc.set_toc([[1, "Start", 1]])
        return doc.tobytes()


def test_tags_order_semantics_preserve_appearance_and_catalog():
    source = source_pdf()
    data = tags.add_basic_tags(source, language="en-US")
    records = tags.inspect(data)
    paragraphs = [r for r in records if r["role"] == "P"]
    assert len(paragraphs) == 2
    data = tags.update_tag(data, paragraphs[0]["path"], role="TH", title="Heading", scope="Column", actual="First paragraph")
    assert tags.inspect(data)[2]["scope"] == "Column"
    data = tags.move_tag(data, paragraphs[0]["path"], 1)
    assert tags.inspect(data)[3]["role"] == "TH"
    data = tags.group_tags(data, [r["path"] for r in paragraphs], "TR")
    assert any(r["role"] == "TR" for r in tags.inspect(data))
    with fitz.open(stream=source, filetype="pdf") as before, fitz.open(stream=data, filetype="pdf") as after:
        assert before[0].get_pixmap().samples == after[0].get_pixmap().samples
        assert before[0].get_text() == after[0].get_text()
        assert before.get_toc() == after.get_toc()
        assert after.metadata["title"] == "Test document"
    root = PdfReader(io.BytesIO(data)).trailer["/Root"]
    assert root["/Lang"] == "en-US"
    assert len(root["/StructTreeRoot"]["/ParentTree"]["/Nums"]) == 2


@pytest.mark.skipif(not standards.validator_jar() or not shutil.which("java"), reason="optional veraPDF CLI not installed")
def test_real_verapdf_accepts_archive_and_rejects_plain_pdf(tmp_path):
    source = source_pdf()
    assert not standards.validate_bytes(source)["compliant"]
    with fitz.open(stream=source, filetype="pdf") as doc:
        archive = standards.raster_pdfa(doc, lambda *a: None, lambda: False, dpi=100)
    assert standards.validate_bytes(archive)["compliant"]
    from app.state.document_state import DocumentState
    state = DocumentState()
    state.load_bytes(archive)
    saved = state.save(tmp_path/"archive.pdf")
    assert standards.validate_bytes(saved.read_bytes())["compliant"]
    state.close()
    with fitz.open(stream=archive, filetype="pdf") as doc:
        assert len(doc) == 1
        assert not doc[0].get_text().strip()


def test_shared_versions_conflicts_comments_and_integrity(tmp_path):
    project = Project.create(tmp_path, "Review", source_pdf(), "Author")
    first = project.head()
    comment = project.comment(first["id"], "Reviewer", 1, "Please check the heading.")
    project.comment(first["id"], "Author", 1, "Checked.", reply_to=comment["id"])
    project.resolve(comment["id"], "Author", True)
    assert project.comments(first["id"])[0]["resolved"]
    assert len(Project(project.folder).comments(first["id"])) == 2
    new = project.publish(source_pdf(), "Author", expected=first["id"], note="Reviewed")
    with pytest.raises(ReviewConflict):
        project.publish(source_pdf(), "Reviewer", expected=first["id"])
    assert project.head()["id"] == new["id"]
    path = project.folder/"documents"/(new["sha256"]+".pdf")
    path.write_bytes(b"corrupt transfer")
    with pytest.raises(ValueError, match="integrity"):
        project.document(new)


def test_ordered_signing_records_actual_signatures(tmp_path):
    project = Project.create(tmp_path, "Agreement", source_pdf(), "Coordinator")
    version = project.head()
    request = project.request_signatures(version["id"], "Coordinator", ["Alice", "Bob"])
    assert "Alice" in project.invitation(request["id"])
    identity = tmp_path/"test.pfx"
    ds.create_self_signed_pfx(identity, "Test identity", "test")
    source = project.folder/"documents"/(version["sha256"]+".pdf")
    signed1, signed2 = tmp_path/"signed1.pdf", tmp_path/"signed2.pdf"
    ds.sign_pdf(source, signed1, identity, "test")
    receipt = project.receive(request["id"], signed1.read_bytes(), "Coordinator", expected_order=0)
    assert receipt["validation"][0]["intact"]
    assert not receipt["validation"][0]["trusted"]
    assert "To: Bob" in project.invitation(request["id"], reminder=True)
    with pytest.raises(ReviewConflict):
        project.receive(request["id"], signed1.read_bytes(), "Coordinator", expected_order=0)
    ds.sign_pdf(signed1, signed2, identity, "test")
    project.receive(request["id"], signed2.read_bytes(), "Coordinator", expected_order=1)
    record = project.completion_record(request["id"])
    assert record["complete"] and len(record["receipts"]) == 2


def test_unrelated_signed_return_cannot_complete_request(tmp_path):
    project = Project.create(tmp_path, "Agreement", source_pdf(), "Coordinator")
    request = project.request_signatures(project.head()["id"], "Coordinator", ["Signer"])
    with pytest.raises(ValueError, match="exact requested"):
        project.receive(request["id"], source_pdf(), "Coordinator", expected_order=0)
    assert not project.completion_record(request["id"])["complete"]
