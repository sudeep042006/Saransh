from io import BytesIO

import pymupdf
import pytest
from PIL import Image

from backend.services.ingestion.triage_router import (
    PDFTriageError,
    classify_pdf,
)


def create_test_image() -> bytes:
    image = Image.new("RGB", (400, 500), "white")
    buffer = BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_native_pdf_page(tmp_path):
    pdf_path = tmp_path / "native.pdf"

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "This is a digitally generated document page."
    )
    doc.save(pdf_path)
    doc.close()

    results = classify_pdf(pdf_path)

    assert len(results) == 1
    assert results[0].classification == "native"
    assert results[0].status == "classified"
    assert results[0].requires_ocr is False
    assert results[0].page_number == 1


def test_scanned_pdf_page(tmp_path):
    pdf_path = tmp_path / "scanned.pdf"

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_image(page.rect, stream=create_test_image())
    doc.save(pdf_path)
    doc.close()

    results = classify_pdf(pdf_path)

    assert results[0].classification == "scanned"
    assert results[0].requires_ocr is True
    assert results[0].image_coverage >= 0.20


def test_hybrid_pdf_page(tmp_path):
    pdf_path = tmp_path / "hybrid.pdf"

    doc = pymupdf.open()
    page = doc.new_page()

    page.insert_image(
        pymupdf.Rect(100, 150, 400, 500),
        stream=create_test_image(),
    )
    page.insert_text(
        (72, 100),
        "This page contains both digital text and an embedded image."
    )

    doc.save(pdf_path)
    doc.close()

    results = classify_pdf(pdf_path)

    assert results[0].classification == "hybrid"
    assert results[0].requires_ocr is True
    assert results[0].status == "classified"


def test_blank_pdf_page(tmp_path):
    pdf_path = tmp_path / "blank.pdf"

    doc = pymupdf.open()
    doc.new_page()
    doc.save(pdf_path)
    doc.close()

    results = classify_pdf(pdf_path)

    assert results[0].classification is None
    assert results[0].status == "blank"
    assert results[0].requires_ocr is False


def test_ambiguous_page_requires_review(tmp_path):
    pdf_path = tmp_path / "review.pdf"

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Hi")
    page.draw_line((100, 100), (200, 200))

    doc.save(pdf_path)
    doc.close()

    results = classify_pdf(pdf_path)

    assert results[0].classification is None
    assert results[0].status == "review"
    assert results[0].requires_review is True


def test_page_numbers_are_one_based(tmp_path):
    pdf_path = tmp_path / "multipage.pdf"

    doc = pymupdf.open()

    for index in range(3):
        page = doc.new_page()
        page.insert_text(
            (72, 72),
            f"This is digital text on page number {index + 1}."
        )

    doc.save(pdf_path)
    doc.close()

    results = classify_pdf(pdf_path)

    assert [result.page_number for result in results] == [1, 2, 3]


def test_invalid_pdf_path_raises_error(tmp_path):
    missing_path = tmp_path / "does_not_exist.pdf"

    with pytest.raises(PDFTriageError):
        classify_pdf(missing_path)


def test_overlapping_images_are_not_double_counted(tmp_path):
    pdf_path = tmp_path / "overlapping_images.pdf"

    doc = pymupdf.open()
    page = doc.new_page()

    image_bytes = create_test_image()

    # Two 200 x 200 images overlap by 100 x 100.
    page.insert_image(
        pymupdf.Rect(50, 50, 250, 250),
        stream=image_bytes,
        keep_proportion=False,
    )
    page.insert_image(
        pymupdf.Rect(150, 150, 350, 350),
        stream=image_bytes,
        keep_proportion=False,
    )

    page_area = page.rect.width * page.rect.height
    expected_union_area = (200 * 200) + (200 * 200) - (100 * 100)
    expected_coverage = expected_union_area / page_area

    doc.save(pdf_path)
    doc.close()

    results = classify_pdf(pdf_path)
    result = results[0]

    assert result.image_count == 2
    assert result.image_coverage == pytest.approx(
        expected_coverage,
        abs=0.0001,
    )
    assert result.status == "review"


def test_password_protected_pdf_raises_error(tmp_path):
    pdf_path = tmp_path / "protected.pdf"

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), "Confidential document content.")

    doc.save(
        pdf_path,
        encryption=pymupdf.PDF_ENCRYPT_AES_256,
        owner_pw="owner-secret",
        user_pw="user-secret",
    )
    doc.close()

    with pytest.raises(PDFTriageError, match="password-protected"):
        classify_pdf(pdf_path)
