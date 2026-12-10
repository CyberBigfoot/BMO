"""Table detection + CSV/XLSX export (app.tools.tables)."""
from __future__ import annotations

import csv

import fitz
import pytest

from app.state.document_state import DocumentState
from app.tools import tables as tables_tool

CELLS = [["Name", "Qty", "Price"],
         ["Apple", "3", "1.20"],
         ["Banana", "5", "0.80"]]


def build_table_pdf(tmp_path, cells=CELLS, name="table.pdf"):
    """A page with a drawn grid + cell text, which find_tables detects."""
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    x0, y0, col_w, row_h = 72, 72, 120, 24
    rows, cols = len(cells), len(cells[0])
    for r in range(rows + 1):
        y = y0 + r * row_h
        page.draw_line((x0, y), (x0 + cols * col_w, y))
    for c in range(cols + 1):
        x = x0 + c * col_w
        page.draw_line((x, y0), (x, y0 + rows * row_h))
    for r, row in enumerate(cells):
        for c, text in enumerate(row):
            page.insert_text((x0 + c * col_w + 4, y0 + r * row_h + 16),
                             text, fontsize=10)
    target = tmp_path / name
    doc.save(str(target))
    doc.close()
    return target


@pytest.fixture
def table_state(tmp_path):
    state = DocumentState()
    state.open_path(build_table_pdf(tmp_path))
    yield state
    state.close()


def test_detect_tables(table_state):
    found = tables_tool.detect_tables(table_state)
    assert len(found) == 1
    t = found[0]
    assert t.page_index == 0
    assert t.col_count == 3
    assert t.row_count == 3
    flat = [cell for row in t.rows for cell in row]
    assert "Apple" in flat and "Banana" in flat


def test_detect_progress_cancel(table_state):
    found = tables_tool.detect_tables(table_state, progress=lambda d, t: True)
    # Cancellation after the first page still returns that page's tables.
    assert len(found) == 1


def test_export_csv_roundtrip(table_state, tmp_path):
    found = tables_tool.detect_tables(table_state)
    written = tables_tool.export_csv(found, tmp_path / "out", "doc")
    assert len(written) == 1
    assert written[0].name == "doc_p1_t1.csv"
    with open(written[0], encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.reader(fh))
    assert rows[0] == ["Name", "Qty", "Price"]
    assert rows[1][0] == "Apple"


@pytest.mark.skipif(not tables_tool.xlsx_available(), reason="openpyxl not installed")
def test_export_xlsx(table_state, tmp_path):
    from openpyxl import load_workbook

    found = tables_tool.detect_tables(table_state)
    target = tables_tool.export_xlsx(found, tmp_path / "tables.xlsx")
    wb = load_workbook(str(target))
    assert wb.sheetnames == ["P1_T1"]
    ws = wb["P1_T1"]
    assert ws.cell(row=1, column=1).value == "Name"
    assert ws.cell(row=2, column=1).value == "Apple"


def test_no_tables_found(make_state):
    state = make_state()
    assert tables_tool.detect_tables(state) == []
