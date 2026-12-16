
from uuid import uuid4

import pymupdf

from backend.services.extraction.image_pointer import (
    extract_page_image_pointers,
)


def test_empty_page_returns_no_image_pointers():
    document = pymupdf.open()
    page = document.new_page()

    pointers = extract_page_image_pointers(
        page=page,
        document_id=uuid4(),
        filename="empty.pdf",
        page_number=1,
    )

    assert pointers == []
    document.close()


def test_image_occurrence_is_preserved():
    document = pymupdf.open()
    page = document.new_page(width=400, height=400)

    pixmap = pymupdf.Pixmap(
        pymupdf.csRGB,
        pymupdf.IRect(0, 0, 50, 50),
        0,
    )
    pixmap.clear_with(255)

    image_bytes = pixmap.tobytes("png")

    page.insert_image(
        pymupdf.Rect(20, 30, 120, 130),
        stream=image_bytes,
    )

    pointers = extract_page_image_pointers(
        page=page,
        document_id=uuid4(),
        filename="sample.pdf",
        page_number=1,
    )

    assert len(pointers) == 1
    assert pointers[0].page == 1
    assert pointers[0].reading_order == 0
    assert pointers[0].bbox == [20.0, 30.0, 120.0, 130.0]
    assert pointers[0].image_ref
    assert pointers[0].block_id == "img_p1_b000"

    document.close()


def test_repeated_image_placements_get_separate_pointers():
    document = pymupdf.open()
    page = document.new_page(width=400, height=400)

    pixmap = pymupdf.Pixmap(
        pymupdf.csRGB,
        pymupdf.IRect(0, 0, 50, 50),
        0,
    )
    pixmap.clear_with(255)

    image_bytes = pixmap.tobytes("png")

    page.insert_image(
        pymupdf.Rect(20, 30, 120, 130),
        stream=image_bytes,
    )
    page.insert_image(
        pymupdf.Rect(200, 200, 300, 300),
        stream=image_bytes,
    )

    pointers = extract_page_image_pointers(
        page=page,
        document_id=uuid4(),
        filename="repeated.pdf",
        page_number=1,
    )

    assert len(pointers) == 2
    assert pointers[0].bbox == [20.0, 30.0, 120.0, 130.0]
    assert pointers[1].bbox == [200.0, 200.0, 300.0, 300.0]
    assert pointers[0].image_ref != pointers[1].image_ref
    assert pointers[0].block_id != pointers[1].block_id

    document.close()
