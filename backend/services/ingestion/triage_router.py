from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import pymupdf


# Initial heuristic thresholds.
# These will be validated and tuned using test PDFs.
MIN_TEXT_CHARACTERS = 20
HYBRID_IMAGE_COVERAGE = 0.08
SCANNED_IMAGE_COVERAGE = 0.20

Classification = Literal["native", "scanned", "hybrid"]
PageStatus = Literal["classified", "blank", "review", "failed"]


class PDFTriageError(Exception):
    """Raised when a PDF cannot be opened or inspected."""


@dataclass(frozen=True)
class PageTriageResult:
    page_number: int
    classification: Classification | None
    status: PageStatus
    text_character_count: int | None
    image_count: int | None
    image_coverage: float | None
    drawing_count: int | None
    requires_ocr: bool
    requires_review: bool
    error: str | None = None


def _calculate_union_area(rectangles: list[pymupdf.Rect]) -> float:
    """Calculate the combined area of rectangles without double-counting overlap."""
    if not rectangles:
        return 0.0

    x_coordinates = sorted(
        {coordinate for rect in rectangles for coordinate in (rect.x0, rect.x1)}
    )

    total_area = 0.0

    for left, right in zip(x_coordinates, x_coordinates[1:]):
        if right <= left:
            continue

        intervals = sorted(
            (rect.y0, rect.y1)
            for rect in rectangles
            if rect.x0 < right and rect.x1 > left
        )

        if not intervals:
            continue

        covered_height = 0.0
        current_start, current_end = intervals[0]

        for start, end in intervals[1:]:
            if start <= current_end:
                current_end = max(current_end, end)
            else:
                covered_height += current_end - current_start
                current_start, current_end = start, end

        covered_height += current_end - current_start
        total_area += (right - left) * covered_height

    return total_area


def _get_image_metrics(
    page: pymupdf.Page,
) -> tuple[int, float]:
    """Return image occurrence count and their combined page-area coverage."""
    page_rect = page.rect
    page_area = page_rect.width * page_rect.height

    if page_area <= 0:
        return 0, 0.0

    image_infos = page.get_image_info(xrefs=True)
    image_rectangles: list[pymupdf.Rect] = []

    for info in image_infos:
        bbox = info.get("bbox")

        if not bbox:
            continue

        image_rect = pymupdf.Rect(bbox) & page_rect

        if image_rect.is_empty or image_rect.width <= 0 or image_rect.height <= 0:
            continue

        image_rectangles.append(image_rect)

    image_area = _calculate_union_area(image_rectangles)
    coverage = min(image_area / page_area, 1.0)

    return len(image_infos), coverage


def _classify_page(
    text_character_count: int,
    image_count: int,
    image_coverage: float,
    drawing_count: int,
) -> tuple[Classification | None, PageStatus]:
    """Classify a page using its extracted text and visual content."""

    # A genuinely empty page should not be sent to OCR.
    if (
        text_character_count == 0
        and image_count == 0
        and drawing_count == 0
    ):
        return None, "blank"

    has_meaningful_text = (
        text_character_count >= MIN_TEXT_CHARACTERS
    )

    if has_meaningful_text:
        if image_coverage >= HYBRID_IMAGE_COVERAGE:
            return "hybrid", "classified"

        return "native", "classified"

    if image_coverage >= SCANNED_IMAGE_COVERAGE:
        return "scanned", "classified"

    # Insufficient evidence: preserve the page for review.
    return None, "review"


def _inspect_page(page: pymupdf.Page) -> PageTriageResult:
    """Inspect one PDF page and produce its triage result."""

    text = page.get_text("text") or ""
    text_character_count = sum(
        1 for character in text if not character.isspace()
    )

    image_count, image_coverage = _get_image_metrics(page)
    drawing_count = len(page.get_drawings())

    classification, status = _classify_page(
        text_character_count=text_character_count,
        image_count=image_count,
        image_coverage=image_coverage,
        drawing_count=drawing_count,
    )

    return PageTriageResult(
        page_number=page.number + 1,
        classification=classification,
        status=status,
        text_character_count=text_character_count,
        image_count=image_count,
        image_coverage=round(image_coverage, 4),
        drawing_count=drawing_count,
        requires_ocr=classification in ("scanned", "hybrid"),
        requires_review=status == "review",
    )


def classify_pdf(pdf_path: str | Path) -> list[PageTriageResult]:
    """
    Inspect a PDF sequentially and classify every page.

    PDF page numbering in the results is one-based.

    Raises:
        PDFTriageError: If the PDF cannot be opened or is not a PDF.

    Returns:
        A list containing exactly one result for each PDF page.
    """
    path = Path(pdf_path)

    try:
        document = pymupdf.open(str(path))
    except Exception as exc:
        raise PDFTriageError(
            f"Could not open PDF '{path}': {exc}"
        ) from exc

    results: list[PageTriageResult] = []

    try:
        if not document.is_pdf:
            raise PDFTriageError(
                f"File is not a PDF: '{path}'"
            )

        if document.needs_pass:
            raise PDFTriageError(
                f"PDF is password-protected: '{path}'"
            )

        for page_index in range(document.page_count):
            try:
                page = document.load_page(page_index)
                result = _inspect_page(page)
            except Exception as exc:
                result = PageTriageResult(
                    page_number=page_index + 1,
                    classification=None,
                    status="failed",
                    text_character_count=None,
                    image_count=None,
                    image_coverage=None,
                    drawing_count=None,
                    requires_ocr=False,
                    requires_review=True,
                    error=str(exc),
                )

            results.append(result)

    finally:
        document.close()

    return results