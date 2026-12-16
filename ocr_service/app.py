from __future__ import annotations

from io import BytesIO
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from PIL import Image, UnidentifiedImageError
from pydantic import BaseModel, Field

from ocr_service.engine import get_ocr_engine

MAX_IMAGE_BYTES = 20 * 1024 * 1024  # 20 MB
ALLOWED_IMAGE_FORMATS = frozenset({"PNG", "JPEG", "WEBP", "TIFF", "BMP"})

app = FastAPI(title="Saransh OCR Service", version="1.0.0")


class OCRLineSchema(BaseModel):
    text: str
    confidence: float | None = None
    bbox: list[float] = Field(default_factory=list)
    polygon: list[list[float]] = Field(default_factory=list)


class OCRResponseSchema(BaseModel):
    pointer_id: str | None = None
    text: str
    confidence: float | None = None
    bounding_boxes: list[list[float]] = Field(default_factory=list)
    lines: list[OCRLineSchema] = Field(default_factory=list)
    image_width: int
    image_height: int
    status: str
    error: str | None = None


@app.on_event("startup")
def startup_event() -> None:
    """Initialize RapidOCR engine once on service startup."""
    get_ocr_engine().warmup()


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "healthy", "engine": "rapidocr"}


@app.post("/ocr", response_model=OCRResponseSchema)
async def ocr_endpoint(
    file: UploadFile = File(...),
    pointer_id: str | None = Form(default=None),
) -> OCRResponseSchema:
    raw_bytes = await file.read()

    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Uploaded image file is empty.")

    if len(raw_bytes) > MAX_IMAGE_BYTES:
        raise HTTPException(
            status_code=413,
            detail=f"Image exceeds maximum allowed size of {MAX_IMAGE_BYTES} bytes.",
        )

    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            image_format = (img.format or "").upper()
            if image_format not in ALLOWED_IMAGE_FORMATS:
                raise HTTPException(
                    status_code=415,
                    detail=(
                        f"Unsupported image format '{image_format or 'unknown'}'. "
                        f"Allowed: {sorted(ALLOWED_IMAGE_FORMATS)}"
                    ),
                )
            rgb_image = img.convert("RGB")
            width, height = rgb_image.size
    except HTTPException:
        raise
    except (UnidentifiedImageError, OSError, ValueError) as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid or corrupted image file: {exc}",
        ) from exc

    result = get_ocr_engine().recognize(rgb_image)
    payload = result.to_dict()

    return OCRResponseSchema(
        pointer_id=pointer_id,
        text=payload["text"],
        confidence=payload["confidence"],
        bounding_boxes=payload["bounding_boxes"],
        lines=[OCRLineSchema(**line) for line in payload["lines"]],
        image_width=width,
        image_height=height,
        status=payload["status"],
        error=payload["error"],
    )
