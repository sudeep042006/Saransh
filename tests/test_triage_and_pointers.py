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


def test_explicit_chapter_heading_is_detected(tmp_path):
    from backend.services.extraction.text_tables import extract_pdf_blocks

    pdf_path = tmp_path / "chapter_heading.pdf"

    doc = pymupdf.open()
    page = doc.new_page()

    page.insert_text(
        (72, 72),
        "CHAPTER 1: INTRODUCTION",
        fontsize=11,
    )
    page.insert_text(
        (72, 130),
        "This is the introductory paragraph of the chapter.",
        fontsize=10,
    )

    doc.save(pdf_path)
    doc.close()

    blocks = extract_pdf_blocks(pdf_path, "11111111-1111-1111-1111-111111111111")

    heading = next(
        block for block in blocks
        if "CHAPTER 1" in block.content
    )

    assert heading.type == "heading"
    assert heading.content == "CHAPTER 1: INTRODUCTION"


def test_large_font_heading_is_detected(tmp_path):
    from backend.services.extraction.text_tables import extract_pdf_blocks

    pdf_path = tmp_path / "large_heading.pdf"

    doc = pymupdf.open()
    page = doc.new_page()

    page.insert_text(
        (72, 72),
        "Quarterly Performance Overview",
        fontsize=20,
    )

    page.insert_text((72, 130), "First body paragraph.", fontsize=10)
    page.insert_text((72, 150), "Second body paragraph.", fontsize=10)
    page.insert_text((72, 170), "Third body paragraph.", fontsize=10)

    doc.save(pdf_path)
    doc.close()

    blocks = extract_pdf_blocks(pdf_path, "11111111-1111-1111-1111-111111111111")

    heading = next(
        block for block in blocks
        if "Quarterly Performance Overview" in block.content
    )

    assert heading.type == "heading"


def test_bold_body_text_is_not_automatically_heading(tmp_path):
    from backend.services.extraction.text_tables import extract_pdf_blocks

    pdf_path = tmp_path / "bold_body.pdf"

    doc = pymupdf.open()
    page = doc.new_page()

    page.insert_text(
        (72, 72),
        "Important financial information",
        fontname="hebo",
        fontsize=10,
    )

    page.insert_text((72, 130), "Normal body paragraph one.", fontsize=10)
    page.insert_text((72, 150), "Normal body paragraph two.", fontsize=10)
    page.insert_text((72, 170), "Normal body paragraph three.", fontsize=10)

    doc.save(pdf_path)
    doc.close()

    blocks = extract_pdf_blocks(pdf_path, "11111111-1111-1111-1111-111111111111")

    bold_block = next(
        block for block in blocks
        if "Important financial information" in block.content
    )

    assert bold_block.type == "text"


def test_long_chapter_paragraph_is_not_heading(tmp_path):
    from backend.services.extraction.text_tables import extract_pdf_blocks

    pdf_path = tmp_path / "long_chapter_paragraph.pdf"

    long_content = (
        "CHAPTER 5: DATA ANALYSIS AND INTERPRETATION. "
        "This section examines the financial performance of the company "
        "using multiple ratios, historical statements, comparative figures, "
        "and supporting observations. The analysis also discusses the "
        "limitations of the available information and explains the "
        "interpretation of the results in detail."
    )

    doc = pymupdf.open()
    page = doc.new_page()

    page.insert_textbox(
        pymupdf.Rect(72, 72, 520, 250),
        long_content,
        fontsize=10,
    )

    doc.save(pdf_path)
    doc.close()

    blocks = extract_pdf_blocks(pdf_path, "11111111-1111-1111-1111-111111111111")

    chapter_block = next(
        block for block in blocks
        if "CHAPTER 5" in block.content
    )

    assert chapter_block.type == "text"
    normalised_content = " ".join(chapter_block.content.split())
    assert "financial performance of the company" in normalised_content


def test_heading_classification_preserves_original_content(tmp_path):
    from backend.services.extraction.text_tables import extract_pdf_blocks

    pdf_path = tmp_path / "preserve_heading.pdf"

    original_heading = "REFERENCES"

    doc = pymupdf.open()
    page = doc.new_page()

    page.insert_text(
        (72, 72),
        original_heading,
        fontsize=12,
    )

    doc.save(pdf_path)
    doc.close()

    blocks = extract_pdf_blocks(pdf_path, "11111111-1111-1111-1111-111111111111")

    heading = next(
        block for block in blocks
        if original_heading in block.content
    )

    assert heading.type == "heading"
    assert heading.content == original_heading


from types import SimpleNamespace


def test_failed_table_extraction_is_preserved_as_failed_block():
    from backend.services.extraction.text_tables import extract_page_blocks

    class BrokenTable:
        bbox = (72, 100, 400, 250)

        def extract(self):
            raise RuntimeError("Simulated table extraction failure")

    class FakePage:
        def find_tables(self):
            return SimpleNamespace(
                tables=[BrokenTable()]
            )

        def get_text(self, mode, sort=False):
            return {"blocks": []}

    blocks = extract_page_blocks(
        page=FakePage(),
        document_id="11111111-1111-1111-1111-111111111111",
        filename="test.pdf",
        page_number=1,
    )

    assert len(blocks) == 1

    failed_block = blocks[0]

    assert failed_block.type == "failed"
    assert failed_block.page == 1
    assert failed_block.bbox == [72.0, 100.0, 400.0, 250.0]
    assert failed_block.reading_order == 0
    assert "Simulated table extraction failure" in failed_block.content


def test_table_detection_failure_does_not_discard_native_text(tmp_path):
    from unittest.mock import patch

    from backend.services.extraction import text_tables

    document_id = "11111111-1111-1111-1111-111111111111"
    pdf_path = tmp_path / "table_failure.pdf"

    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "This is important native PDF content."
    )
    doc.save(pdf_path)
    doc.close()

    with patch.object(
        text_tables,
        "_get_page_tables",
        side_effect=RuntimeError("Table detection failed"),
    ):
        blocks = text_tables.extract_pdf_blocks(
            pdf_path,
            document_id,
        )

    assert any(
        block.type == "text"
        and "important native PDF content" in block.content
        for block in blocks
    )

    assert any(
        block.type == "failed"
        and "Table detection failed" in block.content
        for block in blocks
    )


def test_empty_page_returns_no_content_blocks(tmp_path):
    from backend.services.extraction.text_tables import extract_pdf_blocks

    document_id = "11111111-1111-1111-1111-111111111111"
    pdf_path = tmp_path / "empty.pdf"

    doc = pymupdf.open()
    doc.new_page()
    doc.save(pdf_path)
    doc.close()

    blocks = extract_pdf_blocks(
        pdf_path,
        document_id,
    )

    assert blocks == []