"""Page operations: merge, delete, reorder, rotate, extract, split."""
from __future__ import annotations

import fitz
import pytest

from app.tools import page_manager as pm


def page_text(state, index):
    return state.doc[index].get_text("text")


def test_merge_appends_pages(make_state, make_pdf):
    state = make_state()
    other = make_pdf(texts=("Merged one", "Merged two"), name="other.pdf")
    added = pm.merge(state, other)
    assert added == 2
    assert state.page_count == 5
    assert "Merged one" in page_text(state, 3)
    assert state.is_modified


def test_merge_insert_before_current(make_state, make_pdf):
    state = make_state()
    other = make_pdf(texts=("Inserted",), name="other.pdf")
    pm.merge(state, other, insert_at=0)
    assert "Inserted" in page_text(state, 0)
    assert state.page_count == 4


def test_merge_rejects_encrypted(make_state, tmp_path):
    state = make_state()
    doc = fitz.open()
    doc.new_page()
    locked = tmp_path / "locked.pdf"
    doc.save(str(locked), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="pw")
    doc.close()
    with pytest.raises(ValueError):
        pm.merge(state, locked)


def test_delete_pages(make_state):
    state = make_state()
    pm.delete_pages(state, [1])
    assert state.page_count == 2
    assert "Third page" in page_text(state, 1)


def test_delete_all_pages_refused(make_state):
    state = make_state()
    with pytest.raises(ValueError):
        pm.delete_pages(state, [0, 1, 2])
    assert state.page_count == 3


def test_reorder_and_reverse(make_state):
    state = make_state()
    pm.reverse(state)
    assert "Third page" in page_text(state, 0)
    assert "Alpha" in page_text(state, 2)


def test_reorder_invalid_raises(make_state):
    state = make_state()
    with pytest.raises(ValueError):
        pm.reorder(state, [0, 0, 1])


def test_move_page(make_state):
    state = make_state()
    pm.move_page(state, 0, 2)
    assert "Alpha" in page_text(state, 2)


def test_rotate(make_state):
    state = make_state()
    pm.rotate(state, [0], 90)
    assert state.doc[0].rotation == 90
    pm.rotate(state, [0], -90)
    assert state.doc[0].rotation == 0


def test_insert_blank_and_duplicate(make_state):
    state = make_state()
    pm.insert_blank(state, 0)
    assert state.page_count == 4
    assert page_text(state, 1).strip() == ""
    pm.duplicate(state, [0])
    assert state.page_count == 5
    assert "Alpha" in page_text(state, 1)


def test_extract_makes_independent_doc(make_state):
    state = make_state()
    out = pm.extract(state, [2, 0])
    assert out.page_count == 2
    assert "Third page" in out[0].get_text("text")
    assert "Alpha" in out[1].get_text("text")
    out.close()
    assert state.page_count == 3          # source untouched
    assert not state.is_modified


def test_split_at_and_every(make_state):
    state = make_state()
    parts = pm.split_at(state, 1)
    assert [p.page_count for p in parts] == [1, 2]
    for p in parts:
        p.close()
    singles = pm.split_every(state)
    assert len(singles) == 3
    for p in singles:
        p.close()


def test_save_split_documents(make_state, tmp_path):
    state = make_state()
    written = pm.save_split_documents(pm.split_every(state), tmp_path, "base")
    assert len(written) == 3
    assert all(p.exists() for p in written)
    assert written[0].name == "base_part01.pdf"


def test_undo_restores_deleted_page(make_state):
    state = make_state()
    pm.delete_pages(state, [0])
    assert state.page_count == 2
    assert state.undo()
    assert state.page_count == 3
    assert "Alpha" in page_text(state, 0)
