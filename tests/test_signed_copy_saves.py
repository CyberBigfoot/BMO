"""An acknowledged edited copy of a signed PDF must save normally afterwards.

Saving edits to a signed PDF correctly requires a separate copy. But that copy
kept the "protect signatures" flag, so every later Ctrl+S on it was refused
and forced yet another Save As, although its signatures were already broken.
"""
from __future__ import annotations

import pytest

from app.security import digital_signatures as ds
from app.state.document_state import DocumentState, SignedDocumentError

pytestmark = pytest.mark.skipif(not ds.is_available(), reason="pyhanko not installed")


@pytest.fixture
def signed_pdf(make_pdf, tmp_path):
    identity = tmp_path / "id.pfx"
    ds.create_self_signed_pfx(identity, "Copy Tester", "pw")
    signed = tmp_path / "signed.pdf"
    ds.sign_pdf(make_pdf(), signed, identity, "pw")
    return signed


def _annotate(state, text):
    state.begin_edit()
    state.doc[0].add_text_annot((100, 100), text)
    state.mark_modified()


def test_edited_copy_keeps_saving_and_original_stays_signed(signed_pdf, tmp_path):
    original_bytes = signed_pdf.read_bytes()
    state = DocumentState()
    state.open_path(signed_pdf)
    _annotate(state, "first edit")
    with pytest.raises(SignedDocumentError):
        state.save()                                   # never over the signed original
    copy = tmp_path / "signed-edited.pdf"
    state.save(copy, allow_signature_invalidation=True)
    assert state.path == copy and state.signatures_invalidated

    for n in range(2):                                 # ordinary saves of the copy
        _annotate(state, f"later edit {n}")
        state.save()
        assert not state.is_modified

    assert signed_pdf.read_bytes() == original_bytes
    assert all(r["intact"] for r in ds.validate_pdf(signed_pdf))


def test_reopened_copy_reports_no_intact_signatures(signed_pdf, tmp_path):
    # The health check marks a reopened copy as already invalidated when no
    # signature in the file is intact; this is the condition it relies on.
    state = DocumentState()
    state.open_path(signed_pdf)
    _annotate(state, "edit")
    copy = tmp_path / "copy.pdf"
    state.save(copy, allow_signature_invalidation=True)
    reports = ds.validate_pdf(copy)
    assert reports and not any(r["intact"] for r in reports)

    reopened = DocumentState()
    reopened.open_path(copy)
    assert reopened.has_signatures and not reopened.signatures_invalidated
    reopened.signatures_invalidated = True             # what the health check sets
    _annotate(reopened, "after reopening")
    reopened.save()
