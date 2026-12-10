"""Pattern presets, their validators, and the mark→apply path."""
from __future__ import annotations

import fitz
import pytest

from app.security import redaction, redaction_patterns as rp
from app.state.document_state import DocumentState
from app.tools import text_match


def _doc(*lines: str, fontsize: int = 11) -> fitz.Document:
    doc = fitz.open()
    page = doc.new_page()
    for n, line in enumerate(lines):
        page.insert_text((60, 90 + n * 24), line, fontsize=fontsize)
    return doc


def _state(tmp_path, *lines: str) -> DocumentState:
    doc = _doc(*lines)
    target = tmp_path / "scan.pdf"
    doc.save(str(target))
    doc.close()
    state = DocumentState()
    state.open_path(target)
    return state


# ------------------------------------------------------------- validators
@pytest.mark.parametrize("number", ["4111 1111 1111 1111", "4111111111111111",
                                    "5500-0000-0000-0004"])
def test_luhn_accepts_real_card_numbers(number):
    assert rp.luhn_valid(number)


@pytest.mark.parametrize("number", ["4111 1111 1111 1112", "1234567890123456",
                                    "9999 9999 9999 9999"])
def test_luhn_rejects_invoice_like_numbers(number):
    """Without this check, order and invoice numbers flood the review table."""
    assert not rp.luhn_valid(number)


def test_iban_mod97():
    assert rp.iban_valid("GB82 WEST 1234 5698 7654 32")
    assert not rp.iban_valid("GB82 WEST 1234 5698 7654 33")


def test_ssn_rejects_never_issued_ranges():
    assert rp.ssn_valid("123-45-6789")
    for placeholder in ("000-12-3456", "666-12-3456", "900-12-3456",
                        "123-00-6789", "123-45-0000"):
        assert not rp.ssn_valid(placeholder), placeholder


# ------------------------------------------------------------------ scan
def test_scan_finds_each_preset(tmp_path):
    state = _state(
        tmp_path,
        "SSN 123-45-6789 on file",
        "Card 4111 1111 1111 1111 expires soon",
        "Contact ada@example.com or 555-123-4567",
    )
    result = rp.scan(state.doc, ["ssn", "credit_card", "email", "phone_us"])
    found = {f.preset_key for f in result.findings}

    assert {"ssn", "credit_card", "email", "phone_us"} <= found
    assert all(f.locatable for f in result.findings)


def test_scan_skips_luhn_failures(tmp_path):
    state = _state(tmp_path, "Invoice 1234567890123456 total due")

    result = rp.scan(state.doc, ["credit_card"])

    assert result.findings == []


def test_scan_reports_matches_it_cannot_locate(tmp_path):
    """Unlocatable matches must surface, never be dropped silently."""
    from app.tools.text_match import Match

    real = text_match.find_matches

    def unlocatable(page, page_number, needle, **kwargs):
        return [Match(page_number, None, "123-45-6789", "…123-45-6789…")
                for _ in real(page, page_number, needle, **kwargs)]

    state = _state(tmp_path, "SSN 123-45-6789 on file")
    original, text_match.find_matches = text_match.find_matches, unlocatable
    try:
        result = rp.scan(state.doc, ["ssn"])
    finally:
        text_match.find_matches = original

    assert result.warnings, "a match with no rect must be reported as a warning"
    assert result.locatable == []


def test_scan_is_cancellable(tmp_path):
    state = _state(tmp_path, "SSN 123-45-6789")

    result = rp.scan(state.doc, ["ssn"], interrupted=lambda: True)

    assert result.cancelled


# ------------------------------------------------------------ mark + apply
def test_marking_is_one_undoable_operation(tmp_path):
    state = _state(tmp_path, "SSN 123-45-6789 and ada@example.com")
    result = rp.scan(state.doc, ["ssn", "email"])

    marked = redaction.mark_matches(state, [f.match for f in result.findings])

    assert marked == len(result.locatable) > 0
    assert redaction.count_pending(state) == marked
    assert state.undo(), "marking must be a single undo step"
    assert redaction.count_pending(state) == 0


def test_applying_really_removes_the_text(tmp_path):
    state = _state(tmp_path, "SSN 123-45-6789 on file")
    result = rp.scan(state.doc, ["ssn"])
    redaction.mark_matches(state, [f.match for f in result.findings])

    redaction.apply_redactions(state)

    # Re-open from saved bytes: the text must be gone from the file, not just
    # hidden behind a black box.
    reopened = fitz.open(stream=state.snapshot(), filetype="pdf")
    try:
        assert "123-45-6789" not in reopened[0].get_text("text")
    finally:
        reopened.close()


def test_repeated_terms_are_not_over_marked(tmp_path):
    """The quadratic bug: 3 matches of one token used to make 5 marks."""
    state = _state(tmp_path, "Call 555-1234 or 555-1234 or 555-9999")

    count = redaction.mark_text(state, r"555-\d{4}", regex=True)

    assert count == 3
    assert redaction.count_pending(state) == 3
