from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Awaitable, Callable
from uuid import UUID

import pymupdf

from backend.config import settings

from backend.schemas.document import (
    StructuredBlock,
    validate_unique_block_ids,
)
from backend.services.extraction.text_tables import extract_page_blocks
from backend.services.ingestion.spreadsheet_parser import (
    DEFAULT_MAX_ROWS_PER_BLOCK,
    extract_csv_blocks,
    extract_xlsx_blocks,
)
from backend.services.ingestion.triage_router import (
    PDFTriageError,
    PageTriageResult,
    classify_pdf,
)
from backend.services.ocr.client import OCRClient, OCRClientResponse
from backend.services.processing.aggregator import AggregationResult, aggregate_blocks

DEFAULT_OCR_DPI = 200


def scale_ocr_bbox_to_pdf(
    bbox: list[float],
    render_width: int,
    render_height: int,
    page_width: float,
    page_height: float,
) -> list[float] | None:
    """Scale [x0, y0, x1, y1] from rendered image pixels to PDF page points."""
    if len(bbox) != 4 or render_width <= 0 or render_height <= 0:
        return None
    if page_width <= 0 or page_height <= 0:
        return None

    scale_x = page_width / float(render_width)
    scale_y = page_height / float(render_height)

    x0 = max(0.0, min(page_width, float(bbox[0]) * scale_x))
    y0 = max(0.0, min(page_height, float(bbox[1]) * scale_y))
    x1 = max(x0, min(page_width, float(bbox[2]) * scale_x))
    y1 = max(y0, min(page_height, float(bbox[3]) * scale_y))

    return [round(x0, 2), round(y0, 2), round(x1, 2), round(y1, 2)]


def _normalize_for_dedup(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _is_duplicate_of_native(
    ocr_text: str,
    native_blocks: list[StructuredBlock],
) -> bool:
    """Conservatively skip OCR lines already captured verbatim in native blocks."""
    norm_ocr = _normalize_for_dedup(ocr_text)
    if not norm_ocr:
        return True

    for block in native_blocks:
        if block.type == "failed":
            continue
        norm_native = _normalize_for_dedup(block.content)
        if norm_ocr in norm_native:
            return True
    return False


def _ocr_response_to_blocks(
    ocr_result: OCRClientResponse,
    *,
    document_id: UUID,
    filename: str,
    page_number: int,
    render_width: int,
    render_height: int,
    page_width: float,
    page_height: float,
    existing_native_blocks: list[StructuredBlock],
    starting_reading_order: int,
) -> list[StructuredBlock]:
    """Convert an OCRClientResponse into StructuredBlock records."""
    if ocr_result.status != "success":
        return [
            StructuredBlock(
                document_id=document_id,
                filename=filename,
                page=page_number,
                block_id=f"{document_id}_p{page_number}_ocr_failed",
                type="failed",
                content=(
                    f"OCR failed ({ocr_result.status}): "
                    f"{ocr_result.error or 'unknown error'}"
                ),
                bbox=None,
                reading_order=starting_reading_order,
                extraction_method="pymupdf",
                confidence=None,
                sheet_name=None,
                row_range=None,
            )
        ]

    blocks: list[StructuredBlock] = []
    img_w = ocr_result.image_width or render_width
    img_h = ocr_result.image_height or render_height

    if ocr_result.lines:
        for idx, line in enumerate(ocr_result.lines):
            text = line.text.strip()
            if not text:
                continue
            if existing_native_blocks and _is_duplicate_of_native(
                text, existing_native_blocks
            ):
                continue

            pdf_bbox = (
                scale_ocr_bbox_to_pdf(
                    line.bbox,
                    render_width=img_w,
                    render_height=img_h,
                    page_width=page_width,
                    page_height=page_height,
                )
                if line.bbox
                else None
            )

            blocks.append(
                StructuredBlock(
                    document_id=document_id,
                    filename=filename,
                    page=page_number,
                    block_id=f"{document_id}_p{page_number}_ocr_{idx:03d}",
                    type="ocr_text",
                    content=text,
                    bbox=pdf_bbox,
                    reading_order=starting_reading_order + len(blocks),
                    extraction_method="rapidocr",
                    confidence=line.confidence,
                    sheet_name=None,
                    row_range=None,
                )
            )
    elif ocr_result.text.strip():
        text = ocr_result.text.strip()
        if not (
            existing_native_blocks
            and _is_duplicate_of_native(text, existing_native_blocks)
        ):
            blocks.append(
                StructuredBlock(
                    document_id=document_id,
                    filename=filename,
                    page=page_number,
                    block_id=f"{document_id}_p{page_number}_ocr_000",
                    type="ocr_text",
                    content=text,
                    bbox=None,
                    reading_order=starting_reading_order,
                    extraction_method="rapidocr",
                    confidence=ocr_result.confidence,
                    sheet_name=None,
                    row_range=None,
                )
            )

    return blocks


async def process_pdf(
    pdf_path: str | Path,
    document_id: UUID,
    filename: str | None = None,
    ocr_client: OCRClient | None = None,
    dpi: int = DEFAULT_OCR_DPI,
    ocr_concurrency: int | None = None,
    on_page_progress: Callable[[int, int], Awaitable[None] | None] | None = None,
) -> list[StructuredBlock]:
    """Process a PDF using triage, native extraction, and bounded parallel OCR."""
    path = Path(pdf_path)
    source_filename = filename or path.name
    client = ocr_client or OCRClient()
    max_ocr = max(1, settings.ocr_concurrency if ocr_concurrency is None else ocr_concurrency)

    triage_results: list[PageTriageResult] = classify_pdf(path)
    total_pages = len(triage_results)
    completed_pages = 0

    async def _emit_progress() -> None:
        if on_page_progress is None:
            return
        res = on_page_progress(completed_pages, total_pages)
        if asyncio.iscoroutine(res):
            await res

    await _emit_progress()

    page_blocks_map: dict[int, list[StructuredBlock]] = {}
    ocr_tasks: list[tuple[int, bytes, int, int, float, float, list[StructuredBlock]]] = []

    with pymupdf.open(str(path)) as document:
        if not document.is_pdf:
            raise PDFTriageError(f"File is not a PDF: '{path}'")
        if document.needs_pass:
            raise PDFTriageError(f"PDF is password-protected: '{path}'")

        for idx, triage in enumerate(triage_results):
            page_number = triage.page_number

            if triage.status == "blank":
                completed_pages += 1
                await _emit_progress()
                await asyncio.sleep(0)
                continue

            if triage.status == "failed":
                page_blocks_map[page_number] = [
                    StructuredBlock(
                        document_id=document_id,
                        filename=source_filename,
                        page=page_number,
                        block_id=f"{document_id}_p{page_number}_b000",
                        type="failed",
                        content=f"Page triage failed: {triage.error or 'unknown error'}",
                        bbox=None,
                        reading_order=0,
                        extraction_method="pymupdf",
                        confidence=None,
                        sheet_name=None,
                        row_range=None,
                    )
                ]
                completed_pages += 1
                await _emit_progress()
                await asyncio.sleep(0)
                continue

            page = document.load_page(page_number - 1)
            native_blocks: list[StructuredBlock] = []

            if triage.classification in ("native", "hybrid") or (
                triage.status == "review" and not triage.requires_ocr
            ):
                native_blocks = extract_page_blocks(
                    page=page,
                    document_id=document_id,
                    filename=source_filename,
                    page_number=page_number,
                )
            page_blocks_map[page_number] = list(native_blocks)

            if triage.requires_ocr:
                pixmap = page.get_pixmap(dpi=dpi, alpha=False)
                png_bytes = pixmap.tobytes("png")
                ocr_tasks.append(
                    (
                        page_number,
                        png_bytes,
                        pixmap.width,
                        pixmap.height,
                        float(page.rect.width),
                        float(page.rect.height),
                        native_blocks,
                    )
                )
            else:
                completed_pages += 1
                await _emit_progress()
                await asyncio.sleep(0)

    await _emit_progress()

    if ocr_tasks:
        sem = asyncio.Semaphore(max_ocr)

        async def _run_ocr(
            page_number: int,
            png_bytes: bytes,
            render_w: int,
            render_h: int,
            page_w: float,
            page_h: float,
            native_blocks: list[StructuredBlock],
        ) -> tuple[int, list[StructuredBlock]]:
            nonlocal completed_pages
            pointer_id = f"{document_id}_p{page_number}_ocr"
            async with sem:
                ocr_result = await client.recognize_image(
                    png_bytes,
                    filename=f"{source_filename}_p{page_number}.png",
                    pointer_id=pointer_id,
                )
            ocr_blocks = _ocr_response_to_blocks(
                ocr_result,
                document_id=document_id,
                filename=source_filename,
                page_number=page_number,
                render_width=render_w,
                render_height=render_h,
                page_width=page_w,
                page_height=page_h,
                existing_native_blocks=native_blocks,
                starting_reading_order=len(native_blocks),
            )
            completed_pages += 1
            await _emit_progress()
            return page_number, ocr_blocks

        ocr_outputs = await asyncio.gather(*(_run_ocr(*t) for t in ocr_tasks))
        for page_number, ocr_blocks in ocr_outputs:
            page_blocks_map.setdefault(page_number, []).extend(ocr_blocks)

    await _emit_progress()

    all_blocks: list[StructuredBlock] = []
    for triage in triage_results:
        all_blocks.extend(page_blocks_map.get(triage.page_number, []))

    return validate_unique_block_ids(all_blocks)


class UnsupportedDocumentFormatError(ValueError):
    """Raised when a file extension is not supported by the unified pipeline."""


async def process_document(
    file_path: str | Path,
    document_id: UUID,
    filename: str | None = None,
    *,
    ocr_client: OCRClient | None = None,
    dpi: int = DEFAULT_OCR_DPI,
    max_rows_per_block: int = DEFAULT_MAX_ROWS_PER_BLOCK,
    on_page_progress: Callable[[int, int], Awaitable[None] | None] | None = None,
) -> AggregationResult:
    """Unified extraction entry point routing PDF, XLSX, and CSV to verified parsers."""
    path = Path(file_path)
    source_filename = filename or path.name
    ext = Path(source_filename).suffix.lower() or path.suffix.lower()

    if ext == ".pdf":
        blocks = await process_pdf(
            pdf_path=path,
            document_id=document_id,
            filename=source_filename,
            ocr_client=ocr_client,
            dpi=dpi,
            on_page_progress=on_page_progress,
        )
    elif ext == ".xlsx":
        blocks = extract_xlsx_blocks(
            xlsx_path=path,
            document_id=document_id,
            filename=source_filename,
            max_rows_per_block=max_rows_per_block,
        )
    elif ext == ".csv":
        blocks = extract_csv_blocks(
            csv_path=path,
            document_id=document_id,
            filename=source_filename,
            max_rows_per_block=max_rows_per_block,
        )
    else:
        raise UnsupportedDocumentFormatError(
            f"Unsupported document format '{ext or 'unknown'}'. Supported: .pdf, .xlsx, .csv."
        )

    return aggregate_blocks(blocks, document_id=document_id)
