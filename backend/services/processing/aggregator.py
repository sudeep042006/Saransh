from __future__ import annotations

from uuid import UUID

from pydantic import BaseModel, Field

from backend.schemas.document import StructuredBlock, validate_unique_block_ids

_SPREADSHEET_METHODS = frozenset({"openpyxl", "csv"})


class AggregationFailure(BaseModel):
    block_id: str
    page: int | None = None
    sheet_name: str | None = None
    reason: str


class AggregationResult(BaseModel):
    """Deterministic, validated aggregation of extracted StructuredBlocks."""

    document_id: str
    blocks: list[StructuredBlock] = Field(default_factory=list)
    is_empty: bool = False
    total_blocks: int = 0
    failed_blocks: int = 0
    failed_details: list[AggregationFailure] = Field(default_factory=list)
    processed_pages: int | None = None
    page_count: int | None = None
    sheet_names: list[str] = Field(default_factory=list)


def aggregate_blocks(
    blocks: list[StructuredBlock],
    *,
    document_id: str | UUID | None = None,
) -> AggregationResult:
    """Deterministically order, validate, and summarize extracted blocks.

    - Preserves original worksheet appearance order and PDF page/reading order.
    - Enforces unique block IDs within the document.
    - Never mixes PDF-specific (page/bbox) and spreadsheet-specific (sheet_name/row_range) metadata.
    - Explicitly tracks failed regions and empty documents.
    """
    doc_str = str(document_id) if document_id is not None else (
        str(blocks[0].document_id) if blocks else ""
    )

    if not blocks:
        return AggregationResult(
            document_id=doc_str,
            blocks=[],
            is_empty=True,
            total_blocks=0,
            failed_blocks=0,
            processed_pages=None,
            page_count=None,
            sheet_names=[],
        )

    for b in blocks:
        if doc_str and str(b.document_id) != doc_str:
            raise ValueError(
                f"Block '{b.block_id}' belongs to document '{b.document_id}', expected '{doc_str}'."
            )

    validate_unique_block_ids(blocks)

    sheet_order: dict[str | None, int] = {}
    for b in blocks:
        if b.sheet_name not in sheet_order:
            sheet_order[b.sheet_name] = len(sheet_order)

    ordered = sorted(
        blocks,
        key=lambda b: (b.page or 0, sheet_order[b.sheet_name], b.reading_order),
    )

    has_pdf = any(b.extraction_method not in _SPREADSHEET_METHODS for b in ordered)
    has_sheet = any(b.extraction_method in _SPREADSHEET_METHODS for b in ordered)
    if has_pdf and has_sheet:
        raise ValueError("Cannot mix PDF and spreadsheet blocks in a single document aggregation.")

    failed_details = [
        AggregationFailure(
            block_id=b.block_id,
            page=b.page,
            sheet_name=b.sheet_name,
            reason=b.content,
        )
        for b in ordered
        if b.type == "failed"
    ]

    if has_pdf:
        pages_seen = {b.page for b in ordered if b.page is not None}
        processed_pages = len(pages_seen)
        page_count = max(pages_seen) if pages_seen else None
        sheet_names: list[str] = []
    else:
        processed_pages = None
        page_count = None
        sheet_names = [s for s in sheet_order.keys() if s is not None]

    return AggregationResult(
        document_id=doc_str,
        blocks=ordered,
        is_empty=False,
        total_blocks=len(ordered),
        failed_blocks=len(failed_details),
        failed_details=failed_details,
        processed_pages=processed_pages,
        page_count=page_count,
        sheet_names=sheet_names,
    )

