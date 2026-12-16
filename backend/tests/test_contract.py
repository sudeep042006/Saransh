from uuid import UUID

from pydantic import ValidationError

from backend.schemas.document import StructuredBlock, validate_unique_block_ids

_DOC_1 = "11111111-1111-1111-1111-111111111111"
_DOC_2 = "22222222-2222-2222-2222-222222222222"
_DOC_3 = "33333333-3333-3333-3333-333333333333"


def _expect_validation_error(fn, label: str) -> None:
    try:
        fn()
    except (ValidationError, ValueError):
        return
    raise AssertionError(f"Expected validation failure for: {label}")


def test_valid_contract_payloads_and_serialization():
    b_native = StructuredBlock(
        document_id=_DOC_1,
        filename="annual_report.pdf",
        page=12,
        block_id="b1",
        type="text",
        content="Revenue grew 14%.",
        bbox=[54.0, 110.5, 540.0, 148.2],
        reading_order=0,
        extraction_method="pymupdf",
        confidence=None,
    )
    assert isinstance(b_native.document_id, UUID)
    dumped = b_native.model_dump()
    assert dumped["document_id"] == _DOC_1 and isinstance(dumped["document_id"], str)

    b_ocr = StructuredBlock(
        document_id=_DOC_2,
        filename="scan.pdf",
        page=1,
        block_id="b1",
        type="ocr_text",
        content="Waiver clause.",
        bbox=[10.0, 20.0, 200.0, 50.0],
        reading_order=0,
        extraction_method="paddleocr",
        confidence=0.94,
    )

    b_rapid = StructuredBlock(
        document_id=_DOC_2,
        filename="scan.pdf",
        page=2,
        block_id="b2",
        type="ocr_text",
        content="RapidOCR extracted clause.",
        bbox=[12.0, 22.0, 210.0, 52.0],
        reading_order=0,
        extraction_method="rapidocr",
        confidence=0.91,
    )

    b_table = StructuredBlock(
        document_id=_DOC_1,
        filename="annual_report.pdf",
        page=12,
        block_id="b2",
        type="table",
        content="| Metric | Value |\n| --- | --- |\n| Revenue | 1250 |",
        bbox=[50.0, 180.0, 520.0, 310.0],
        reading_order=1,
        extraction_method="pymupdf",
    )

    b_sheet = StructuredBlock(
        document_id=_DOC_3,
        filename="data.xlsx",
        page=None,
        block_id="b1",
        type="table",
        content="| Col | Val |\n| --- | --- |\n| A | 1 |",
        bbox=None,
        reading_order=0,
        extraction_method="openpyxl",
        sheet_name="Summary",
        row_range=[1, 2],
    )
    assert b_sheet.row_range == [1, 2]

    # Single-row spreadsheet range [5, 5] (ascending or equal)
    b_sheet_single = StructuredBlock(
        document_id=_DOC_3,
        filename="data.csv",
        page=None,
        block_id="b2",
        type="table",
        content="| Col | Val |\n| --- | --- |\n| B | 2 |",
        bbox=None,
        reading_order=1,
        extraction_method="csv",
        sheet_name="Sheet1",
        row_range=[5, 5],
    )
    assert b_sheet_single.row_range == [5, 5]

    validate_unique_block_ids([b_native, b_ocr, b_rapid, b_table, b_sheet, b_sheet_single])


def test_contract_negative_cases():
    _expect_validation_error(
        lambda: StructuredBlock(
            document_id="not-a-uuid",
            filename="f.pdf",
            page=1,
            block_id="b",
            type="text",
            content="x",
            reading_order=0,
            extraction_method="pymupdf",
        ),
        "non-UUID document_id",
    )
    _expect_validation_error(
        lambda: StructuredBlock(
            document_id=_DOC_1,
            filename="s.xlsx",
            page=None,
            block_id="b",
            type="ocr_text",
            content="OCR missing page",
            reading_order=0,
            extraction_method="rapidocr",
        ),
        "rapidocr missing page",
    )
    _expect_validation_error(
        lambda: StructuredBlock(
            document_id=_DOC_1,
            filename="s.xlsx",
            page=None,
            block_id="b",
            type="table",
            content="| A |\n| --- |\n| 1 |",
            reading_order=0,
            extraction_method="openpyxl",
            sheet_name="S1",
            row_range="1-2",
        ),
        "string row_range",
    )
    _expect_validation_error(
        lambda: StructuredBlock(
            document_id=_DOC_1,
            filename="s.xlsx",
            page=None,
            block_id="b",
            type="ocr_text",
            content="OCR missing page",
            reading_order=0,
            extraction_method="rapidocr",
        ),
        "rapidocr missing page",
    )
    _expect_validation_error(
        lambda: StructuredBlock(
            document_id=_DOC_1,
            filename="s.xlsx",
            page=None,
            block_id="b",
            type="table",
            content="| A |\n| --- |\n| 1 |",
            reading_order=0,
            extraction_method="openpyxl",
            sheet_name="S1",
            row_range=[5, 2],
        ),
        "descending row_range",
    )
    _expect_validation_error(
        lambda: StructuredBlock(
            document_id=_DOC_1,
            filename="s.xlsx",
            page=None,
            block_id="b",
            type="ocr_text",
            content="OCR missing page",
            reading_order=0,
            extraction_method="rapidocr",
        ),
        "rapidocr missing page",
    )
    _expect_validation_error(
        lambda: StructuredBlock(
            document_id=_DOC_1,
            filename="s.xlsx",
            page=None,
            block_id="b",
            type="table",
            content="| A |\n| --- |\n| 1 |",
            reading_order=0,
            extraction_method="openpyxl",
            sheet_name="S1",
            row_range=[0, 2],
        ),
        "non-positive row_range",
    )
    _expect_validation_error(
        lambda: StructuredBlock(
            document_id=_DOC_1,
            filename="s.xlsx",
            page=None,
            block_id="b",
            type="ocr_text",
            content="OCR missing page",
            reading_order=0,
            extraction_method="rapidocr",
        ),
        "rapidocr missing page",
    )
    _expect_validation_error(
        lambda: StructuredBlock(
            document_id=_DOC_1,
            filename="s.xlsx",
            page=None,
            block_id="b",
            type="table",
            content="| A |\n| --- |\n| 1 |",
            reading_order=0,
            extraction_method="openpyxl",
            sheet_name="S1",
            row_range=[1],
        ),
        "single-element row_range",
    )


if __name__ == "__main__":
    test_valid_contract_payloads_and_serialization()
    test_contract_negative_cases()
    print("ALL CONTRACT V1 TESTS PASSED")

