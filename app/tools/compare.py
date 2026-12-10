"""Local, page-by-page PDF comparison with text and visual signals.

The comparison deliberately stays offline: both documents are opened locally,
their text is compared, and each common page is rendered at a bounded preview
resolution to catch layout, colour, image, and scanned-page changes that a
text-only comparison cannot see.
"""
from __future__ import annotations

import csv
import difflib
import html
import io
import math
import hashlib
from itertools import zip_longest
from dataclasses import dataclass, field
from pathlib import Path

import fitz


_VISUAL_MAX_DIMENSION = 768
_VISUAL_SAMPLE_BUDGET = 180_000
_VISUAL_CHANNEL_TOLERANCE = 18


@dataclass(frozen=True)
class PageDiff:
    """The comparison outcome for one 1-based page number.

    The original five fields remain positional for callers that used the
    previous text-only API.  "same" now means both text and rendered
    appearance match, while the two visual fields explain visual-only changes.
    """

    page: int
    same: bool
    a_text: str
    b_text: str
    status: str                 # "same" | "changed" | "added" | "removed"
    visual_changed: bool = False
    visual_difference_ratio: float = 0.0

    a_page: int | None = None
    b_page: int | None = None
    a_changes: tuple = ()
    b_changes: tuple = ()

    @property
    def label(self):
        return f"A {self.a_page or '—'} / B {self.b_page or '—'}"

    @property
    def text_changed(self) -> bool:
        return self.a_text != self.b_text


@dataclass
class CompareResult:
    pages_a: int
    pages_b: int
    diffs: list[PageDiff] = field(default_factory=list)

    @property
    def changed_count(self) -> int:
        return sum(1 for diff in self.diffs if not diff.same)

    @property
    def changed_pages(self) -> list[PageDiff]:
        return [diff for diff in self.diffs if not diff.same]


def _open_pdf(path: str | Path) -> fitz.Document:
    doc = fitz.open(str(path))
    if doc.needs_pass:
        doc.close()
        raise ValueError("Password-protected PDFs must be opened before comparison.")
    return doc


def _page_texts(path: str | Path) -> list[str]:
    """Return extracted page text (kept for compatibility with prior callers)."""
    doc = _open_pdf(path)
    try:
        return [doc[i].get_text("text") for i in range(doc.page_count)]
    finally:
        doc.close()


def _preview_pixmap(page: fitz.Page, max_dimension: int, margin=0) -> fitz.Pixmap:
    """Render a page at a bounded resolution suitable for fast visual checks."""
    longest_side = max(float(page.rect.width), float(page.rect.height), 1.0)
    scale = min(2.0, max(0.25, max_dimension / longest_side))
    clip = fitz.Rect(page.rect)
    clip.y0 += min(margin, clip.height / 3)
    clip.y1 -= min(margin, clip.height / 3)
    return page.get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False, annots=True,
                           clip=clip, colorspace=fitz.csRGB)


def _visual_difference_ratio(page_a: fitz.Page, page_b: fitz.Page, margin=0, tolerance=18) -> float:
    """Return the proportion of materially different sampled render pixels.

    We sample rather than compare every source pixel so a long PDF remains
    responsive.  The channel tolerance ignores tiny anti-aliasing variance
    while still catching real layout and colour changes.
    """
    rect_a, rect_b = page_a.rect, page_b.rect
    if (abs(rect_a.width - rect_b.width) > 0.1 or
            abs(rect_a.height - rect_b.height) > 0.1):
        return 1.0

    pix_a = _preview_pixmap(page_a, _VISUAL_MAX_DIMENSION, margin)
    pix_b = _preview_pixmap(page_b, _VISUAL_MAX_DIMENSION, margin)
    if pix_a.width != pix_b.width or pix_a.height != pix_b.height:
        return 1.0

    width, height = pix_a.width, pix_a.height
    total_pixels = max(1, width * height)
    step = max(1, int(math.sqrt(total_pixels / _VISUAL_SAMPLE_BUDGET)))
    samples_a = memoryview(pix_a.samples)
    samples_b = memoryview(pix_b.samples)
    channels = min(pix_a.n, pix_b.n, 3)
    changed = 0
    checked = 0

    for y in range(0, height, step):
        row_a = y * pix_a.stride
        row_b = y * pix_b.stride
        for x in range(0, width, step):
            offset_a = row_a + x * pix_a.n
            offset_b = row_b + x * pix_b.n
            if any(
                abs(samples_a[offset_a + channel] - samples_b[offset_b + channel])
                > tolerance
                for channel in range(channels)
            ):
                changed += 1
            checked += 1
    return changed / max(checked, 1)


def _words(page, margin):
    words = page.get_text("words", sort=True)
    return [w for w in words if margin <= (fitz.Rect(w[:4]) * page.rotation_matrix).y0
            and (fitz.Rect(w[:4]) * page.rotation_matrix).y1 <= page.rect.height-margin]


def _word_changes(page_a, page_b, margin):
    a, b = _words(page_a, margin), _words(page_b, margin)
    ar, br = [], []
    for op, a0, a1, b0, b1 in difflib.SequenceMatcher(None, [w[4] for w in a],
                                                      [w[4] for w in b], autojunk=False).get_opcodes():
        if op != "equal":
            ar.extend(tuple(w[:4]) for w in a[a0:a1])
            br.extend(tuple(w[:4]) for w in b[b0:b1])
    return tuple(ar), tuple(br)


def compare(path_a: str | Path, path_b: str | Path, *, margin=0, tolerance=18,
            minimum_ratio=0.0, ignore_whitespace=False, progress=None, cancelled=lambda: False) -> CompareResult:
    """Align matching pages, then compare text and pixels within each pairing."""
    with _open_pdf(path_a) as doc_a, _open_pdf(path_b) as doc_b:
        texts, keys = [], []
        for doc in (doc_a, doc_b):
            tt, kk = [], []
            for page in doc:
                if cancelled():
                    raise InterruptedError("Comparison cancelled")
                text = (" ".join(w[4] for w in _words(page, margin)) if margin or ignore_whitespace
                        else page.get_text("text"))
                tt.append(text)
                key = " ".join(text.split())
                kk.append(("text", key) if key else ("scan", hashlib.sha256(
                    _preview_pixmap(page, 160, margin).samples).hexdigest()))
            texts.append(tt)
            keys.append(kk)
        opcodes = difflib.SequenceMatcher(None, keys[0], keys[1], autojunk=False).get_opcodes()
        pairs, unmatched_a, unmatched_b = [], set(), set()
        for op, a0, a1, b0, b1 in opcodes:
            if op == "equal":
                pairs.extend((a, b, False) for a, b in zip(range(a0, a1), range(b0, b1)))
            else:
                unmatched_a.update(range(a0, a1))
                unmatched_b.update(range(b0, b1))
        for a in sorted(unmatched_a.copy()):
            match = next((b for b in sorted(unmatched_b) if keys[0][a] == keys[1][b]), None)
            if match is not None:
                pairs.append((a, match, True))
                unmatched_a.remove(a)
                unmatched_b.remove(match)
        for op, a0, a1, b0, b1 in opcodes:
            if op != "equal":
                pairs.extend((a, b, False) for a, b in zip_longest(
                    [a for a in range(a0, a1) if a in unmatched_a],
                    [b for b in range(b0, b1) if b in unmatched_b]))
        pairs.sort(key=lambda p: (p[1] if p[1] is not None else p[0], p[0] or 0))
        diffs = []
        for done, (a, b, moved) in enumerate(pairs):
            if cancelled() or (progress and progress(done, len(pairs), "Comparing aligned pages")):
                raise InterruptedError("Comparison cancelled")
            at = texts[0][a] if a is not None else ""
            bt = texts[1][b] if b is not None else ""
            ar, br = (), ()
            if a is None or b is None:
                ratio, visual, same = 1.0, True, False
                status = "added" if a is None else "removed"
            else:
                ratio = _visual_difference_ratio(doc_a[a], doc_b[b], margin, tolerance)
                visual = ratio > minimum_ratio
                same = at == bt and not visual and not moved
                status = "moved" if moved else "same" if same else "changed"
                if at != bt:
                    ar, br = _word_changes(doc_a[a], doc_b[b], margin)
            diffs.append(PageDiff((b if b is not None else a)+1, same, at, bt, status,
                visual, ratio, a+1 if a is not None else None, b+1 if b is not None else None, ar, br))
        return CompareResult(len(doc_a), len(doc_b), diffs)


def compare_work(doc, report, cancelled, *, path_a, path_b, options):
    return compare(path_a, path_b, progress=report, cancelled=cancelled, **options)


def render_page_png(
    path: str | Path,
    page: int,
    *,
    max_dimension: int = 1200,
    changes: tuple = (),
) -> bytes:
    """Render a 1-based page as a PNG for a side-by-side preview."""
    doc = _open_pdf(path)
    try:
        if not 1 <= page <= doc.page_count:
            raise IndexError(f"Page {page} is outside this document.")
        p = doc[page - 1]
        for rect in changes:
            p.add_highlight_annot(fitz.Rect(rect))
        return _preview_pixmap(p, max_dimension).tobytes("png")
    finally:
        doc.close()


def diff_html(result: CompareResult, name_a: str, name_b: str) -> str:
    """Render the comparison as a self-contained HTML change report."""
    parts = [
        "<html><body style='font-family:sans-serif;'>",
        f"<h3>{html.escape(name_a)} &nbsp;&harr;&nbsp; {html.escape(name_b)}</h3>",
        f"<p>{result.pages_a} vs {result.pages_b} pages &middot; "
        f"<b>{result.changed_count}</b> page(s) differ.</p>",
    ]
    differ = difflib.HtmlDiff(wrapcolumn=70)
    for diff in result.diffs:
        if diff.same:
            parts.append(
                f"<p style='color:#5b9d5b;'>&#9679; {diff.label}: identical</p>")
            continue

        badge = {
            "changed": "#c98a00",
            "added": "#2d7dd2",
            "removed": "#c0392b",
        }.get(diff.status, "#c98a00")
        detail: list[str] = []
        if diff.text_changed:
            detail.append("text")
        if diff.visual_changed:
            detail.append("visual")
        suffix = f" ({' + '.join(detail)} difference)" if detail else ""
        parts.append(
            f"<p style='color:{badge};font-weight:bold;'>"
            f"&#9679; {diff.label}: {diff.status}{suffix}</p>")

        if diff.text_changed:
            table = differ.make_table(
                diff.a_text.splitlines(),
                diff.b_text.splitlines(),
                fromdesc=html.escape(name_a),
                todesc=html.escape(name_b),
                context=True,
                numlines=2,
            )
            parts.append(table)
        elif diff.visual_changed:
            percent = diff.visual_difference_ratio * 100
            parts.append(
                "<p style='margin-left:1em;'>Visual appearance differs while "
                f"the extracted text is unchanged ({percent:.2f}% sampled pixels).</p>")
    parts.append("</body></html>")
    return "\n".join(parts)


def report_csv(result: CompareResult) -> str:
    """Return a compact, spreadsheet-friendly page change report."""
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        ["Original page", "Revised page", "Status", "Text changed", "Visual changed", "Visual difference %"])
    for diff in result.diffs:
        writer.writerow([
            diff.a_page or "",
            diff.b_page or "",
            diff.status,
            "Yes" if diff.text_changed else "No",
            "Yes" if diff.visual_changed else "No",
            f"{diff.visual_difference_ratio * 100:.2f}",
        ])
    return output.getvalue()


def export_report(
    result: CompareResult,
    path: str | Path,
    name_a: str,
    name_b: str,
) -> Path:
    """Export a comparison report as HTML, CSV, or a concise PDF summary."""
    target = Path(path)
    suffix = target.suffix.lower()
    if suffix == ".csv":
        target.write_text(report_csv(result), encoding="utf-8", newline="")
    elif suffix == ".pdf":
        _write_pdf_report(result, target, name_a, name_b)
    else:
        target.write_text(diff_html(result, name_a, name_b), encoding="utf-8")
    return target


def _write_pdf_report(
    result: CompareResult,
    target: Path,
    name_a: str,
    name_b: str,
) -> None:
    """Write a readable local PDF summary without requiring another renderer."""
    doc = fitz.open()
    try:
        page = doc.new_page(width=612, height=792)
        y = 54.0

        def add_line(text: str, *, size: float = 10.0) -> None:
            nonlocal page, y
            if y > 742:
                page = doc.new_page(width=612, height=792)
                y = 54.0
            page.insert_text(
                (48, y),
                text.encode("ascii", "replace").decode("ascii"),
                fontsize=size,
                fontname="helv",
            )
            y += size + 8

        add_line("BMO PDF comparison report", size=16)
        add_line(f"Original: {name_a}")
        add_line(f"Revised: {name_b}")
        add_line(
            f"{result.pages_a} vs {result.pages_b} pages; "
            f"{result.changed_count} page(s) differ."
        )
        y += 8
        for diff in result.diffs:
            changes: list[str] = []
            if diff.text_changed:
                changes.append("text")
            if diff.visual_changed:
                changes.append("visual")
            detail = ", ".join(changes) if changes else "identical"
            add_line(f"{diff.label}: {diff.status} ({detail})")
        doc.set_metadata({"title": "BMO PDF comparison report"})
        doc.save(str(target))
    finally:
        doc.close()
