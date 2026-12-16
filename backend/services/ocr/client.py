from __future__ import annotations

import os
from typing import Any

import httpx
from pydantic import BaseModel, Field


DEFAULT_OCR_SERVICE_URL = os.getenv("OCR_SERVICE_URL", "http://localhost:8001")
DEFAULT_OCR_TIMEOUT_SECONDS = float(os.getenv("OCR_TIMEOUT_SECONDS", "30.0"))


class OCRLine(BaseModel):
    text: str
    confidence: float | None = None
    bbox: list[float] = Field(default_factory=list)
    polygon: list[list[float]] = Field(default_factory=list)


class OCRClientResponse(BaseModel):
    """Structured OCR response returned to the backend extraction pipeline."""

    pointer_id: str | None = None
    text: str = ""
    confidence: float | None = None
    bounding_boxes: list[list[float]] = Field(default_factory=list)
    lines: list[OCRLine] = Field(default_factory=list)
    image_width: int | None = None
    image_height: int | None = None
    status: str = "success"
    error: str | None = None


class OCRClient:
    """Async HTTPX client for communicating with the RapidOCR service."""

    def __init__(
        self,
        base_url: str = DEFAULT_OCR_SERVICE_URL,
        timeout: float = DEFAULT_OCR_TIMEOUT_SECONDS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self._transport = transport

    def _build_async_client(self) -> httpx.AsyncClient:
        kwargs: dict[str, Any] = {
            "base_url": self.base_url,
            "timeout": self.timeout,
        }
        if self._transport is not None:
            kwargs["transport"] = self._transport
        return httpx.AsyncClient(**kwargs)

    async def health(self) -> dict[str, Any]:
        """Check OCR service health."""
        try:
            async with self._build_async_client() as client:
                response = await client.get("/health")
                response.raise_for_status()
                return response.json()
        except (httpx.HTTPError, ValueError) as exc:
            return {"status": "unhealthy", "error": str(exc)}

    async def recognize_image(
        self,
        image_bytes: bytes,
        *,
        filename: str = "region.png",
        content_type: str = "image/png",
        pointer_id: str | None = None,
    ) -> OCRClientResponse:
        """Send image bytes to the OCR service and return a structured result."""
        if not image_bytes:
            return OCRClientResponse(
                pointer_id=pointer_id,
                status="error",
                error="Image bytes are empty.",
            )

        files = {"file": (filename, image_bytes, content_type)}
        data = {"pointer_id": pointer_id} if pointer_id is not None else None

        try:
            async with self._build_async_client() as client:
                response = await client.post("/ocr", files=files, data=data)
                response.raise_for_status()
                payload = response.json()
        except httpx.TimeoutException as exc:
            return OCRClientResponse(
                pointer_id=pointer_id,
                status="timeout",
                error=f"OCR request timed out: {exc}",
            )
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text
            return OCRClientResponse(
                pointer_id=pointer_id,
                status="error",
                error=f"OCR service returned HTTP {exc.response.status_code}: {detail}",
            )
        except httpx.RequestError as exc:
            return OCRClientResponse(
                pointer_id=pointer_id,
                status="error",
                error=f"OCR service request failed: {exc}",
            )
        except ValueError as exc:
            return OCRClientResponse(
                pointer_id=pointer_id,
                status="error",
                error=f"Invalid JSON response from OCR service: {exc}",
            )

        return OCRClientResponse.model_validate(payload)
