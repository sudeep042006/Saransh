from __future__ import annotations

import asyncio
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import httpx
import pymupdf
from PIL import Image, ImageDraw

from backend.services.ocr.client import OCRClient
from backend.services.processing.pipeline import (
    process_pdf,
    scale_ocr_bbox_to_pdf,
)


def _png_bytes(width: int = 800, height: int = 1000, text: str | None = None) -> bytes:
    img = Image.new("RGB", (width, height), "white")
    if text:
        draw = ImageDraw.Draw(img)
        draw.text((40, 60), text, fill="black")
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_native_pdf(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text(
        (72, 72),
        "This is a native PDF page with plenty of machine-readable text for triage.",
        fontsize=12,
    )
    doc.save(path)
    doc.close()


def _make_scanned_pdf(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=800)
    page.insert_image(page.rect, stream=_png_bytes(600, 800, "SCANNED CONTENT"))
    doc.save(path)
    doc.close()


def _make_hybrid_pdf(path: Path) -> None:
    doc = pymupdf.open()
    page = doc.new_page(width=600, height=800)
    page.insert_text(
        (50, 50),
        "Native Header Text Already Extracted By PyMuPDF",
        fontsize=14,
    )
    page.insert_image(
        pymupdf.Rect(50, 150, 550, 650),
        stream=_png_bytes(500, 500, "HYBRID STAMP"),
    )
    doc.save(path)
    doc.close()


def _make_blank_pdf(path: Path) -> None:
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    doc.save(path)
    doc.close()


def test_native_page_does_not_invoke_ocr(tmp_path: Path) -> None:
    pdf_path = tmp_path / "native.pdf"
    _make_native_pdf(pdf_path)

    ocr_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal ocr_calls
        ocr_calls += 1
        return httpx.Response(200, json={"status": "success", "text": ""})

    client = OCRClient(
        base_url="http://ocr-test",
        transport=httpx.MockTransport(handler),
    )
    blocks = asyncio.run(process_pdf(pdf_path, uuid4(), ocr_client=client))

    assert ocr_calls == 0
    assert len(blocks) >= 1
    assert all(b.extraction_method == "pymupdf" for b in blocks)
    assert all(b.page == 1 for b in blocks)


def test_blank_page_handled_safely(tmp_path: Path) -> None:
    pdf_path = tmp_path / "blank.pdf"
    _make_blank_pdf(pdf_path)

    ocr_calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal ocr_calls
        ocr_calls += 1
        return httpx.Response(200, json={"status": "success", "text": ""})

    client = OCRClient(
        base_url="http://ocr-test",
        transport=httpx.MockTransport(handler),
    )
    blocks = asyncio.run(process_pdf(pdf_path, uuid4(), ocr_client=client))

    assert ocr_calls == 0
    assert blocks == []


def test_ocr_timeout_does_not_crash_document_processing(tmp_path: Path) -> None:
    pdf_path = tmp_path / "mixed_timeout.pdf"
    doc = pymupdf.open()
    p1 = doc.new_page(width=600, height=800)
    p1.insert_text(
        (50, 50),
        "Native page one has enough text to avoid OCR completely.",
        fontsize=12,
    )
    p2 = doc.new_page(width=600, height=800)
    p2.insert_image(p2.rect, stream=_png_bytes(600, 800, "SCANNED PAGE TWO"))
    doc.save(pdf_path)
    doc.close()

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("OCR service timed out", request=request)

    client = OCRClient(
        base_url="http://ocr-test",
        transport=httpx.MockTransport(handler),
    )
    blocks = asyncio.run(process_pdf(pdf_path, uuid4(), ocr_client=client))

    page1_blocks = [b for b in blocks if b.page == 1]
    page2_blocks = [b for b in blocks if b.page == 2]

    assert len(page1_blocks) >= 1
    assert any("Native page one" in b.content for b in page1_blocks)
    assert len(page2_blocks) == 1
    assert page2_blocks[0].type == "failed"
    assert "timeout" in page2_blocks[0].content.lower()


def test_scale_ocr_bbox_to_pdf_coordinates() -> None:
    # 2000x1000 rendered image -> 500x250 PDF points (scale 0.25)
    scaled = scale_ocr_bbox_to_pdf(
        [400.0, 200.0, 1200.0, 600.0],
        render_width=2000,
        render_height=1000,
        page_width=500.0,
        page_height=250.0,
    )
    assert scaled == [100.0, 50.0, 300.0, 150.0]


def test_scanned_pdf_produces_ocr_blocks_with_scaled_bbox_and_unique_ids(
    tmp_path: Path,
) -> None:
    pdf_path = tmp_path / "scanned.pdf"
    _make_scanned_pdf(pdf_path)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "pointer_id": "p1",
                "text": "Line One\nLine Two",
                "confidence": 0.99,
                "bounding_boxes": [
                    [100.0, 200.0, 900.0, 300.0],
                    [100.0, 400.0, 900.0, 500.0],
                ],
                "lines": [
                    {
                        "text": "Line One",
                        "confidence": 0.995,
                        "bbox": [100.0, 200.0, 900.0, 300.0],
                        "polygon": [],
                    },
                    {
                        "text": "Line Two",
                        "confidence": 0.985,
                        "bbox": [100.0, 400.0, 900.0, 500.0],
                        "polygon": [],
                    },
                ],
                "image_width": 1200,
                "image_height": 1600,
                "status": "success",
                "error": None,
            },
        )

    client = OCRClient(
        base_url="http://ocr-test",
        transport=httpx.MockTransport(handler),
    )
    blocks = asyncio.run(process_pdf(pdf_path, uuid4(), ocr_client=client))

    assert len(blocks) == 2
    assert all(b.page == 1 for b in blocks)
    assert all(b.type == "ocr_text" for b in blocks)
    assert all(b.extraction_method == "rapidocr" for b in blocks)
    assert len({b.block_id for b in blocks}) == len(blocks)
    # 1200x1600 -> 600x800 PDF points (factor 0.5)
    assert blocks[0].bbox == [50.0, 100.0, 450.0, 150.0]
    assert blocks[1].bbox == [50.0, 200.0, 450.0, 250.0]
    assert blocks[0].confidence == 0.995


def test_hybrid_page_preserves_native_and_deduplicates_ocr(tmp_path: Path) -> None:
    pdf_path = tmp_path / "hybrid.pdf"
    _make_hybrid_pdf(pdf_path)

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "pointer_id": "p1",
                "text": "Native Header Text Already Extracted By PyMuPDF\nStamp Approved 2026",
                "confidence": 0.98,
                "bounding_boxes": [
                    [100.0, 100.0, 800.0, 160.0],
                    [200.0, 400.0, 700.0, 500.0],
                ],
                "lines": [
                    {
                        "text": "Native Header Text Already Extracted By PyMuPDF",
                        "confidence": 0.99,
                        "bbox": [100.0, 100.0, 800.0, 160.0],
                        "polygon": [],
                    },
                    {
                        "text": "Stamp Approved 2026",
                        "confidence": 0.97,
                        "bbox": [200.0, 400.0, 700.0, 500.0],
                        "polygon": [],
                    },
                ],
                "image_width": 1200,
                "image_height": 1600,
                "status": "success",
                "error": None,
            },
        )

    client = OCRClient(
        base_url="http://ocr-test",
        transport=httpx.MockTransport(handler),
    )
    blocks = asyncio.run(process_pdf(pdf_path, uuid4(), ocr_client=client))

    contents = [b.content for b in blocks]
    assert any("Native Header Text Already Extracted By PyMuPDF" in c for c in contents)
    # Duplicate OCR line must be skipped; new OCR stamp text must be preserved.
    ocr_blocks = [b for b in blocks if b.type == "ocr_text"]
    assert len(ocr_blocks) == 1
    assert ocr_blocks[0].content == "Stamp Approved 2026"
    assert len({b.block_id for b in blocks}) == len(blocks)
