from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator
import math

class ImagePointer(BaseModel):
    """Reference to an image occurrence inside a PDF page."""

    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    filename: str = Field(min_length=1)

    # PDF page numbers are one-based.
    page: int = Field(ge=1)

    # Unique within the document.
    block_id: str = Field(min_length=1)

    # Original PDF page coordinates: [x0, y0, x1, y1].
    bbox: list[float]

    reading_order: int = Field(ge=0)

    # Reference identifying the image occurrence.
    image_ref: str = Field(min_length=1)

    # PyMuPDF image xref. Zero or None can occur for inline images.
    xref: int | None = Field(default=None, ge=0)

    @field_validator("bbox")
    @classmethod
    def validate_bbox(cls, value: list[float]) -> list[float]:
        if len(value) != 4:
            raise ValueError("bbox must contain exactly four coordinates")

        x0, y0, x1, y1 = value

        if not all(math.isfinite(coordinate) for coordinate in value):
            raise ValueError("bbox coordinates must be finite")

        if x1 <= x0 or y1 <= y0:
            raise ValueError("bbox must form a valid rectangle")

        return value