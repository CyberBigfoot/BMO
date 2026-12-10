"""Complete document workflows identified by the Acrobat comparison review."""
import ast
from pathlib import Path

import fitz
import pytest

from app.state.document_state import DocumentState, SignedDocumentError
from app.security import digital_signatures as ds
from app.tools import compress, ocr


@pytest.mark.parametrize("operation", ["view", "edit", "undo", "compress"])
def test_existing_encryption_and_both_passwords_survive(make_pdf, tmp_path, operation):
    source = make_pdf()
    locked = tmp_path / "locked.pdf"
    # Editing must be permitted for the user password: BMO honors the flags
    # (see test_owner_permissions.py). Copying stays forbidden and is checked.
    with fitz.open(source) as doc:
        doc.save(locked, encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="reader",
                 owner_pw="owner", permissions=fitz.PDF_PERM_PRINT
                 | fitz.PDF_PERM_MODIFY | fitz.PDF_PERM_ANNOTATE)
    state = DocumentState()
    state.open_path(locked, password="reader")
    try:
        state.snapshot()  # the viewer always requests this before rendering
        if operation in ("edit", "undo"):
            state.begin_edit()
            state.doc[0].add_text_annot((200, 200), "Review")
            state.mark_modified()
            if operation == "undo":
                state.undo()
        elif operation == "compress":
            _, _, data = compress.optimize_preview(state)
            compress.apply_optimized(state, data)
        for i in range(2):
            output = tmp_path / f"saved-{i}.pdf"
            state.save(output)
            state.snapshot()
            with fitz.open(output) as check:
                assert check.needs_pass
                assert check.authenticate("reader")
                assert not check.permissions & fitz.PDF_PERM_COPY
                assert check.page_count == 3
            with fitz.open(output) as check:
                assert check.authenticate("owner") == 4
    finally:
        state.close()


def test_failed_replace_preserves_work_and_allows_retry(make_state, tmp_path, monkeypatch):
    state = make_state()
    original = state.path.read_bytes()
    state.begin_edit()
    state.doc[0].insert_text((72, 150), "UNSAVED WORK")
    state.mark_modified()
    with monkeypatch.context() as context:
        def fail(*args):
            raise PermissionError("destination locked")
        context.setattr("app.state.document_state.os.replace", fail)
        with pytest.raises(PermissionError):
            state.save()
    assert state.is_open and state.is_modified
    assert "UNSAVED WORK" in state.doc[0].get_text()
    assert state.path.read_bytes() == original
    state.save(tmp_path / "retry.pdf")
    assert not state.is_modified


def test_signed_unchanged_save_is_byte_exact_and_edits_protect_original(make_pdf, tmp_path):
    identity = tmp_path / "identity.pfx"
    ds.create_self_signed_pfx(identity, "Synthetic signer", "test")
    signed = tmp_path / "signed.pdf"
    ds.sign_pdf(make_pdf(), signed, identity, "test")
    original = signed.read_bytes()
    state = DocumentState()
    state.open_path(signed)
    try:
        assert state.has_signatures
        state.snapshot()
        copy = tmp_path / "copy.pdf"
        state.save(copy)
        assert copy.read_bytes() == original
        state.begin_edit()
        state.doc[0].insert_text((72, 150), "Changed")
        state.mark_modified()
        with pytest.raises(SignedDocumentError):
            state.save()
        with pytest.raises(SignedDocumentError):
            state.save(copy, allow_signature_invalidation=True)
        state.save(tmp_path / "edited.pdf", allow_signature_invalidation=True)
        assert signed.read_bytes() == original
    finally:
        state.close()


def test_ocr_preserves_catalog_page_geometry_and_annotations(tmp_path):
    if not ocr.is_available():
        pytest.skip("OCR data unavailable")
    with fitz.open() as content:
        page = content.new_page()
        page.insert_text((72, 100), "A scanned document for preservation testing", fontsize=18)
        image = page.get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes("png")
    with fitz.open() as source:
        page = source.new_page()
        page.insert_image(page.rect, stream=image)
        page.set_cropbox(fitz.Rect(20, 20, 580, 780))
        page.set_rotation(90)
        page.add_text_annot((120, 180), "Preserve this comment")
        source.set_toc([[1, "Chapter", 1]])
        source.set_metadata({"title": "Preserve title"})
        source.embfile_add("notes.txt", b"Preserve attachment")
        geometry = (page.rotation, page.cropbox)
        pixels = page.get_pixmap().tobytes("png")
        data, count = ocr.ocr_to_bytes(source, dpi=150)
    with fitz.open(stream=data, filetype="pdf") as result:
        assert count == 1 and "scanned document" in result[0].get_text()
        assert result.get_toc() == [[1, "Chapter", 1]]
        assert result.metadata["title"] == "Preserve title"
        assert result.embfile_get("notes.txt") == b"Preserve attachment"
        assert (result[0].rotation, result[0].cropbox) == geometry
        assert len(list(result[0].annots())) == 1
        assert result[0].get_pixmap().tobytes("png") == pixels


def test_no_duplicate_class_methods():
    for path in Path("app").rglob("*.py"):
        for cls in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(cls, ast.ClassDef):
                names = [node.name for node in cls.body if isinstance(node, ast.FunctionDef)
                         and not any(isinstance(d, ast.Attribute) and d.attr == "setter"
                                     for d in node.decorator_list)]
                assert len(names) == len(set(names)), f"Duplicate methods in {path}:{cls.name}"
