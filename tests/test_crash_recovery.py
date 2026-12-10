"""Parking unsaved documents so a crash doesn't lose them."""
from __future__ import annotations

import json

import fitz
import pytest

from app.state import crash_recovery
from app.utils import paths


@pytest.fixture(autouse=True)
def isolated_appdata(tmp_path, monkeypatch):
    """Redirect %AppData%\\BMO so tests never touch the real profile."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    # paths.recovery_dir() derives from APPDATA on each call, so nothing to reset.
    yield
    crash_recovery.clear()


def _pdf_bytes(text: str = "unsaved work") -> bytes:
    doc = fitz.open()
    doc.new_page().insert_text((72, 100), text, fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


def test_stored_document_comes_back_as_pending():
    entry_id = crash_recovery.store(None, _pdf_bytes(), "Untitled.pdf")
    assert entry_id

    pending = crash_recovery.pending()
    assert len(pending) == 1
    assert pending[0].name == "Untitled.pdf"
    assert pending[0].entry_id == entry_id

    # The parked copy must be a readable PDF, not a truncated write.
    doc = fitz.open(stream=pending[0].document.read_bytes(), filetype="pdf")
    assert doc.page_count == 1
    assert "unsaved work" in doc[0].get_text("text")
    doc.close()


def test_repeated_stores_reuse_the_entry_instead_of_piling_up():
    """Auto-save ticks every few minutes; it must not leave a file per tick."""
    entry_id = crash_recovery.store(None, _pdf_bytes("v1"), "Untitled.pdf")
    for n in range(4):
        same = crash_recovery.store(entry_id, _pdf_bytes(f"v{n + 2}"), "Untitled.pdf")
        assert same == entry_id

    assert len(crash_recovery.pending()) == 1
    assert len(list(paths.recovery_dir().glob("*.pdf"))) == 1


def test_discard_removes_entry_and_file():
    entry_id = crash_recovery.store(None, _pdf_bytes(), "Untitled.pdf")
    document = crash_recovery.pending()[0].document

    crash_recovery.discard(entry_id)

    assert crash_recovery.pending() == []
    assert not document.exists()


def test_clear_wipes_everything_for_a_clean_exit():
    crash_recovery.store(None, _pdf_bytes(), "One.pdf")
    crash_recovery.store(None, _pdf_bytes(), "Two.pdf")
    assert len(crash_recovery.pending()) == 2

    crash_recovery.clear()

    assert crash_recovery.pending() == []
    assert list(paths.recovery_dir().glob("*.pdf")) == []


def test_corrupt_manifest_is_survivable():
    crash_recovery.store(None, _pdf_bytes(), "Untitled.pdf")
    (paths.recovery_dir() / crash_recovery.MANIFEST_NAME).write_text(
        "{not json at all", encoding="utf-8")

    # Independent sidecars retain the document when the central index is corrupt.
    assert len(crash_recovery.pending()) == 1


def test_entry_without_its_file_is_skipped():
    entry_id = crash_recovery.store(None, _pdf_bytes(), "Untitled.pdf")
    (paths.recovery_dir() / f"{entry_id}.pdf").unlink()

    assert crash_recovery.pending() == []


def test_manifest_records_the_display_name():
    crash_recovery.store(None, _pdf_bytes(), "Scanned booklet.pdf")
    raw = json.loads(
        (paths.recovery_dir() / crash_recovery.MANIFEST_NAME).read_text(encoding="utf-8"))

    assert [m["name"] for m in raw.values()] == ["Scanned booklet.pdf"]


def test_startup_does_not_offer_an_active_windows_session():
    import os
    if os.name != "nt":
        pytest.skip("Windows process creation-time check")
    crash_recovery.store(None, _pdf_bytes(), "Still editing.pdf")
    assert crash_recovery.pending()
    assert crash_recovery.pending(exclude_active=True) == []
