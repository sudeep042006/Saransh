from __future__ import annotations

import csv
import datetime as dt
import io
import math
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID
from zipfile import BadZipFile

import openpyxl
from openpyxl.cell.cell import Cell
from openpyxl.utils.exceptions import InvalidFileException

from backend.schemas.document import (
    StructuredBlock,
    validate_unique_block_ids,
)

DEFAULT_MAX_ROWS_PER_BLOCK = 200
CSV_DEFAULT_SHEET_NAME = "Sheet1"
_OLE2_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


class SpreadsheetParseError(Exception):
    """Raised when an XLSX or CSV file cannot be opened or parsed."""


def _escape_markdown_cell(value: str) -> str:
    """Escape backslashes and pipes and collapse newlines for Markdown cells."""
    cleaned = value.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return cleaned.replace("\\", "\\\\").replace("|", r"\|").strip()


def _format_percentage(value: float) -> str:
    """Format an Excel fractional percentage without binary float noise."""
    if not math.isfinite(value):
        return str(value)
    pct = Decimal(str(value)) * Decimal("100")
    formatted = format(pct, "f")
    if "." in formatted:
        formatted = formatted.rstrip("0").rstrip(".")
    if formatted == "-0":
        formatted = "0"
    return f"{formatted}%"


def _format_xlsx_cell(cell: Cell) -> str:
    """Convert an OpenPyXL cell into a source-faithful string."""
    value = cell.value
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    if isinstance(value, (int, float)):
        number_format = cell.number_format or ""
        if "%" in number_format:
            return _format_percentage(float(value))
        return str(value)
    return str(value)


def _rows_to_markdown(header: list[str], body: list[list[str]]) -> str:
    """Build a contract-compliant Markdown table from header and body rows."""
    width = max([len(header), *(len(r) for r in body)], default=0)
    if width == 0:
        raise ValueError("Cannot build a Markdown table with zero columns.")

    padded_header = [_escape_markdown_cell(c) for c in header] + [""] * (width - len(header))
    lines = [
        "| " + " | ".join(padded_header) + " |",
        "| " + " | ".join(["---"] * width) + " |",
    ]
    for row in body:
        padded_row = [_escape_markdown_cell(c) for c in row] + [""] * (width - len(row))
        lines.append("| " + " | ".join(padded_row) + " |")
    return "\n".join(lines)


def _chunk_table_rows(
    numbered_rows: list[tuple[int, int, list[str]]],
    max_rows_per_block: int,
) -> list[tuple[str, int, int]]:
    """Convert (start_row, end_row, cells) tuples into (markdown, start, end) chunks."""
    if not numbered_rows:
        return []

    header_start, header_end, header_cells = numbered_rows[0]
    data_rows = numbered_rows[1:]

    if not data_rows:
        markdown = _rows_to_markdown(header_cells, [])
        return [(markdown, header_start, header_end)]

    chunks: list[tuple[str, int, int]] = []
    for chunk_idx in range(0, len(data_rows), max_rows_per_block):
        slice_rows = data_rows[chunk_idx : chunk_idx + max_rows_per_block]
        body_cells = [row[2] for row in slice_rows]
        markdown = _rows_to_markdown(header_cells, body_cells)

        start_row = header_start if chunk_idx == 0 else slice_rows[0][0]
        end_row = slice_rows[-1][1]
        chunks.append((markdown, start_row, end_row))

    return chunks


def extract_xlsx_blocks(
    xlsx_path: str | Path,
    document_id: UUID,
    filename: str | None = None,
    max_rows_per_block: int = DEFAULT_MAX_ROWS_PER_BLOCK,
) -> list[StructuredBlock]:
    """Extract structured table blocks from every worksheet of an XLSX workbook."""
    if max_rows_per_block < 1:
        raise ValueError("max_rows_per_block must be >= 1.")

    path = Path(xlsx_path)
    source_filename = filename or path.name

    if not path.is_file():
        raise SpreadsheetParseError(f"XLSX file not found: '{path}'")

    try:
        with path.open("rb") as fh:
            magic = fh.read(8)
        if magic == _OLE2_MAGIC:
            raise SpreadsheetParseError(
                f"XLSX workbook '{path}' is encrypted/password-protected or legacy OLE2 format."
            )
    except OSError as exc:
        raise SpreadsheetParseError(f"Could not read XLSX file '{path}': {exc}") from exc

    try:
        workbook = openpyxl.load_workbook(
            filename=str(path),
            data_only=False,
            read_only=False,
        )
    except (InvalidFileException, BadZipFile, OSError, KeyError, ValueError, EOFError) as exc:
        raise SpreadsheetParseError(
            f"Could not open XLSX workbook '{path}': {exc}"
        ) from exc

    blocks: list[StructuredBlock] = []

    try:
        for sheet_idx, sheet in enumerate(workbook.worksheets):
            sheet_name = sheet.title
            numbered_rows: list[tuple[int, int, list[str]]] = []

            for row_idx, row in enumerate(sheet.iter_rows(values_only=False), start=1):
                formatted_cells = [_format_xlsx_cell(cell) for cell in row]
                # Trim trailing empty cells per row while preserving interior missing cells.
                while formatted_cells and formatted_cells[-1] == "":
                    formatted_cells.pop()
                if not any(cell.strip() for cell in formatted_cells):
                    continue
                numbered_rows.append((row_idx, row_idx, formatted_cells))

            if not numbered_rows:
                continue

            chunks = _chunk_table_rows(numbered_rows, max_rows_per_block)
            for chunk_idx, (markdown, start_row, end_row) in enumerate(chunks):
                blocks.append(
                    StructuredBlock(
                        document_id=document_id,
                        filename=source_filename,
                        page=None,
                        block_id=f"{document_id}_s{sheet_idx:03d}_b{chunk_idx:03d}",
                        type="table",
                        content=markdown,
                        bbox=None,
                        reading_order=chunk_idx,
                        extraction_method="openpyxl",
                        confidence=None,
                        sheet_name=sheet_name,
                        row_range=[start_row, end_row],
                    )
                )
    finally:
        workbook.close()

    return validate_unique_block_ids(blocks)


def _decode_csv_bytes(raw_bytes: bytes, path: Path) -> str:
    """Decode CSV bytes supporting UTF-8 (with/without BOM), UTF-16, Windows-1252, and Latin-1."""
    if raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw_bytes.decode("utf-16")
        except UnicodeDecodeError as exc:
            raise SpreadsheetParseError(
                f"Could not decode UTF-16 CSV file '{path}': {exc}"
            ) from exc

    for encoding in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw_bytes.decode(encoding)
        except UnicodeDecodeError:
            continue

    raise SpreadsheetParseError(f"Could not decode CSV file '{path}' with supported encodings.")


def _detect_csv_delimiter(text: str) -> str:
    """Detect common CSV delimiters (comma, semicolon, tab, pipe), defaulting to comma."""
    sample_lines = [line for line in text[:8192].splitlines() if line.strip()][:20]
    sample = "\n".join(sample_lines)
    if not sample:
        return ","
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        return dialect.delimiter or ","
    except csv.Error:
        return ","


def extract_csv_blocks(
    csv_path: str | Path,
    document_id: UUID,
    filename: str | None = None,
    max_rows_per_block: int = DEFAULT_MAX_ROWS_PER_BLOCK,
) -> list[StructuredBlock]:
    """Extract structured table blocks from a CSV file using Python's csv module."""
    if max_rows_per_block < 1:
        raise ValueError("max_rows_per_block must be >= 1.")

    path = Path(csv_path)
    source_filename = filename or path.name

    if not path.is_file():
        raise SpreadsheetParseError(f"CSV file not found: '{path}'")

    try:
        raw_bytes = path.read_bytes()
    except OSError as exc:
        raise SpreadsheetParseError(f"Could not read CSV file '{path}': {exc}") from exc

    if not raw_bytes:
        return []

    has_utf16_bom = raw_bytes.startswith((b"\xff\xfe", b"\xfe\xff"))
    if not has_utf16_bom and b"\x00" in raw_bytes:
        raise SpreadsheetParseError(f"Malformed CSV file '{path}': contains NUL bytes.")

    text = _decode_csv_bytes(raw_bytes, path)
    if has_utf16_bom and "\x00" in text:
        raise SpreadsheetParseError(f"Malformed CSV file '{path}': contains NUL characters.")

    if csv.field_size_limit() < 10 * 1024 * 1024:
        csv.field_size_limit(10 * 1024 * 1024)

    delimiter = _detect_csv_delimiter(text)
    numbered_rows: list[tuple[int, int, list[str]]] = []
    stream = io.StringIO(text, newline="")
    reader = csv.reader(stream, delimiter=delimiter, strict=True)
    prev_line_num = 0

    try:
        for row in reader:
            start_line = prev_line_num + 1
            end_line = max(start_line, reader.line_num)
            prev_line_num = reader.line_num

            if not row or not any(cell.strip() for cell in row):
                continue

            numbered_rows.append((start_line, end_line, list(row)))
    except csv.Error as exc:
        raise SpreadsheetParseError(f"Malformed CSV file '{path}': {exc}") from exc

    if not numbered_rows:
        return []

    chunks = _chunk_table_rows(numbered_rows, max_rows_per_block)
    blocks: list[StructuredBlock] = []

    for chunk_idx, (markdown, start_row, end_row) in enumerate(chunks):
        blocks.append(
            StructuredBlock(
                document_id=document_id,
                filename=source_filename,
                page=None,
                block_id=f"{document_id}_csv_b{chunk_idx:03d}",
                type="table",
                content=markdown,
                bbox=None,
                reading_order=chunk_idx,
                extraction_method="csv",
                confidence=None,
                sheet_name=CSV_DEFAULT_SHEET_NAME,
                row_range=[start_row, end_row],
            )
        )

    return validate_unique_block_ids(blocks)
