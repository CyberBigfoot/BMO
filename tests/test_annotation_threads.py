"""Stable annotation identity, reply threads, and comment search."""
from __future__ import annotations

import fitz
import pytest
from PyQt6.QtGui import QColor

from app.editor import annotation_tools as at
from app.viewer.search_panel import _search_document


def _page_with_note(text: str = "Please clarify clause 4"):
    doc = fitz.open()
    page = doc.new_page()
    note = at.add_note(page, fitz.Point(72, 100), text, QColor("#F2D544"))
    return doc, page, note


def _roundtrip(doc: fitz.Document) -> fitz.Document:
    """Save the way DocumentState.save does — garbage=3 renumbers xrefs."""
    return fitz.open(stream=doc.tobytes(garbage=3, deflate=True), filetype="pdf")


# ----------------------------------------------------------- stable ids
def test_deleting_a_comment_renumbers_the_survivors():
    """The premise of the whole feature: xref-keyed metadata is unsafe.

    Deleting an annotation leaves a gap that ``garbage=3`` compacts, so the
    remaining annotations get *different* xrefs. Review status keyed by xref
    then attaches to the wrong comment — silently wrong data, not just lost.
    """
    doc, page, _ = _page_with_note()
    for n in range(3):
        at.add_note(page, fitz.Point(72, 140 + n * 20), f"note {n}", QColor("#F2D544"))
    page.delete_annot(list(page.annots())[1])

    before_xrefs = [a.xref for a in page.annots()]
    before_ids = [a.info.get("id") for a in page.annots()]

    reopened = _roundtrip(doc)
    try:
        survivors = list(reopened[0].annots())
        assert [a.xref for a in survivors] != before_xrefs, "xrefs shifted"
        assert [a.info.get("id") for a in survivors] == before_ids, \
            "/NM ids must survive where xrefs don't"
    finally:
        reopened.close()
        doc.close()


def test_bmo_ids_survive_the_save_that_shifts_xrefs():
    doc, page, _ = _page_with_note()
    before = {e["annotation_id"] for e in at.list_annotations(doc)}
    assert all(i.startswith("bmo-") for i in before)

    reopened = _roundtrip(doc)
    try:
        after = {e["annotation_id"] for e in at.list_annotations(reopened)}
        assert after == before
    finally:
        reopened.close()
        doc.close()


def test_ids_are_unique_across_annotations():
    doc = fitz.open()
    page = doc.new_page()
    for n in range(6):
        at.add_note(page, fitz.Point(72, 90 + n * 20), f"n{n}", QColor("#F2D544"))

    ids = [e["annotation_id"] for e in at.list_annotations(doc)]
    assert len(set(ids)) == len(ids)
    doc.close()


def test_stamp_id_is_idempotent():
    doc, page, note = _page_with_note()
    first = at.stamp_id(page, note)
    assert at.stamp_id(page, note) == first
    doc.close()


def test_foreign_annotations_get_unique_session_ids():
    """Annotations from other tools have no /NM and must not all collide."""
    doc = fitz.open()
    page = doc.new_page()
    for n in range(3):
        a = page.add_text_annot(fitz.Point(72, 90 + n * 20), f"external {n}")
        a.update()

    ids = [e["annotation_id"] for e in at.list_annotations(doc)]
    assert all(i.startswith("xref-") for i in ids)
    assert len(set(ids)) == 3
    doc.close()


# -------------------------------------------------------------- threads
def test_reply_points_at_its_parent():
    doc, page, note = _page_with_note()
    reply = at.add_reply(page, note, "Agreed.", author="Bob")

    assert reply.irt_xref == note.xref
    assert doc.xref_get_key(reply.xref, "RT")[1] == "/R"
    doc.close()


def test_threads_nest_and_survive_a_save():
    doc, page, note = _page_with_note()
    at.add_reply(page, note, "Agreed, rewording.", author="Bob")
    at.add_reply(page, note, "Done in v3.", author="Ada")

    reopened = _roundtrip(doc)
    try:
        threads = at.list_threads(reopened)
        assert len(threads) == 1, "replies must not appear as top-level items"
        assert [r["author"] for r in threads[0]["replies"]] == ["Bob", "Ada"]
        assert threads[0]["content"] == "Please clarify clause 4"
    finally:
        reopened.close()
        doc.close()


def test_replies_are_hidden_from_the_page():
    """Otherwise every reply stacks another icon on top of its parent."""
    doc, page, note = _page_with_note()
    reply = at.add_reply(page, note, "Agreed.")

    assert reply.flags & fitz.PDF_ANNOT_IS_HIDDEN
    doc.close()


def test_summary_still_works_with_replies_present():
    doc, page, note = _page_with_note()
    at.add_reply(page, note, "Agreed.", author="Bob")

    summary = at.summary_markdown(doc, "contract.pdf")

    assert "Please clarify clause 4" in summary
    assert "Agreed." in summary
    doc.close()


# ------------------------------------------------------- comment search
def test_search_can_include_comments():
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Body text about widgets", fontsize=12)
    note = at.add_note(page, fitz.Point(200, 150), "check the flange", QColor("#F2D544"))
    at.add_reply(page, note, "flange confirmed", author="Ada")

    def run(include):
        return _search_document(doc, "flange", case_sensitive=False, regex=False,
                                page_numbers=(0,), interrupted=lambda: False,
                                include_comments=include)

    assert run(False) == []
    assert len(run(True)) == 2
    assert all(r.snippet.startswith("[Comment]") for r in run(True))
    doc.close()


def test_including_comments_does_not_break_body_search():
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 100), "Body text about widgets", fontsize=12)
    at.add_note(page, fitz.Point(200, 150), "unrelated", QColor("#F2D544"))

    results = _search_document(doc, "widgets", case_sensitive=False, regex=False,
                               page_numbers=(0,), interrupted=lambda: False,
                               include_comments=True)

    assert len(results) == 1
    assert not results[0].snippet.startswith("[Comment]")
    doc.close()
