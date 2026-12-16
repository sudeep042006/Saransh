from __future__ import annotations

import asyncio
from io import BytesIO

import numpy as np
from fastapi import HTTPException, UploadFile
from PIL import Image, ImageDraw, ImageFont

from ocr_service.app import health, ocr_endpoint
from ocr_service.engine import RapidOCREngine, get_ocr_engine


def _make_sample_png_bytes() -> bytes:
    image = Image.new("RGB", (1200, 300), "white")
    draw = ImageDraw.Draw(image)
    try:
        font = ImageFont.truetype("arial.ttf", 48)
    except OSError:
        font = ImageFont.load_default()

    draw.text((30, 50), "SARANSH DOCUMENT INTELLIGENCE", fill="black", font=font)
    draw.text((30, 150), "Invoice Number: INV-2026-001", fill="black", font=font)

    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_rapidocr_engine_singleton_and_recognition() -> None:
    engine_a = get_ocr_engine()
    engine_b = get_ocr_engine()
    assert engine_a is engine_b
    assert isinstance(engine_a, RapidOCREngine)

    image = Image.open(BytesIO(_make_sample_png_bytes()))
    result = engine_a.recognize(image)

    assert result.status == "success"
    assert result.error is None
    assert "SARANSH" in result.text.upper()
    assert "INV-2026-001" in result.text.upper()
    assert result.confidence is not None and 0.0 <= result.confidence <= 1.0
    assert len(result.bounding_boxes) >= 2
    assert len(result.lines) == len(result.bounding_boxes)


def test_rapidocr_engine_handles_empty_image() -> None:
    engine = get_ocr_engine()
    empty_array = np.zeros((0, 0, 3), dtype=np.uint8)
    result = engine.recognize(empty_array)

    assert result.status == "error"
    assert result.text == ""
    assert result.confidence is None
    assert result.error is not None


def test_rapidocr_engine_handles_blank_image() -> None:
    engine = get_ocr_engine()
    blank = Image.new("RGB", (200, 100), "white")
    result = engine.recognize(blank)

    assert result.status == "success"
    assert result.text == ""
    assert result.confidence is None
    assert result.bounding_boxes == []
    assert result.lines == []


def test_ocr_service_health_and_endpoint() -> None:
    health_payload = health()
    assert health_payload["status"] == "healthy"
    assert health_payload["engine"] == "rapidocr"

    png_bytes = _make_sample_png_bytes()
    upload = UploadFile(filename="sample.png", file=BytesIO(png_bytes))
    response = asyncio.run(ocr_endpoint(file=upload, pointer_id="ptr_001"))

    assert response.status == "success"
    assert response.pointer_id == "ptr_001"
    assert "SARANSH" in response.text.upper()
    assert response.confidence is not None
    assert response.image_width == 1200
    assert response.image_height == 300
    assert len(response.bounding_boxes) >= 2


def test_ocr_service_rejects_empty_and_invalid_files() -> None:
    empty_upload = UploadFile(filename="empty.png", file=BytesIO(b""))
    try:
        asyncio.run(ocr_endpoint(file=empty_upload))
        raise AssertionError("Expected HTTPException for empty upload")
    except HTTPException as exc:
        assert exc.status_code == 400

    invalid_upload = UploadFile(filename="bad.png", file=BytesIO(b"not-an-image"))
    try:
        asyncio.run(ocr_endpoint(file=invalid_upload))
        raise AssertionError("Expected HTTPException for invalid image")
    except HTTPException as exc:
        assert exc.status_code == 400


if __name__ == "__main__":
    test_rapidocr_engine_singleton_and_recognition()
    test_rapidocr_engine_handles_empty_image()
    test_rapidocr_engine_handles_blank_image()
    test_ocr_service_health_and_endpoint()
    test_ocr_service_rejects_empty_and_invalid_files()
    print("ALL OCR ENGINE & SERVICE CHECKS PASSED")
