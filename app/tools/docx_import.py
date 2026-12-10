"""Word (.docx) → PDF.

The reverse direction already exists in :mod:`app.tools.convert` (``export_docx``,
via pdf2docx). This closes the loop so a Word document can be brought straight
into BMO.

Three engines, tried best-first, so the result is as faithful as the machine
allows and never simply unavailable:

1. **Microsoft Word** — driven through PowerShell's COM automation. Highest
   fidelity by far, and needs no Python dependency: the machine either has Word
   or it doesn't.
2. **LibreOffice** — ``soffice --headless --convert-to pdf``. Also high
   fidelity, and the usual answer on machines without Office.
3. **Built-in** — python-docx to read, reportlab to write. Both already ship
   with BMO, so this always works offline. It covers headings, paragraphs with
   bold/italic, lists, tables and inline images; it does *not* reproduce
   columns, floating shapes, headers/footers or precise pagination, so callers
   should tell the user when they land on it rather than let them assume a
   pixel-perfect conversion.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

# Word/LibreOffice can sit thinking for a while on a large document, but must
# never hang the app forever.
_CONVERT_TIMEOUT = 180

_WORD_PATHS = (
    r"C:\Program Files\Microsoft Office\root\Office16\WINWORD.EXE",
    r"C:\Program Files (x86)\Microsoft Office\root\Office16\WINWORD.EXE",
    r"C:\Program Files\Microsoft Office\Office16\WINWORD.EXE",
)

_SOFFICE_PATHS = (
    # Windows
    r"C:\Program Files\LibreOffice\program\soffice.exe",
    r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    # Linux — distro packages usually land on PATH, but Snap and Flatpak
    # installs often don't.
    "/usr/bin/soffice",
    "/usr/lib/libreoffice/program/soffice",
    "/snap/bin/libreoffice",
    "/var/lib/flatpak/exports/bin/org.libreoffice.LibreOffice",
    # macOS
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
)


@dataclass(frozen=True)
class Engine:
    key: str          # "word" | "libreoffice" | "builtin"
    label: str
    fidelity: str


ENGINES = {
    "word": Engine("word", "Microsoft Word", "Full fidelity"),
    "libreoffice": Engine("libreoffice", "LibreOffice", "High fidelity"),
    "builtin": Engine("builtin", "Built-in converter",
                      "Text, headings, lists, tables and images"),
}


def _no_window() -> dict:
    """Keep console windows from flashing up in a GUI app."""
    if os.name != "nt":
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    return {"startupinfo": startupinfo,
            "creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}


def word_path() -> str | None:
    """Microsoft Word, which drives the highest-fidelity conversion.

    Windows only — the engine is COM automation via PowerShell, so on Linux and
    macOS this returns None and LibreOffice (or the built-in renderer) is used.
    """
    if os.name != "nt":
        return None
    for candidate in _WORD_PATHS:
        if Path(candidate).exists():
            return candidate
    return None


def libreoffice_path() -> str | None:
    found = shutil.which("soffice") or shutil.which("soffice.exe")
    if found:
        return found
    for candidate in _SOFFICE_PATHS:
        if Path(candidate).exists():
            return candidate
    return None


def available_engines() -> list[Engine]:
    """Engines usable on this machine, best first. Never empty."""
    out: list[Engine] = []
    if word_path():
        out.append(ENGINES["word"])
    if libreoffice_path():
        out.append(ENGINES["libreoffice"])
    out.append(ENGINES["builtin"])
    return out


def best_engine() -> str:
    return available_engines()[0].key


# --------------------------------------------------------------- engine: Word
# File paths never become part of PowerShell source. They arrive as JSON on
# stdin and are only ever used as values. Quoting them into the script instead
# is unsafe: PowerShell also closes a single-quoted string on the typographic
# quotes ‘ ’ ‚ ‛, which Windows allows in file names, so a document named
# ``x’+$(…)+’.docx`` would run its embedded command. json.dumps escapes every
# non-ASCII character, so the console code page can't mangle the paths either.
_READ_CONFIG = "$cfg = [Console]::In.ReadToEnd() | ConvertFrom-Json\n"

_WORD_SCRIPT = _READ_CONFIG + """
$ErrorActionPreference = 'Stop'
$source = [string]$cfg.source
$target = [string]$cfg.target
$word = $null
try {
    $word = New-Object -ComObject Word.Application
    $word.Visible = $false
    $word.DisplayAlerts = 0
    $word.AutomationSecurity = 3
    $doc = $word.Documents.Open($source, [ref]$false, [ref]$true)
    $doc.SaveAs([ref]$target, [ref]17)
    $doc.Close([ref]$false)
} finally {
    if ($word -ne $null) { $word.Quit() }
}
"""


def _run_powershell(script: str, config: dict) -> subprocess.CompletedProcess:
    """Run a fixed *script*, handing it *config* as ``$cfg`` via stdin."""
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
        input=json.dumps(config), capture_output=True, text=True,
        timeout=_CONVERT_TIMEOUT, **_no_window())


def _convert_with_word(src: Path, dst: Path) -> None:
    # 17 == wdFormatPDF. Opened read-only with no add-ins prompt so a stray
    # dialog can't leave Word sitting invisible and blocked.
    proc = _run_powershell(_WORD_SCRIPT, {"source": str(src), "target": str(dst)})
    if proc.returncode != 0 or not dst.exists():
        raise RuntimeError((proc.stderr or "Word could not convert the file.").strip())


# -------------------------------------------------------- engine: LibreOffice
def _convert_with_libreoffice(src: Path, dst: Path) -> None:
    soffice = libreoffice_path()
    if not soffice:
        raise RuntimeError("LibreOffice isn't installed.")
    with tempfile.TemporaryDirectory() as outdir:
        proc = subprocess.run(
            [soffice, "--headless", "--norestore", "--convert-to", "pdf",
             "--outdir", outdir, str(src)],
            capture_output=True, text=True, timeout=_CONVERT_TIMEOUT, **_no_window())
        produced = Path(outdir) / (src.stem + ".pdf")
        if not produced.exists():
            raise RuntimeError(
                (proc.stderr or "LibreOffice could not convert the file.").strip())
        shutil.copyfile(produced, dst)


# ------------------------------------------------------------ engine: builtin
def _escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _runs_to_markup(paragraph) -> str:
    """Preserve bold/italic/underline, which carry most of a document's intent."""
    parts: list[str] = []
    for run in paragraph.runs:
        piece = _escape(run.text)
        if not piece:
            continue
        if run.bold:
            piece = f"<b>{piece}</b>"
        if run.italic:
            piece = f"<i>{piece}</i>"
        if run.underline:
            piece = f"<u>{piece}</u>"
        parts.append(piece)
    return "".join(parts) or _escape(paragraph.text)


def _convert_builtin(src: Path, dst: Path) -> None:
    import docx
    from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_RIGHT
    from reportlab.lib.pagesizes import LETTER
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import (
        Image as RLImage, ListFlowable, ListItem, PageBreak, Paragraph,
        SimpleDocTemplate, Spacer, Table, TableStyle,
    )
    from reportlab.lib import colors

    document = docx.Document(str(src))
    styles = getSampleStyleSheet()
    body = ParagraphStyle("BmoBody", parent=styles["BodyText"], spaceAfter=8,
                          leading=14)
    heading_styles = {
        1: ParagraphStyle("BmoH1", parent=styles["Heading1"], spaceBefore=14),
        2: ParagraphStyle("BmoH2", parent=styles["Heading2"], spaceBefore=12),
        3: ParagraphStyle("BmoH3", parent=styles["Heading3"], spaceBefore=10),
    }
    alignment = {"CENTER": TA_CENTER, "RIGHT": TA_RIGHT, "JUSTIFY": TA_JUSTIFY}

    flow: list = []
    pending_list: list[str] = []

    def flush_list() -> None:
        if pending_list:
            flow.append(ListFlowable(
                [ListItem(Paragraph(item, body)) for item in pending_list],
                bulletType="bullet", leftIndent=18))
            flow.append(Spacer(1, 6))
            pending_list.clear()

    # Walk body elements in document order so tables stay between the right
    # paragraphs instead of being appended at the end.
    for block in _iter_blocks(document):
        if block[0] == "p":
            paragraph = block[1]
            name = (paragraph.style.name or "").lower()
            text = _runs_to_markup(paragraph)
            if "list" in name:
                if text.strip():
                    pending_list.append(text)
                continue
            flush_list()
            if not text.strip():
                flow.append(Spacer(1, 6))
                continue
            if name.startswith("heading"):
                level = next((int(c) for c in name if c.isdigit()), 1)
                flow.append(Paragraph(text, heading_styles.get(min(level, 3),
                                                              heading_styles[3])))
            elif name.startswith("title"):
                flow.append(Paragraph(text, styles["Title"]))
            else:
                style = body
                align = getattr(paragraph.alignment, "name", None)
                if align in alignment:
                    style = ParagraphStyle(f"BmoBody{align}", parent=body,
                                           alignment=alignment[align])
                flow.append(Paragraph(text, style))
        else:
            flush_list()
            rows = [[Paragraph(_escape(cell.text), body) for cell in row.cells]
                    for row in block[1].rows]
            if rows:
                table = Table(rows, hAlign="LEFT")
                table.setStyle(TableStyle([
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9AA3B2")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#EEF2F7")),
                    ("LEFTPADDING", (0, 0), (-1, -1), 5),
                    ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ]))
                flow.append(table)
                flow.append(Spacer(1, 10))
    flush_list()

    for image in _iter_images(document):
        flow.append(PageBreak())
        flow.append(image_flowable(image, RLImage, inch))

    if not flow:
        flow.append(Paragraph("(This document had no readable content.)", body))

    SimpleDocTemplate(
        str(dst), pagesize=LETTER,
        leftMargin=inch, rightMargin=inch, topMargin=inch, bottomMargin=inch,
        title=src.stem,
    ).build(flow)


def _iter_blocks(document):
    """Yield ``("p", paragraph)`` / ``("t", table)`` in true document order."""
    from docx.table import Table as DocxTable
    from docx.text.paragraph import Paragraph as DocxParagraph

    body = document.element.body
    for child in body.iterchildren():
        tag = child.tag.split("}")[-1]
        if tag == "p":
            yield "p", DocxParagraph(child, document)
        elif tag == "tbl":
            yield "t", DocxTable(child, document)


def _iter_images(document) -> list[bytes]:
    out: list[bytes] = []
    for rel in document.part.rels.values():
        if "image" in rel.reltype:
            try:
                out.append(rel.target_part.blob)
            except Exception:
                continue
    return out


def image_flowable(blob: bytes, rl_image_cls, inch):
    """Scale an embedded image to fit the text column."""
    import io

    from PIL import Image as PILImage

    buffer = io.BytesIO(blob)
    with PILImage.open(io.BytesIO(blob)) as probe:
        width, height = probe.size
    max_width = 6.5 * inch
    scale = min(1.0, max_width / float(width or 1))
    return rl_image_cls(buffer, width=width * scale, height=height * scale)


# -------------------------------------------------------------------- driver
def convert_to_pdf(src: str | Path, dst: str | Path, *, engine: str = "auto",
                   progress: Callable[[int, int, str], bool] | None = None) -> str:
    """Convert a .docx to PDF at *dst*. Returns the engine key actually used.

    With ``engine="auto"`` each available engine is tried in order, so a broken
    Word installation degrades to LibreOffice or the built-in renderer instead
    of failing outright.
    """
    src, dst = Path(src), Path(dst)
    if not src.exists():
        raise FileNotFoundError(str(src))
    dst.parent.mkdir(parents=True, exist_ok=True)

    if engine == "auto":
        order = [e.key for e in available_engines()]
    else:
        order = [engine]

    runners = {
        "word": _convert_with_word,
        "libreoffice": _convert_with_libreoffice,
        "builtin": _convert_builtin,
    }

    errors: list[str] = []
    for key in order:
        runner = runners.get(key)
        if runner is None:
            continue
        if progress is not None and progress(0, 0, f"Converting with {ENGINES[key].label}…"):
            raise RuntimeError("Cancelled.")
        try:
            runner(src, dst)
            if dst.exists() and dst.stat().st_size > 0:
                return key
            errors.append(f"{ENGINES[key].label}: produced no output")
        except Exception as exc:
            errors.append(f"{ENGINES[key].label}: {exc}")
    raise RuntimeError("Could not convert the document.\n\n" + "\n".join(errors))
