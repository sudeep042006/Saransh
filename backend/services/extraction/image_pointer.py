
from __future__ import annotations

import math
from uuid import UUID

import pymupdf

from backend.schemas.pointer import ImagePointer


def extract_page_image_pointers(
    page: pymupdf.Page,
    document_id: UUID,
    filename: str,
    page_number: int,
) -> list[ImagePointer]:
    """Extract a pointer for every image occurrence on a PDF page."""

    if page_number < 1:
        raise ValueError("page_number must be one-based and >= 1")

    image_infos = page.get_image_info(xrefs=True)
    occurrences: list[dict] = []

    for info in image_infos:
        bbox = info.get("bbox")

        if bbox is None or len(bbox) != 4:
            raise ValueError(
                f"Invalid image bounding box on page {page_number}"
            )

        coordinates = [float(value) for value in bbox]

        if not all(math.isfinite(value) for value in coordinates):
            raise ValueError(
                f"Non-finite image coordinates on page {page_number}"
            )

        x0, y0, x1, y1 = coordinates

        if x1 <= x0 or y1 <= y0:
            raise ValueError(
                f"Invalid image geometry on page {page_number}: {bbox}"
            )

        occurrences.append(
            {
                "bbox": coordinates,
                "xref": info.get("xref") or None,
            }
        )

    # Sort top-to-bottom, then left-to-right.
    occurrences = [
        item
        for _, item in sorted(
            enumerate(occurrences),
            key=lambda pair: (
                round(pair[1]["bbox"][1], 2),
                round(pair[1]["bbox"][0], 2),
                pair[0],
            ),
        )
    ]

    pointers: list[ImagePointer] = []

    for reading_order, occurrence in enumerate(occurrences):
        image_ref = (
            f"{document_id}:p{page_number}:image{reading_order:03d}"
        )

        pointers.append(
            ImagePointer(
                document_id=document_id,
                filename=filename,
                page=page_number,
                block_id=f"img_p{page_number}_b{reading_order:03d}",
                bbox=occurrence["bbox"],
                reading_order=reading_order,
                image_ref=image_ref,
                xref=occurrence["xref"],
            )
        )

    return pointers
