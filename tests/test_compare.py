"""Visual PDF comparison and report export."""
from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import fitz
from PyQt6.QtWidgets import QApplication

from app.tools import compare as compare_tool
from app.ui.dialogs.compare_dialog import CompareDialog


def _write_pdf(path, *, text="Shared text", marker_rect=None) -> None:
    doc = fitz.open()
    try:
        page = doc.new_page()
        page.insert_text((72, 72), text, fontsize=14)
        if marker_rect is not None:
            page.draw_rect(marker_rect, color=(0.9, 0.1, 0.1), fill=(0.9, 0.1, 0.1))
        doc.save(path)
    finally:
        doc.close()


def test_compare_detects_visual_only_changes_and_renders_preview(tmp_path):
    original = tmp_path / "original.pdf"
    revised = tmp_path / "revised.pdf"
    _write_pdf(original, marker_rect=fitz.Rect(72, 120, 180, 185))
    _write_pdf(revised, marker_rect=fitz.Rect(255, 120, 363, 185))

    result = compare_tool.compare(original, revised)

    assert result.changed_count == 1
    diff = result.diffs[0]
    assert not diff.text_changed
    assert diff.visual_changed
    assert not diff.same
    assert diff.visual_difference_ratio > 0
    assert "Visual appearance differs" in compare_tool.diff_html(
        result, original.name, revised.name)
    assert compare_tool.render_page_png(original, 1).startswith(b"\x89PNG")


def test_compare_page_statuses_and_exports_reports(make_pdf, tmp_path):
    original = make_pdf(("First page",), "original.pdf")
    revised = make_pdf(("First page", "Added page"), "revised.pdf")

    result = compare_tool.compare(original, revised)

    assert result.diffs[0].same
    assert result.diffs[1].status == "added"
    assert result.changed_count == 1
    assert "Visual changed" in compare_tool.report_csv(result)

    csv_path = tmp_path / "report.csv"
    pdf_path = tmp_path / "report.pdf"
    compare_tool.export_report(result, csv_path, original.name, revised.name)
    compare_tool.export_report(result, pdf_path, original.name, revised.name)
    assert "added" in csv_path.read_text(encoding="utf-8")
    report = fitz.open(pdf_path)
    try:
        assert report.page_count == 1
    finally:
        report.close()


def test_compare_dialog_switches_between_visual_modes(tmp_path):
    app = QApplication.instance() or QApplication([])
    original = tmp_path / "original.pdf"
    revised = tmp_path / "revised.pdf"
    _write_pdf(original, marker_rect=fitz.Rect(72, 120, 180, 185))
    _write_pdf(revised, marker_rect=fitz.Rect(255, 120, 363, 185))

    dialog = CompareDialog(initial_a=str(original))
    dialog.path_b.setText(str(revised))
    dialog._run()
    from PyQt6.QtTest import QTest
    import time
    deadline = time.monotonic() + 20
    while dialog._result is None and time.monotonic() < deadline:
        QTest.qWait(25)
    app.processEvents()

    assert dialog.page_list.count() == 1
    assert not dialog.left_preview.pixmap().isNull()
    dialog.mode.setCurrentIndex(2)
    app.processEvents()
    assert dialog.right_column.isHidden()
    assert not dialog.left_preview.pixmap().isNull()
    dialog.close()


def test_inserted_cover_and_moved_pages_align(make_pdf):
    a = make_pdf(("First", "Second", "Third"), "alignment-a.pdf")
    b = make_pdf(("New cover", "First", "Second", "Third"), "alignment-b.pdf")
    result = compare_tool.compare(a, b)
    assert result.changed_count == 1
    assert result.diffs[0].status == "added"
    assert [(d.a_page, d.b_page) for d in result.diffs[1:]] == [(1, 2), (2, 3), (3, 4)]
    c = make_pdf(("Third", "First", "Second"), "moved.pdf")
    result = compare_tool.compare(a, c)
    assert len([d for d in result.diffs if d.status == "moved"]) == 1
    assert result.diffs[0].a_page == 3


def test_word_change_rectangles(make_pdf):
    a = make_pdf(("A small original sentence",), "words-a.pdf")
    b = make_pdf(("A small revised sentence",), "words-b.pdf")
    diff = compare_tool.compare(a, b).diffs[0]
    assert diff.a_changes and diff.b_changes
    assert len(diff.a_changes) == len(diff.b_changes) == 1
