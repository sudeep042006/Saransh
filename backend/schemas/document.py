from __future__ import annotations

import math
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator, model_validator

BlockType = Literal["text", "heading", "table", "ocr_text", "list", "failed"]
ExtractionMethod = Literal["pymupdf", "paddleocr", "rapidocr", "openpyxl", "csv"]
_SPREADSHEET_METHODS: frozenset[str] = frozenset({"openpyxl", "csv"})


class StructuredBlock(BaseModel):
    """Shared Saransh extraction contract v1 for all document blocks."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    document_id: UUID = Field(description="Unique document UUID (serialized as string).")
    filename: str = Field(min_length=1, description="Original source filename.")
    page: int | None = Field(
        default=None,
        ge=1,
        description="1-based PDF page number; null for spreadsheets.",
    )
    block_id: str = Field(
        min_length=1,
        description="Stable block identifier unique within its document.",
    )
    type: BlockType = Field(description="Semantic block type.")
    content: str = Field(description="Extracted content; Markdown for table blocks.")
    bbox: list[float] | None = Field(
        default=None,
        description="Bounding box [x0, y0, x1, y1] in PDF points (top-left origin); null if unavailable.",
    )
    reading_order: int = Field(
        ge=0,
        description="0-based reading order within each page or sheet.",
    )
    extraction_method: ExtractionMethod = Field(
        description="Extraction engine that produced this block.",
    )
    confidence: float | None = Field(
        default=None,
        ge=0.0,
        le=1.0,
        description="Extraction confidence in [0, 1] when available; null otherwise.",
    )
    sheet_name: str | None = Field(
        default=None,
        description="Spreadsheet sheet name; null for PDFs.",
    )
    row_range: list[int] | None = Field(
        default=None,
        description="1-based inclusive spreadsheet row range [start_row, end_row]; null for PDFs.",
    )

    @field_validator("filename", "block_id", "content", "sheet_name", mode="before")
    @classmethod
    def _sanitize_utf8_text(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        cleaned = value.replace("\x00", "")
        return cleaned.encode("utf-8", errors="replace").decode("utf-8")

    @field_serializer("document_id")
    def _serialize_document_id(self, value: UUID) -> str:
        return str(value)

    @field_validator("bbox")
    @classmethod
    def _validate_bbox(cls, value: list[float] | None) -> list[float] | None:
        if value is None:
            return None
        if len(value) != 4:
            raise ValueError("bbox must contain exactly 4 coordinates: [x0, y0, x1, y1].")
        if any(not math.isfinite(coord) for coord in value):
            raise ValueError("bbox coordinates must be finite numbers.")
        x0, y0, x1, y1 = value
        if x0 < 0 or y0 < 0:
            raise ValueError("bbox coordinates must be non-negative (top-left origin).")
        if x1 < x0 or y1 < y0:
            raise ValueError("bbox must satisfy x1 >= x0 and y1 >= y0.")
        return value

    @field_validator("confidence")
    @classmethod
    def _validate_confidence(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            raise ValueError("confidence must be a finite number between 0 and 1.")
        return value

    @field_validator("row_range")
    @classmethod
    def _validate_row_range(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        if len(value) != 2:
            raise ValueError("row_range must contain exactly 2 integers: [start_row, end_row].")
        start_row, end_row = value
        if start_row < 1 or end_row < start_row:
            raise ValueError("row_range must contain two positive integers with end_row >= start_row.")
        return value

    @model_validator(mode="after")
    def _validate_contract_invariants(self) -> StructuredBlock:
        is_spreadsheet = self.extraction_method in _SPREADSHEET_METHODS

        if is_spreadsheet:
            if self.page is not None:
                raise ValueError("Spreadsheet blocks must have page=null.")
            if not self.sheet_name:
                raise ValueError("Spreadsheet blocks must provide a non-empty sheet_name.")
            if self.row_range is None:
                raise ValueError("Spreadsheet blocks must provide a [start_row, end_row] row_range.")
            if self.bbox is not None:
                raise ValueError("Spreadsheet blocks must have bbox=null.")
        else:
            if self.page is None:
                raise ValueError("PDF/OCR blocks must provide a 1-based page number.")
            if self.sheet_name is not None:
                raise ValueError("PDF/OCR blocks must have sheet_name=null.")
            if self.row_range is not None:
                raise ValueError("PDF/OCR blocks must have row_range=null.")

        if self.type == "table":
            if "|" not in self.content or "---" not in self.content:
                raise ValueError(
                    "Table blocks must represent content as a Markdown table (with '|' and '---' separator)."
                )

        return self


def validate_unique_block_ids(blocks: list[StructuredBlock]) -> list[StructuredBlock]:
    """Verify that block_id values are unique within each document_id."""
    seen: dict[UUID, set[str]] = {}
    for block in blocks:
        doc_blocks = seen.setdefault(block.document_id, set())
        if block.block_id in doc_blocks:
            raise ValueError(
                f"Duplicate block_id '{block.block_id}' in document '{block.document_id}'."
            )
        doc_blocks.add(block.block_id)
    return blocks
