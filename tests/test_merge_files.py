"""Merging loose files into one PDF, and the Explorer plumbing behind it.

Covers app/tools/merge_files.py (the engine), app/utils/merge_queue.py (the
rendezvous that stops Explorer opening one dialog per selected file) and the
registry contract in app/utils/shell_merge.py.
"""
from __future__ import annotations

import json
import os
import time

import fitz
import pytest
from PIL import Image

from app.tools import merge_files
from app.utils import merge_queue, shell_merge


@pytest.fixture
def make_image(tmp_path):
    def _make(name="pic.png", size=(400, 300), color="skyblue"):
        target = tmp_path / name
        Image.new("RGB", size, color).save(target)
        return target
    return _make


# ------------------------------------------------------------------- engine
def test_merges_pdfs_and_pictures_in_the_given_order(make_pdf, make_image, tmp_path):
    first = make_pdf(("A", "B"), name="first.pdf")      # 2 pages
    picture = make_image()                              # 1 page
    second = make_pdf(("C",), name="second.pdf")        # 1 page
    out = tmp_path / "Merged.pdf"

    result = merge_files.merge_to_pdf([first, picture, second], out)

    assert result.output == out and out.exists()
    assert result.page_count == 4
    assert [p.name for p in result.merged] == ["first.pdf", "pic.png", "second.pdf"]
    assert result.skipped == ()
    with fitz.open(out) as doc:
        assert doc.page_count == 4
        # Page 3 came from the picture, so it carries an image and no text.
        assert doc[2].get_images()


def test_returns_bytes_when_no_output_path_is_given(make_pdf):
    data = merge_files.merged_pdf_bytes([make_pdf(("A",))])
    with fitz.open(stream=data, filetype="pdf") as doc:
        assert doc.page_count == 1


def test_bookmarks_nest_each_source_under_its_own_entry(make_pdf, tmp_path):
    first = make_pdf(("A", "B"), name="first.pdf")
    doc = fitz.open(first)
    doc.set_toc([[1, "Chapter", 1], [2, "Section", 2]])
    doc.saveIncr()
    doc.close()
    second = make_pdf(("C",), name="second.pdf")
    out = tmp_path / "Merged.pdf"

    merge_files.merge_to_pdf([first, second], out)

    with fitz.open(out) as merged:
        toc = merged.get_toc()
    assert toc[0] == [1, "first", 1]
    assert toc[1] == [2, "Chapter", 1]     # nested one level below its file
    assert toc[2] == [3, "Section", 2]
    assert toc[3] == [1, "second", 3]      # page offset by the first document


def test_bookmarks_can_be_turned_off(make_pdf, tmp_path):
    out = tmp_path / "Merged.pdf"
    merge_files.merge_to_pdf([make_pdf(("A",))], out, bookmarks=False)
    with fitz.open(out) as merged:
        assert merged.get_toc() == []


def test_an_encrypted_pdf_is_skipped_with_a_reason_not_a_crash(make_pdf, tmp_path):
    locked = tmp_path / "locked.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(str(locked), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret")
    doc.close()
    out = tmp_path / "Merged.pdf"

    result = merge_files.merge_to_pdf([make_pdf(("A",)), locked], out)

    assert result.page_count == 1
    assert [s.path.name for s in result.skipped] == ["locked.pdf"]
    assert "password" in result.skipped[0].reason


def test_a_missing_file_is_skipped_rather_than_raising(make_pdf, tmp_path):
    result = merge_files.merge_to_pdf(
        [make_pdf(("A",)), tmp_path / "ghost.pdf"], tmp_path / "Merged.pdf")
    assert result.page_count == 1
    assert result.skipped[0].reason == "file not found"


def test_raises_when_every_file_fails(tmp_path):
    with pytest.raises(RuntimeError, match="None of the files"):
        merge_files.merge_to_pdf([tmp_path / "ghost.pdf"], tmp_path / "out.pdf")


def test_raises_when_nothing_supported_was_supplied(tmp_path):
    junk = tmp_path / "notes.zzz"
    junk.write_text("not a document")
    with pytest.raises(ValueError, match="at least one"):
        merge_files.merge_to_pdf([junk], tmp_path / "out.pdf")


def test_refuses_to_overwrite_one_of_its_own_inputs(make_pdf):
    source = make_pdf(("A",))
    with pytest.raises(ValueError, match="overwrite"):
        merge_files.merge_to_pdf([source], source)


def test_progress_callback_can_cancel(make_pdf, tmp_path):
    out = tmp_path / "Merged.pdf"
    with pytest.raises(merge_files.MergeCancelled):
        merge_files.merge_to_pdf(
            [make_pdf(("A",), name="a.pdf"), make_pdf(("B",), name="b.pdf")], out,
            progress=lambda done, total, label: done >= 1)
    assert not out.exists()


def test_duplicates_and_unsupported_files_are_filtered(make_pdf, tmp_path):
    source = make_pdf(("A",))
    junk = tmp_path / "notes.zzz"
    junk.write_text("x")
    assert merge_files.filter_supported([source, source, junk]) == [source]


def test_kind_and_description_cover_every_supported_suffix():
    for suffix in merge_files.supported_suffixes():
        assert merge_files.kind_of(f"file{suffix}") is not None
        assert merge_files.describe(f"file{suffix}") != "Unsupported file"
    assert merge_files.kind_of("file.zzz") is None


def test_suggested_output_does_not_collide(make_pdf, tmp_path):
    source = make_pdf(("A",))
    assert merge_files.suggest_output([source]) == tmp_path / "Merged.pdf"
    (tmp_path / "Merged.pdf").write_bytes(b"%PDF-1.7\n")
    assert merge_files.suggest_output([source]) == tmp_path / "Merged (2).pdf"


# -------------------------------------------------------------------- queue
@pytest.fixture
def queue(tmp_path, monkeypatch):
    folder = tmp_path / "merge-queue"
    folder.mkdir()
    monkeypatch.setattr(merge_queue, "queue_dir", lambda: folder)
    return folder


def test_the_first_caller_owns_the_merge_and_the_rest_stand_down(queue):
    first = merge_queue.submit([r"C:\a.pdf"])
    second = merge_queue.submit([r"C:\b.png"])

    assert first is not None
    assert second is None, "a second launch must not open its own dialog"
    # The owner still collects what the loser dropped.
    assert first.collect(window=0) == [r"C:\a.pdf", r"C:\b.png"]


def test_collect_deduplicates_and_keeps_submission_order(queue):
    claim = merge_queue.submit([r"C:\a.pdf", r"C:\b.pdf"])
    merge_queue.submit([r"C:\B.pdf", r"C:\c.pdf"])   # case-insensitive dupe
    assert claim.collect(window=0) == [r"C:\a.pdf", r"C:\b.pdf", r"C:\c.pdf"]


def test_collect_releases_the_claim_so_a_later_merge_can_start(queue):
    first = merge_queue.submit([r"C:\a.pdf"])
    first.collect(window=0)
    assert not (queue / "owner.lock").exists()
    assert merge_queue.submit([r"C:\b.pdf"]) is not None


def test_collect_drains_the_queue_so_files_are_never_merged_twice(queue):
    claim = merge_queue.submit([r"C:\a.pdf"])
    claim.collect(window=0)
    assert merge_queue.submit([r"C:\b.pdf"]).collect(window=0) == [r"C:\b.pdf"]


def test_a_stale_lock_from_a_dead_process_is_taken_over(queue):
    (queue / "owner.lock").write_text("4242")
    old = time.time() - merge_queue.STALE_LOCK_SECONDS - 5
    os.utime(queue / "owner.lock", (old, old))
    assert merge_queue.submit([r"C:\a.pdf"]) is not None


def test_debris_from_an_abandoned_run_is_discarded_not_merged(queue):
    stale = queue / f"{1:020d}-999.json"
    stale.write_text(json.dumps({"paths": [r"C:\old.pdf"]}), encoding="utf-8")
    old = time.time() - merge_queue.STALE_DROP_SECONDS - 5
    os.utime(stale, (old, old))

    claim = merge_queue.submit([r"C:\new.pdf"])
    assert claim.collect(window=0) == [r"C:\new.pdf"]
    assert not stale.exists(), "stale drops should be cleaned up as they're passed"


def test_unreadable_drop_files_do_not_stop_the_merge(queue):
    (queue / f"{time.time_ns():020d}-1.json").write_text("{ not json", encoding="utf-8")
    claim = merge_queue.submit([r"C:\a.pdf"])
    assert claim.collect(window=0) == [r"C:\a.pdf"]


def test_collect_waits_out_the_coalescing_window(queue):
    claim = merge_queue.submit([r"C:\a.pdf"])
    started = time.monotonic()
    claim.collect(window=0.3)
    assert time.monotonic() - started >= 0.2


# ------------------------------------------------------------- shell verb
def test_every_mergeable_suffix_is_offered_in_explorer():
    """A type the engine can merge but Explorer never offers is invisible."""
    registered = set(shell_merge.MERGE_EXTENSIONS)
    assert merge_files.supported_suffixes() <= registered


def test_the_verb_key_is_shared_by_every_type():
    """Explorer only shows a verb on a mixed selection when the key name
    matches across all of it — so this must stay a single constant."""
    assert shell_merge.VERB and "\\" not in shell_merge.VERB
    assert shell_merge.MERGE_PERCEIVED_TYPES == ("image",)


def test_the_registered_command_asks_for_a_merge_and_takes_a_file():
    command = shell_merge.merge_command()
    assert "--merge" in command
    assert command.rstrip().endswith('"%1"')
    # The flag has to reach main.py ahead of the paths.
    import main
    assert main.MERGE_FLAG == "--merge"
