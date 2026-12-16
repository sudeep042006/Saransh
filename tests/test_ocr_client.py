from __future__ import annotations

import asyncio

import httpx

from backend.services.ocr.client import OCRClient


def test_ocr_client_success() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/ocr"
        return httpx.Response(
            200,
            json={
                "pointer_id": "img_p1_b000",
                "text": "SARANSH DOCUMENT INTELLIGENCE",
                "confidence": 0.9998,
                "bounding_boxes": [[30.0, 50.0, 800.0, 100.0]],
                "lines": [
                    {
                        "text": "SARANSH DOCUMENT INTELLIGENCE",
                        "confidence": 0.9998,
                        "bbox": [30.0, 50.0, 800.0, 100.0],
                        "polygon": [[30.0, 50.0], [800.0, 50.0], [800.0, 100.0], [30.0, 100.0]],
                    }
                ],
                "image_width": 1200,
                "image_height": 300,
                "status": "success",
                "error": None,
            },
        )

    client = OCRClient(
        base_url="http://ocr-test",
        transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(
        client.recognize_image(b"fake-png-bytes", pointer_id="img_p1_b000")
    )

    assert result.status == "success"
    assert result.pointer_id == "img_p1_b000"
    assert result.text == "SARANSH DOCUMENT INTELLIGENCE"
    assert result.confidence == 0.9998
    assert result.bounding_boxes == [[30.0, 50.0, 800.0, 100.0]]
    assert result.error is None


def test_ocr_client_handles_timeout() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("Timed out", request=request)

    client = OCRClient(
        base_url="http://ocr-test",
        transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(
        client.recognize_image(b"fake-png-bytes", pointer_id="ptr_timeout")
    )

    assert result.status == "timeout"
    assert result.pointer_id == "ptr_timeout"
    assert result.confidence is None
    assert result.text == ""
    assert result.error is not None


def test_ocr_client_handles_http_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Internal Server Error")

    client = OCRClient(
        base_url="http://ocr-test",
        transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(
        client.recognize_image(b"fake-png-bytes", pointer_id="ptr_500")
    )

    assert result.status == "error"
    assert result.pointer_id == "ptr_500"
    assert result.confidence is None
    assert "500" in (result.error or "")


def test_ocr_client_rejects_empty_bytes() -> None:
    client = OCRClient(base_url="http://ocr-test")
    result = asyncio.run(client.recognize_image(b"", pointer_id="ptr_empty"))

    assert result.status == "error"
    assert result.pointer_id == "ptr_empty"
    assert result.error == "Image bytes are empty."
