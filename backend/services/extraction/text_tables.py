from __future__ import annotations

import re
from pathlib import Path
from statistics import median
from typing import Any
from uuid import UUID

import pymupdf

from backend.schemas.document import (
    StructuredBlock,
    validate_unique_block_ids,
)


def _normalise_text(value: str) -> str:
    """Remove excessive whitespace while preserving meaningful line breaks."""
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in value.splitlines()]
    return "\n".join(line for line in lines if line)


def _bbox_from_rect(rect: Any) -> list[float]:
    """Convert a PyMuPDF rectangle into contract-compatible coordinates."""
    return [
        round(float(rect.x0), 2),
        round(float(rect.y0), 2),
        round(float(rect.x1), 2),
        round(float(rect.y1), 2),
    ]


def _overlaps(a: Any, b: Any) -> bool:
    """Return True when two rectangles have a meaningful intersection."""
    intersection = a & b
    if intersection.is_empty:
        return False

    intersection_area = intersection.get_area()
    smaller_area = min(a.get_area(), b.get_area())

    if smaller_area <= 0:
        return False

    return intersection_area / smaller_area >= 0.50


def _escape_markdown_cell(value: Any) -> str:
    """Make a cell safe for a Markdown table."""
    if value is None:
        return ""

    text = str(value).replace("\n", " ").replace("\r", " ")
    return text.replace("|", r"\|").strip()


def _table_to_markdown(rows: list[list[Any]]) -> str | None:
    """Convert extracted table rows into a Markdown table."""
    if not rows:
        return None

    normalised = [
        [_escape_markdown_cell(cell) for cell in row]
        for row in rows
    ]

    width = max((len(row) for row in normalised), default=0)
    if width == 0:
        return None

    normalised = [
        row + [""] * (width - len(row))
        for row in normalised
    ]

    # Markdown requires a header and separator row.
    header = normalised[0]
    body = normalised[1:]

    lines = [
        "| " + " | ".join(header) + " |",
        "| " + " | ".join(["---"] * width) + " |",
    ]

    for row in body:
        lines.append("| " + " | ".join(row) + " |")

    return "\n".join(lines)



def _get_page_tables(page: pymupdf.Page) -> list[dict[str, Any]]:
    """Detect tables and preserve individual table extraction failures."""
    results: list[dict[str, Any]] = []

    finder = page.find_tables()

    for table in finder.tables:
        rect = pymupdf.Rect(table.bbox)

        try:
            markdown = _table_to_markdown(table.extract())

            if not markdown:
                continue

            results.append(
                {
                    "rect": rect,
                    "content": markdown,
                    "type": "table",
                }
            )

        except Exception as exc:
            results.append(
                {
                    "rect": rect,
                    "content": (
                        f"Table extraction failed: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                    "type": "failed",
                }
            )

    return results


def _get_text_blocks(
    page: pymupdf.Page,
    table_rects: list[pymupdf.Rect],
) -> list[dict[str, Any]]:
    """Extract native text blocks, excluding detected tables."""

    import re

    page_dict = page.get_text("dict", sort=False)
    raw_blocks: list[dict[str, Any]] = []
    font_sizes: list[float] = []

    for block in page_dict.get("blocks", []):
        if block.get("type") != 0:
            continue

        rect = pymupdf.Rect(block["bbox"])

        if any(_overlaps(rect, table_rect) for table_rect in table_rects):
            continue

        lines = block.get("lines", [])
        spans = [
            span
            for line in lines
            for span in line.get("spans", [])
            if span.get("text", "").strip()
        ]

        content = _normalise_text(
            "\n".join(
                "".join(
                    span.get("text", "")
                    for span in line.get("spans", [])
                )
                for line in lines
            )
        )

        if not content:
            continue

        for span in spans:
            size = span.get("size")
            if isinstance(size, (int, float)) and size > 0:
                font_sizes.append(float(size))

        raw_blocks.append({
            "rect": rect,
            "content": content,
            "spans": spans,
        })

    typical_font_size = median(font_sizes) if font_sizes else 0.0

    # Explicit structural patterns, not arbitrary numbered paragraphs.
    structural_heading_pattern = re.compile(
        r"^(?:"
        r"CHAPTER\s*[-:]?\s*\d+|"
        r"SCHEDULE\s+[IVXLCDM\d]+|"
        r"APPENDIX\s+[A-Z\d]+|"
        r"ANNEX(?:URE)?\s+[A-Z\d]+|"
        r"TABLE\s+OF\s+CONTENTS|"
        r"LIST\s+OF\s+(?:TABLES|FIGURES)|"
        r"REFERENCES|"
        r"BIBLIOGRAPHY|"
        r"CONCLUSIONS?|"
        r"ACKNOWLEDGEMENTS?"
        r")\b",
        re.IGNORECASE,
    )

    for block in raw_blocks:
        spans = block["spans"]
        content = block["content"].strip()

        largest_size = max(
            (
                float(span.get("size", 0))
                for span in spans
            ),
            default=0.0,
        )

        content_lines = [
            line.strip()
            for line in content.splitlines()
            if line.strip()
        ]
        is_explicit_heading = (
            bool(structural_heading_pattern.match(content))
            and len(content) <= 150
            and len(content_lines) <= 2
        )

        # A heading based on typography must be noticeably larger
        # than ordinary body text. Bold alone is insufficient.
        is_large_heading = (
            typical_font_size > 0
            and largest_size >= typical_font_size * 1.35
            and len(content) <= 150
        )

        block["type"] = (
            "heading"
            if is_explicit_heading or is_large_heading
            else "text"
        )

    return raw_blocks



def extract_page_blocks(
    page: pymupdf.Page,
    document_id: UUID,
    filename: str,
    page_number: int,
) -> list[StructuredBlock]:
    """Extract native text and tables while preserving table failures."""

    table_error: str | None = None

    # Table detection must not prevent native text extraction.
    try:
        tables = _get_page_tables(page)
    except Exception as exc:
        tables = []
        table_error = (
            f"Table detection failed: {type(exc).__name__}: {exc}"
        )

    table_rects = [item["rect"] for item in tables]
    text_blocks = _get_text_blocks(page, table_rects)

    items: list[dict[str, Any]] = []

    for table in tables:
        items.append(
            {
                "rect": table["rect"],
                "content": table["content"],
                "type": table["type"],
            }
        )

    for block in text_blocks:
        items.append(
            {
                "rect": block["rect"],
                "content": block["content"],
                "type": block["type"],
            }
        )

    # Deterministic top-to-bottom, then left-to-right ordering.
    items.sort(
        key=lambda item: (
            round(item["rect"].y0, 1),
            round(item["rect"].x0, 1),
        )
    )

    result: list[StructuredBlock] = []

    for reading_order, item in enumerate(items):
        result.append(
            StructuredBlock(
                document_id=document_id,
                filename=filename,
                page=page_number,
                block_id=(
                    f"{document_id}_p{page_number}_b{reading_order:03d}"
                ),
                type=item["type"],
                content=item["content"],
                bbox=_bbox_from_rect(item["rect"]),
                reading_order=reading_order,
                extraction_method="pymupdf",
                confidence=None,
                sheet_name=None,
                row_range=None,
            )
        )

    # Preserve the table-detection failure without discarding text.
    if table_error is not None:
        reading_order = len(result)

        result.append(
            StructuredBlock(
                document_id=document_id,
                filename=filename,
                page=page_number,
                block_id=(
                    f"{document_id}_p{page_number}_b{reading_order:03d}"
                ),
                type="failed",
                content=table_error,
                bbox=None,
                reading_order=reading_order,
                extraction_method="pymupdf",
                confidence=None,
                sheet_name=None,
                row_range=None,
            )
        )

    return result



def extract_pdf_blocks(
    pdf_path: str | Path,
    document_id: UUID,
    filename: str | None = None,
) -> list[StructuredBlock]:
    """Extract native text and tables from every page of a PDF.

    Page numbers are 1-based. Page-level failures are represented by
    explicit failed blocks instead of being silently discarded.
    """
    path = Path(pdf_path)
    source_filename = filename or path.name

    blocks: list[StructuredBlock] = []

    with pymupdf.open(path) as document:
        if document.needs_pass:
            raise ValueError("Password-protected PDFs are not supported.")

        for page_index in range(document.page_count):
            page_number = page_index + 1

            try:
                page = document.load_page(page_index)
                page_blocks = extract_page_blocks(
                    page=page,
                    document_id=document_id,
                    filename=source_filename,
                    page_number=page_number,
                )
                blocks.extend(page_blocks)

            except Exception as exc:
                blocks.append(
                    StructuredBlock(
                        document_id=document_id,
                        filename=source_filename,
                        page=page_number,
                        block_id=f"{document_id}_p{page_number}_b000",
                        type="failed",
                        content=f"Page extraction failed: {type(exc).__name__}: {exc}",
                        bbox=None,
                        reading_order=0,
                        extraction_method="pymupdf",
                        confidence=None,
                        sheet_name=None,
                        row_range=None,
                    )
                )

    return validate_unique_block_ids(blocks)
