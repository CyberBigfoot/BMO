"""Word (.docx) → PDF conversion.

Only the built-in engine is exercised here: it's the one that ships with BMO
and always runs. Word/LibreOffice are machine-dependent, so asserting on them
would make the suite pass or fail based on what's installed.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess

import fitz
import pytest

from app.tools import docx_import


@pytest.fixture
def sample_docx(tmp_path):
    import docx

    document = docx.Document()
    document.add_heading("Quarterly Report", 0)
    document.add_heading("Summary", level=1)
    paragraph = document.add_paragraph("Revenue was ")
    paragraph.add_run("up 14%").bold = True
    paragraph.add_run(" against forecast.")
    document.add_paragraph("First item", style="List Bullet")
    document.add_paragraph("Second item", style="List Bullet")
    table = document.add_table(rows=2, cols=3)
    for r, row in enumerate(table.rows):
        for c, cell in enumerate(row.cells):
            cell.text = f"r{r}c{c}"

    target = tmp_path / "report.docx"
    document.save(str(target))
    return target


def test_an_engine_is_always_available():
    """The built-in renderer means conversion is never simply unavailable."""
    engines = docx_import.available_engines()
    assert engines
    assert engines[-1].key == "builtin", "built-in must be the last resort"


def test_builtin_conversion_produces_a_readable_pdf(sample_docx, tmp_path):
    out = tmp_path / "report.pdf"

    used = docx_import.convert_to_pdf(sample_docx, out, engine="builtin")

    assert used == "builtin"
    assert out.exists() and out.stat().st_size > 0
    doc = fitz.open(str(out))
    try:
        text = "\n".join(page.get_text("text") for page in doc)
    finally:
        doc.close()
    assert "Quarterly Report" in text
    assert "Summary" in text
    assert "up 14%" in text, "bold runs must survive"
    assert "First item" in text and "Second item" in text, "list items must survive"
    assert "r1c2" in text, "table cells must survive"


def test_conversion_preserves_document_order(sample_docx, tmp_path):
    """Tables must stay between the right paragraphs, not pile up at the end."""
    out = tmp_path / "ordered.pdf"
    docx_import.convert_to_pdf(sample_docx, out, engine="builtin")

    doc = fitz.open(str(out))
    try:
        text = doc[0].get_text("text")
    finally:
        doc.close()
    assert text.index("Summary") < text.index("r0c0")


def test_empty_document_still_converts(tmp_path):
    import docx

    src = tmp_path / "empty.docx"
    docx.Document().save(str(src))
    out = tmp_path / "empty.pdf"

    docx_import.convert_to_pdf(src, out, engine="builtin")

    assert out.exists()
    doc = fitz.open(str(out))
    try:
        assert doc.page_count >= 1
    finally:
        doc.close()


def test_missing_source_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        docx_import.convert_to_pdf(tmp_path / "nope.docx", tmp_path / "o.pdf")


def test_failure_reports_every_engine_it_tried(tmp_path):
    """A corrupt file should explain what was attempted, not fail silently."""
    src = tmp_path / "broken.docx"
    src.write_bytes(b"this is not a docx at all")

    with pytest.raises(RuntimeError) as excinfo:
        docx_import.convert_to_pdf(src, tmp_path / "out.pdf", engine="builtin")

    assert "Built-in converter" in str(excinfo.value)


# A file name that broke out of the old single-quoted PowerShell string:
# PowerShell also ends a '…' string on the typographic quote ’ (U+2019).
HOSTILE_NAME = "it's x\u2019+$(Write-Output INJECTED)+\u2019.docx"


def test_word_engine_never_puts_paths_into_the_script(tmp_path, monkeypatch):
    """Paths reach PowerShell only as stdin data, never as script source."""
    src = tmp_path / HOSTILE_NAME
    dst = tmp_path / ("out " + HOSTILE_NAME.replace(".docx", ".pdf"))
    calls = []

    def fake_run(args, **kwargs):
        calls.append((args, kwargs))
        dst.write_bytes(b"%PDF-1.7\n")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(docx_import.subprocess, "run", fake_run)
    docx_import._convert_with_word(src, dst)

    (args, kwargs), = calls
    script = args[-1]
    assert script == docx_import._WORD_SCRIPT
    assert "INJECTED" not in script and "\u2019" not in script
    assert json.loads(kwargs["input"]) == {"source": str(src), "target": str(dst)}


@pytest.mark.skipif(os.name != "nt" or not shutil.which("powershell"),
                    reason="needs Windows PowerShell")
def test_powershell_receives_hostile_path_as_plain_text():
    """End to end through real PowerShell: the embedded command must not run."""
    proc = docx_import._run_powershell(
        docx_import._READ_CONFIG + "Write-Output ([string]$cfg.source)",
        {"source": "C:\\Docs\\" + HOSTILE_NAME})
    assert proc.returncode == 0, proc.stderr
    # Executed, the subexpression would collapse to "xINJECTED".
    assert "$(Write-Output INJECTED)" in proc.stdout
    assert "xINJECTED" not in proc.stdout
