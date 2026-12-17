from __future__ import annotations

import datetime as dt
from pathlib import Path
from uuid import uuid4

import openpyxl
import pytest

from backend.schemas.document import StructuredBlock, validate_unique_block_ids
from backend.services.ingestion.spreadsheet_parser import (
    SpreadsheetParseError,
    extract_csv_blocks,
    extract_xlsx_blocks,
)


def test_xlsx_multiple_worksheets_and_empty_sheet(tmp_path: Path) -> None:
    xlsx_path = tmp_path / "multi_sheet.xlsx"
    wb = openpyxl.Workbook()

    ws1 = wb.active
    ws1.title = "Revenue"
    ws1.append(["Quarter", "Amount"])
    ws1.append(["Q1", 1250])
    ws1.append(["Q2", 1380])

    ws_empty = wb.create_sheet(title="BlankNotes")
    # Intentionally left empty.

    ws3 = wb.create_sheet(title="Expenses")
    ws3.append(["Category", "Cost"])
    ws3.append(["Cloud", 420.5])

    wb.save(xlsx_path)

    doc_id = uuid4()
    blocks = extract_xlsx_blocks(xlsx_path, doc_id)

    assert len(blocks) == 2
    assert all(isinstance(b, StructuredBlock) for b in blocks)
    assert all(b.page is None for b in blocks)
    assert all(b.bbox is None for b in blocks)
    assert all(b.confidence is None for b in blocks)
    assert all(b.extraction_method == "openpyxl" for b in blocks)
    assert [b.sheet_name for b in blocks] == ["Revenue", "Expenses"]
    assert blocks[0].row_range == [1, 3]
    assert blocks[1].row_range == [1, 2]
    assert "1250" in blocks[0].content
    assert "420.5" in blocks[1].content
    validate_unique_block_ids(blocks)


def test_xlsx_numbers_percentages_dates_formulas_merged_and_missing(
    tmp_path: Path,
) -> None:
    xlsx_path = tmp_path / "rich_cells.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Financials"

    ws.append(["Metric", "Value", "Growth", "AsOf", "Formula", "Notes"])
    ws.append(["Revenue", 1000, 0.125, dt.date(2026, 3, 31), "=B2*1.1", None])
    ws["C2"].number_format = "0.0%"

    # Merged cells across A3:B3 — only A3 has a value; B3 must stay empty.
    ws["A3"] = "Total Summary"
    ws.merge_cells("A3:B3")
    ws["C3"] = 0.25
    ws["C3"].number_format = "0%"

    wb.save(xlsx_path)

    doc_id = uuid4()
    blocks = extract_xlsx_blocks(xlsx_path, doc_id)

    assert len(blocks) == 1
    block = blocks[0]
    assert block.sheet_name == "Financials"
    assert block.row_range == [1, 3]
    assert "1000" in block.content
    assert "12.5%" in block.content
    assert "25%" in block.content
    assert "2026-03-31" in block.content
    assert "=B2*1.1" in block.content
    # Merged non-origin cell B3 must not duplicate "Total Summary".
    assert block.content.count("Total Summary") == 1


def test_xlsx_chunking_preserves_exact_row_ranges_and_unique_ids(
    tmp_path: Path,
) -> None:
    xlsx_path = tmp_path / "chunked.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Ledger"
    ws.append(["RowID", "Amount"])
    for idx in range(1, 6):
        ws.append([f"R{idx}", idx * 10])
    wb.save(xlsx_path)

    doc_id = uuid4()
    blocks = extract_xlsx_blocks(xlsx_path, doc_id, max_rows_per_block=2)

    assert len(blocks) == 3
    assert [b.reading_order for b in blocks] == [0, 1, 2]
    assert [b.row_range for b in blocks] == [[1, 3], [4, 5], [6, 6]]
    assert all("RowID" in b.content for b in blocks)
    assert len({b.block_id for b in blocks}) == 3

    # Deterministic across repeated runs.
    blocks_again = extract_xlsx_blocks(xlsx_path, doc_id, max_rows_per_block=2)
    assert [b.block_id for b in blocks] == [b.block_id for b in blocks_again]


def test_csv_headers_quotes_newlines_and_utf8_bom(tmp_path: Path) -> None:
    csv_path = tmp_path / "bom_quotes.csv"
    csv_text = (
        'Entity,Amount,Notes\n'
        '"Acme, Corp.",00123.45,"Line one\nLine two"\n'
        'Beta Inc.,99.50,"Simple note"\n'
    )
    csv_path.write_bytes(b"\xef\xbb\xbf" + csv_text.encode("utf-8"))

    doc_id = uuid4()
    blocks = extract_csv_blocks(csv_path, doc_id)

    assert len(blocks) == 1
    block = blocks[0]
    assert block.extraction_method == "csv"
    assert block.page is None
    assert block.bbox is None
    assert block.confidence is None
    assert block.sheet_name == "Sheet1"
    # Header is line 1; second logical record spans lines 2-3; third is line 4.
    assert block.row_range == [1, 4]
    assert "\ufeff" not in block.content
    assert "Acme, Corp." in block.content
    assert "00123.45" in block.content
    assert "Line one Line two" in block.content
    validate_unique_block_ids(blocks)


def test_csv_empty_file_returns_empty_list(tmp_path: Path) -> None:
    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_bytes(b"")

    assert extract_csv_blocks(empty_csv, uuid4()) == []


def test_malformed_xlsx_and_csv_raise_spreadsheet_parse_error(tmp_path: Path) -> None:
    bad_xlsx = tmp_path / "corrupt.xlsx"
    bad_xlsx.write_bytes(b"not-a-valid-zip-or-xlsx")

    with pytest.raises(SpreadsheetParseError):
        extract_xlsx_blocks(bad_xlsx, uuid4())

    bad_csv = tmp_path / "bad_bytes.csv"
    bad_csv.write_bytes(b"\xff\xfe\x00\x00invalid-utf8")

    with pytest.raises(SpreadsheetParseError):
        extract_csv_blocks(bad_csv, uuid4())


def test_markdown_escaping_backslashes_pipes_and_newlines(tmp_path: Path) -> None:
    xlsx_path = tmp_path / "escaping.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Escaping"
    ws.append(["Path", "LiteralPipe", "PreEscapedPipe", "MultiLine"])
    ws.append([r"C:\dir\sub\\", "a|b", r"x\|y", "first\nsecond"])
    wb.save(xlsx_path)

    blocks = extract_xlsx_blocks(xlsx_path, uuid4())
    assert len(blocks) == 1
    data_line = blocks[0].content.splitlines()[2]
    assert r"C:\\dir\\sub\\\\" in data_line
    assert r"a\|b" in data_line
    assert r"x\\\|y" in data_line
    assert "first second" in data_line


def test_xlsx_ordinary_and_very_small_percentages(tmp_path: Path) -> None:
    xlsx_path = tmp_path / "percentages.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Rates"
    ws.append(["Label", "Rate"])
    ws.append(["Ordinary", 0.14])
    ws["B2"].number_format = "0.0%"
    ws.append(["TenPct", 0.10])
    ws["B3"].number_format = "0%"
    ws.append(["OneHundredPct", 1.0])
    ws["B4"].number_format = "0%"
    ws.append(["TwelveHundredPct", 12.0])
    ws["B5"].number_format = "0%"
    ws.append(["Tiny", 0.0000001])
    ws["B6"].number_format = "0.00000%"
    ws.append(["VeryTiny", 1e-9])
    ws["B7"].number_format = "0.0000000%"
    wb.save(xlsx_path)

    blocks = extract_xlsx_blocks(xlsx_path, uuid4())
    assert len(blocks) == 1
    content = blocks[0].content
    assert "| Ordinary | 14% |" in content
    assert "| TenPct | 10% |" in content
    assert "| OneHundredPct | 100% |" in content
    assert "| TwelveHundredPct | 1200% |" in content
    assert "| Tiny | 0.00001% |" in content
    assert "| VeryTiny | 0.0000001% |" in content


def test_csv_unclosed_quote_at_eof_raises_spreadsheet_parse_error(
    tmp_path: Path,
) -> None:
    unclosed_csv = tmp_path / "unclosed_quote.csv"
    unclosed_csv.write_text('Name,Notes\n"Alice","unclosed field\n', encoding="utf-8")

    with pytest.raises(SpreadsheetParseError):
        extract_csv_blocks(unclosed_csv, uuid4())
