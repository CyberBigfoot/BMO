"""Table extraction — detect tables on pages and export them to CSV/XLSX.

Detection uses PyMuPDF's built-in :meth:`Page.find_tables` (ruled and
whitespace-separated tables). Export needs nothing beyond the stdlib for CSV;
Excel output uses ``openpyxl`` when it is installed (checked lazily, the
``pdf2docx`` pattern).
"""
from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from app.state.document_state import DocumentState


@dataclass
class TableInfo:
    page_index: int                 # 0-based
    bbox: tuple                     # (x0, y0, x1, y1) on the page
    row_count: int
    col_count: int
    rows: list                      # list[list[str]] — header row included


def xlsx_available() -> bool:
    try:
        import openpyxl  # noqa: F401
        return True
    except ImportError:
        return False


def detect_tables(
    state: DocumentState,
    indices: list[int] | None = None,
    progress: Callable[[int, int], bool] | None = None,
) -> list[TableInfo]:
    """Find tables on *indices* (default: every page).

    ``progress(done, total)`` may return ``True`` to request cancellation;
    the tables found so far are returned.
    """
    idxs = list(indices) if indices is not None else list(range(state.page_count))
    found: list[TableInfo] = []
    for n, i in enumerate(idxs):
        page = state.doc[i]
        try:
            finder = page.find_tables()
        except Exception:
            finder = None
        for t in (finder.tables if finder else []):
            rows = [[("" if c is None else str(c)) for c in row] for row in t.extract()]
            if t.header is not None and t.header.external:
                rows.insert(0, [("" if c is None else str(c)) for c in t.header.names])
            if not rows:
                continue
            found.append(TableInfo(
                page_index=i, bbox=tuple(t.bbox),
                row_count=len(rows), col_count=t.col_count, rows=rows))
        if progress is not None and progress(n + 1, len(idxs)):
            break
    return found


def export_csv(tables: list[TableInfo], out_dir: str | Path, base: str) -> list[Path]:
    """One CSV per table: ``{base}_p{page}_t{n}.csv`` (UTF-8 BOM so Excel
    opens them with the right encoding)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    counters: dict[int, int] = {}
    for t in tables:
        counters[t.page_index] = counters.get(t.page_index, 0) + 1
        target = out_dir / f"{base}_p{t.page_index + 1}_t{counters[t.page_index]}.csv"
        with open(target, "w", newline="", encoding="utf-8-sig") as fh:
            csv.writer(fh).writerows(t.rows)
        written.append(target)
    return written


def export_xlsx(tables: list[TableInfo], out_path: str | Path) -> Path:
    """One workbook, one sheet per table (``P{page}_T{n}``)."""
    from openpyxl import Workbook

    out_path = Path(out_path)
    wb = Workbook()
    wb.remove(wb.active)
    counters: dict[int, int] = {}
    for t in tables:
        counters[t.page_index] = counters.get(t.page_index, 0) + 1
        # Sheet names are capped at 31 chars and must be unique.
        ws = wb.create_sheet(f"P{t.page_index + 1}_T{counters[t.page_index]}"[:31])
        for row in t.rows:
            ws.append(row)
            for cell in ws[ws.max_row]:
                # PDF cell contents are data, never executable spreadsheet formulas.
                if isinstance(cell.value, str):
                    cell.data_type = "s"
    wb.save(str(out_path))
    return out_path


def detect_work(doc, report, cancelled, *, indices=None, ocr_scans=False):
    from types import SimpleNamespace
    import fitz
    working = None
    if ocr_scans:
        from app.tools.ocr import ocr_to_bytes
        data, _ = ocr_to_bytes(doc, progress=lambda d,t: report(d,t,"Reading scanned tables"))
        if data is None or cancelled():
            raise InterruptedError("Table detection cancelled")
        working = fitz.open(stream=data,filetype="pdf")
    try:
        source = working or doc
        state = SimpleNamespace(doc=source, page_count=len(source))
        result = detect_tables(state, indices, lambda d,t: report(d,t,"Finding table cells"))
        if ocr_scans:
            covered = {t.page_index for t in result}
            for index in (indices if indices is not None else range(len(source))):
                if cancelled():
                    raise InterruptedError("Table detection cancelled")
                if index in covered:
                    continue
                page = source[index]
                finder = page.find_tables(strategy="text", min_words_vertical=2, min_words_horizontal=1)
                for table in finder.tables:
                    rows = [[str(cell or "") for cell in row] for row in table.extract()]
                    if len(rows) >= 2 and table.col_count >= 2:
                        result.append(TableInfo(index,tuple(table.bbox),len(rows),table.col_count,rows))
        return result
    finally:
        if working:
            working.close()
