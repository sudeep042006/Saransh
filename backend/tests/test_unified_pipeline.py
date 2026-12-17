"""Regression & unit tests for Task 15 (unified pipeline, aggregator, spreadsheets)."""

from __future__ import annotations

import asyncio
import datetime as dt
import tempfile
from pathlib import Path
from uuid import uuid4

import openpyxl
import pymupdf

from backend.schemas.document import StructuredBlock
from backend.services.ingestion.spreadsheet_parser import SpreadsheetParseError
from backend.services.ocr.client import OCRClientResponse, OCRLine
from backend.services.processing.aggregator import aggregate_blocks
from backend.services.processing.pipeline import (
    UnsupportedDocumentFormatError,
    process_document,
)
from backend.services.retrieval.chunking import chunk_blocks


class _MockOCRClient:
    async def recognize_image(self, image_bytes: bytes, *, filename: str, pointer_id: str) -> OCRClientResponse:
        return OCRClientResponse(
            pointer_id=pointer_id,
            text="Scanned clause: notice within 15 business days.",
            confidence=0.92,
            lines=[
                OCRLine(
                    text="Scanned clause: notice within 15 business days.",
                    confidence=0.92,
                    bbox=[40.0, 60.0, 500.0, 95.0],
                )
            ],
            image_width=800,
            image_height=1000,
            status="success",
        )


def test_unified_pdf_native_scanned_and_hybrid():
    with tempfile.TemporaryDirectory() as tmp:
        pdf_path = Path(tmp) / "hybrid.pdf"
        doc = pymupdf.open()
        p1 = doc.new_page()
        p1.insert_text((50, 72), "Native page 1 revenue INR 1,250 crore.", fontsize=12)
        p2 = doc.new_page()
        # Blank/image-only page with an embedded 200x200 image triggers OCR
        from io import BytesIO
        from PIL import Image
        buf = BytesIO()
        Image.new("RGB", (200, 200), "white").save(buf, format="PNG")
        p2.insert_image(pymupdf.Rect(40, 40, 550, 750), stream=buf.getvalue())
        doc.save(str(pdf_path))
        doc.close()

        doc_id = uuid4()
        agg = asyncio.run(
            process_document(pdf_path, doc_id, ocr_client=_MockOCRClient())
        )
        assert not agg.is_empty
        assert agg.processed_pages == 2
        assert agg.page_count == 2
        methods = {b.extraction_method for b in agg.blocks}
        assert "pymupdf" in methods and "rapidocr" in methods


def test_multisheet_xlsx_formulas_dates_percentages_and_large_table():
    with tempfile.TemporaryDirectory() as tmp:
        xlsx_path = Path(tmp) / "multi.xlsx"
        wb = openpyxl.Workbook()
        ws1 = wb.active
        ws1.title = "Summary"
        ws1.append(["Code", "Date", "Growth", "Formula"])
        ws1.append(["00421", dt.date(2025, 3, 31), 0.145, "=SUM(10,20)"])
        ws1["C2"].number_format = "0.0%"

        ws2 = wb.create_sheet("LargeSheet")
        ws2.append(["ID", "Metric", "Value"])
        for i in range(1, 251):
            ws2.append([f"ID_{i:03d}", "Revenue", 1000 + i])
        wb.save(str(xlsx_path))
        wb.close()

        doc_id = uuid4()
        agg = asyncio.run(
            process_document(xlsx_path, doc_id, max_rows_per_block=100)
        )
        assert agg.page_count is None and agg.processed_pages is None
        assert agg.sheet_names == ["Summary", "LargeSheet"]

        summary_block = agg.blocks[0]
        assert summary_block.sheet_name == "Summary"
        assert summary_block.row_range == [1, 2]
        assert "00421" in summary_block.content
        assert "2025-03-31" in summary_block.content
        assert "14.5%" in summary_block.content
        assert "=SUM(10,20)" in summary_block.content  # Formula preserved, not invented

        large_blocks = [b for b in agg.blocks if b.sheet_name == "LargeSheet"]
        assert len(large_blocks) == 3  # 250 rows -> 100 + 100 + 50
        for lb in large_blocks:
            assert lb.content.startswith("| ID | Metric | Value |")
        chunks = chunk_blocks(agg.blocks)
        assert len(chunks) >= 4


def test_csv_multiline_leading_zeros_empty_malformed_and_unsupported():
    with tempfile.TemporaryDirectory() as tmp:
        # 1. CSV with quoted multiline record & leading zero
        csv_path = Path(tmp) / "notes.csv"
        csv_path.write_text(
            'Code,Entity,Note\n00789,Acme,"Line one\nLine two"\n00999,Beta,Single line\n',
            encoding="utf-8",
        )
        agg = asyncio.run(process_document(csv_path, uuid4()))
        assert agg.total_blocks == 1
        b = agg.blocks[0]
        assert b.extraction_method == "csv"
        assert b.row_range == [1, 4]  # Physical CSV lines 1..4
        assert "00789" in b.content and "Line one Line two" in b.content

        # 2. Empty CSV
        empty_csv = Path(tmp) / "empty.csv"
        empty_csv.write_text("", encoding="utf-8")
        agg_empty = asyncio.run(process_document(empty_csv, uuid4()))
        assert agg_empty.is_empty is True and agg_empty.blocks == []

        # 3. Malformed CSV (NUL byte)
        bad_csv = Path(tmp) / "bad.csv"
        bad_csv.write_bytes(b"a,b\n1,\x002\n")
        try:
            asyncio.run(process_document(bad_csv, uuid4()))
            raise AssertionError("Expected SpreadsheetParseError")
        except SpreadsheetParseError:
            pass

        # 4. Windows-1252 (cp1252) CSV with 0x96 en-dash, semicolon delimiter, and inconsistent row lengths
        cp1252_csv = Path(tmp) / "survey_cp1252.csv"
        cp1252_bytes = (
            "Period;Category;Amount;Note\r\n"
            "2023\u20132024;Operations;1250.50\r\n"
            "2024\u20132025;Logistics;840.25;\"Quoted; semi\"\r\n"
        ).encode("cp1252")
        cp1252_csv.write_bytes(cp1252_bytes)
        agg_cp = asyncio.run(process_document(cp1252_csv, uuid4()))
        assert agg_cp.total_blocks == 1
        assert agg_cp.blocks[0].extraction_method == "csv"
        assert agg_cp.blocks[0].row_range == [1, 3]
        assert "2023\u20132024" in agg_cp.blocks[0].content
        assert "1250.50" in agg_cp.blocks[0].content
        assert "Quoted; semi" in agg_cp.blocks[0].content

        # 5. Unsupported extension
        txt_path = Path(tmp) / "notes.txt"
        txt_path.write_text("hello", encoding="utf-8")
        try:
            asyncio.run(process_document(txt_path, uuid4()))
            raise AssertionError("Expected UnsupportedDocumentFormatError")
        except UnsupportedDocumentFormatError:
            pass


def test_aggregator_partial_failures_and_metadata_isolation():
    doc_id = uuid4()
    blocks = [
        StructuredBlock(
            document_id=doc_id, filename="scan.pdf", page=2, block_id="b2",
            type="failed", content="OCR failed (timeout)", bbox=None,
            reading_order=0, extraction_method="pymupdf",
        ),
        StructuredBlock(
            document_id=doc_id, filename="scan.pdf", page=1, block_id="b1",
            type="text", content="Page 1 native text.", bbox=[10.0, 10.0, 200.0, 40.0],
            reading_order=0, extraction_method="pymupdf",
        ),
    ]
    agg = aggregate_blocks(blocks, document_id=doc_id)
    assert [b.page for b in agg.blocks] == [1, 2]
    assert agg.failed_blocks == 1
    assert agg.failed_details[0].block_id == "b2"

    # Reject mixed PDF + spreadsheet in same document
    mixed = [
        blocks[1],
        StructuredBlock(
            document_id=doc_id, filename="s.csv", page=None, block_id="b3",
            type="table", content="| A |\n| --- |\n| 1 |", bbox=None,
            reading_order=0, extraction_method="csv", sheet_name="Sheet1", row_range=[1, 2],
        ),
    ]
    try:
        aggregate_blocks(mixed, document_id=doc_id)
        raise AssertionError("Expected ValueError for mixing PDF and spreadsheet blocks")
    except ValueError:
        pass


if __name__ == "__main__":
    test_unified_pdf_native_scanned_and_hybrid()
    test_multisheet_xlsx_formulas_dates_percentages_and_large_table()
    test_csv_multiline_leading_zeros_empty_malformed_and_unsupported()
    test_aggregator_partial_failures_and_metadata_isolation()
    print("ALL TASK 15 UNIFIED PIPELINE UNIT & REGRESSION TESTS PASSED")
