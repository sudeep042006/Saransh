import time
from uuid import UUID

from backend.schemas.document import StructuredBlock
from backend.services.retrieval.chunking import chunk_blocks

_DOC_UUID_1 = "11111111-1111-1111-1111-111111111111"
_DOC_UUID_2 = "22222222-2222-2222-2222-222222222222"
_DOC_UUID_OCR = "33333333-3333-3333-3333-333333333333"
_DOC_UUID_MIX = "44444444-4444-4444-4444-444444444444"
_DOC_UUID_ROW = "55555555-5555-5555-5555-555555555555"
_DOC_UUID_DUP = "66666666-6666-6666-6666-666666666666"
_DOC_UUID_BIG = "77777777-7777-7777-7777-777777777777"
_DOC_UUID_1K = "88888888-8888-8888-8888-888888888888"
_WS_UUID = "99999999-9999-9999-9999-999999999999"


def _make_pdf_block(
    doc_id: str,
    page: int,
    order: int,
    content: str,
    *,
    block_type: str = "text",
    method: str = "pymupdf",
    confidence: float | None = None,
    bbox: list[float] | None = None,
) -> StructuredBlock:
    return StructuredBlock(
        document_id=doc_id,
        filename=f"{doc_id}.pdf",
        page=page,
        block_id=f"{doc_id}_p{page}_b{order}",
        type=block_type,
        content=content,
        bbox=bbox or [50.0, 50.0 + order * 30.0, 500.0, 75.0 + order * 30.0],
        reading_order=order,
        extraction_method=method,
        confidence=confidence,
    )


def _assert_all_words_preserved(blocks: list[StructuredBlock], chunks) -> None:
    combined_chunks = " ".join(c.content for c in chunks)
    for b in blocks:
        for word in b.content.split():
            assert word in combined_chunks, f"Lost word {word!r} from block {b.block_id}"


def test_normal_pdf_and_section_boundaries():
    blocks = [
        _make_pdf_block(_DOC_UUID_1, 1, 1, "Second paragraph in intro."),
        _make_pdf_block(_DOC_UUID_1, 1, 0, "1. Introduction", block_type="heading"),
        _make_pdf_block(_DOC_UUID_1, 1, 2, "2. Financials", block_type="heading"),
        _make_pdf_block(_DOC_UUID_1, 1, 3, "Revenue reached 1250 crore."),
        _make_pdf_block(_DOC_UUID_1, 2, 0, "Page two must not merge with page one."),
    ]
    chunks = chunk_blocks(blocks)
    assert len(chunks) == 3
    assert chunks[0].section_title == "1. Introduction"
    assert chunks[0].block_ids == [f"{_DOC_UUID_1}_p1_b0", f"{_DOC_UUID_1}_p1_b1"]
    assert chunks[1].section_title == "2. Financials"
    assert chunks[2].page == 2
    assert chunks[0].chunk_id == chunk_blocks(blocks)[0].chunk_id
    UUID(chunks[0].chunk_id)
    _assert_all_words_preserved(blocks, chunks)


def test_ocr_blocks_and_empty_content():
    blocks = [
        _make_pdf_block(_DOC_UUID_OCR, 1, 0, "   ", block_type="failed", method="paddleocr"),
        _make_pdf_block(
            _DOC_UUID_OCR,
            1,
            1,
            "Penalty waiver applies within 15 days.",
            block_type="ocr_text",
            method="paddleocr",
            confidence=0.92,
            bbox=[60.0, 100.0, 480.0, 140.0],
        ),
    ]
    chunks = chunk_blocks(blocks)
    assert len(chunks) == 1
    assert chunks[0].block_ids == [f"{_DOC_UUID_OCR}_p1_b1"]
    assert chunks[0].bbox == [60.0, 100.0, 480.0, 140.0]


def test_mixed_text_and_oversized_table_header_repeat():
    rows = "\n".join(f"| Item {i} | {100 + i} | FY24 |" for i in range(60))
    table_md = f"| Metric | Value | Period |\n| --- | --- | --- |\n{rows}"
    blocks = [
        _make_pdf_block(_DOC_UUID_MIX, 1, 0, "Summary before table."),
        _make_pdf_block(_DOC_UUID_MIX, 1, 1, table_md, block_type="table"),
        _make_pdf_block(_DOC_UUID_MIX, 1, 2, "Summary after table."),
    ]
    chunks = chunk_blocks(blocks, target_tokens=80, overlap_tokens=10)
    table_chunks = [c for c in chunks if c.chunk_type == "table"]
    assert len(table_chunks) > 1
    for tc in table_chunks:
        assert tc.content.startswith("| Metric | Value | Period |\n| --- | --- | --- |")
        assert tc.primary_block_id == f"{_DOC_UUID_MIX}_p1_b1"
    _assert_all_words_preserved(blocks, chunks)


def test_wide_table_column_groups_and_oversized_headers():
    # Wide table with 10 columns + one individually oversized column header
    long_hdr = " ".join(f"hdrword_{i}" for i in range(22))
    headers = ["Entity", long_hdr, *(f"Metric_{c}" for c in range(2, 10))]
    sep = ["---"] * len(headers)
    row1 = ["Acme_Ltd", "1250", *(f"v{c}" for c in range(2, 10))]
    row2 = ["Beta_Inc", "980", *(f"b{c}" for c in range(2, 10))]
    table_md = "\n".join(
        [
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join(sep) + " |",
            "| " + " | ".join(row1) + " |",
            "| " + " | ".join(row2) + " |",
        ]
    )
    blocks = [_make_pdf_block(_DOC_UUID_MIX, 1, 0, table_md, block_type="table")]
    chunks = chunk_blocks(blocks, target_tokens=30, overlap_tokens=5)
    assert len(chunks) > 2
    for c in chunks:
        assert c.token_count <= 30, f"Exceeded target_tokens: {c.token_count}"
        assert c.primary_block_id == f"{_DOC_UUID_MIX}_p1_b0"
    # Row identifiers preserved across table chunks
    table_chunks = [c for c in chunks if "Entity" in c.content]
    assert len(table_chunks) >= 2
    for tc in table_chunks:
        assert ("Acme_Ltd" in tc.content) or ("Beta_Inc" in tc.content)
    _assert_all_words_preserved(blocks, chunks)


def test_impossible_table_target_tokens_raises():
    table_md = "| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |"
    blocks = [_make_pdf_block(_DOC_UUID_ROW, 1, 0, table_md, block_type="table")]
    try:
        chunk_blocks(blocks, target_tokens=5, overlap_tokens=1)
        raise AssertionError("Expected ValueError for impossible table target_tokens=5")
    except ValueError:
        pass


def test_oversized_single_table_row_preserves_columns_and_words():
    long_obligation = " ".join(f"term_{i}" for i in range(90))
    table_md = (
        "| Clause | Obligation | Exception |\n"
        "| --- | --- | --- |\n"
        f"| Clause_4.2 | {long_obligation} | None_unless_waived |"
    )
    blocks = [_make_pdf_block(_DOC_UUID_ROW, 1, 0, table_md, block_type="table")]
    chunks = chunk_blocks(blocks, target_tokens=40, overlap_tokens=5)
    assert len(chunks) >= 3
    for tc in chunks:
        assert tc.content.startswith("| Clause | Obligation | Exception |\n| --- | --- | --- |")
        assert "Clause_4.2" in tc.content
    _assert_all_words_preserved(blocks, chunks)


def test_spreadsheet_blocks_and_db_row_validation():
    blocks = [
        StructuredBlock(
            document_id=_DOC_UUID_1,
            filename="financials.xlsx",
            page=None,
            block_id="s1_b0",
            type="table",
            content="| Entity | Revenue |\n| --- | --- |\n| Acme | 1250 |",
            bbox=None,
            reading_order=0,
            extraction_method="openpyxl",
            sheet_name="FY24",
            row_range=[1, 2],
        ),
        StructuredBlock(
            document_id=_DOC_UUID_1,
            filename="financials.xlsx",
            page=None,
            block_id="s2_b0",
            type="table",
            content="| Entity | Cost |\n| --- | --- |\n| Acme | 900 |",
            bbox=None,
            reading_order=0,
            extraction_method="openpyxl",
            sheet_name="Costs",
            row_range=[1, 2],
        ),
    ]
    chunks = chunk_blocks(blocks)
    assert len(chunks) == 2
    assert chunks[0].sheet_name == "FY24"
    assert chunks[1].sheet_name == "Costs"

    db_row = chunks[0].to_db_row(_WS_UUID)
    assert set(db_row.keys()) == {
        "id", "workspace_id", "document_id", "chunk_index", "section_title",
        "content", "filename", "page", "primary_block_id", "block_ids",
        "bbox", "sheet_name", "row_range",
    }
    assert db_row["row_range"] == [1, 2]
    assert db_row["document_id"] == _DOC_UUID_1

    # Non-UUID workspace_id rejected
    try:
        chunks[0].to_db_row("not-a-uuid")
        raise AssertionError("Expected ValueError for non-UUID workspace_id")
    except ValueError:
        pass


def test_custom_tokenizer_and_multi_doc_isolation():
    class ExactSubwordTokenizer:
        is_exact = True

        def tokenize(self, text: str) -> list[str]:
            out = []
            for word in text.split():
                # Split words > 4 chars into 4-char subwords
                for i in range(0, len(word), 4):
                    out.append(word[i : i + 4])
            return out

        def detokenize(self, tokens: list[str]) -> str:
            return " ".join(tokens)

        def count_tokens(self, text: str) -> int:
            return len(self.tokenize(text))

    blocks = [
        _make_pdf_block(_DOC_UUID_1, 1, 0, "Alpha beta gamma."),
        _make_pdf_block(_DOC_UUID_2, 1, 0, "Delta epsilon zeta."),
    ]
    chunks = chunk_blocks(blocks, target_tokens=10, overlap_tokens=2, tokenizer=ExactSubwordTokenizer())
    assert len(chunks) == 2
    assert chunks[0].document_id == _DOC_UUID_1
    assert chunks[1].document_id == _DOC_UUID_2
    assert chunks[0].token_count_is_exact is True
    assert chunks[0].token_count <= 10


def test_multilingual_text_preservation():
    blocks = [
        _make_pdf_block(
            _DOC_UUID_1,
            1,
            0,
            "सारांश दस्तावेज़ विश्लेषण। Résumé financier: €1,250M — 日本語テスト。",
        ),
    ]
    chunks = chunk_blocks(blocks)
    assert len(chunks) == 1
    assert chunks[0].token_count_is_exact is False
    _assert_all_words_preserved(blocks, chunks)


def test_duplicate_block_id_rejected():
    b1 = _make_pdf_block(_DOC_UUID_DUP, 1, 0, "First")
    b2 = _make_pdf_block(_DOC_UUID_DUP, 1, 0, "Duplicate")
    try:
        chunk_blocks([b1, b2])
        raise AssertionError("Expected ValueError for duplicate block_id")
    except ValueError:
        pass


def test_oversized_text_block_with_overlap():
    words = [f"w{i}" for i in range(900)]
    blocks = [_make_pdf_block(_DOC_UUID_BIG, 1, 0, " ".join(words))]
    chunks = chunk_blocks(blocks, target_tokens=400, overlap_tokens=50)
    assert len(chunks) == 3
    assert chunks[0].token_count == 400
    assert chunks[0].content.split()[-50:] == chunks[1].content.split()[:50]
    _assert_all_words_preserved(blocks, chunks)


def test_1000_page_document_performance():
    blocks = []
    for p in range(1, 1001):
        blocks.append(_make_pdf_block(_DOC_UUID_1K, p, 0, f"Heading Page {p}", block_type="heading"))
        blocks.append(_make_pdf_block(_DOC_UUID_1K, p, 1, " ".join(["clause"] * 120) + f" page_{p}"))
    start = time.perf_counter()
    chunks = chunk_blocks(blocks)
    elapsed = time.perf_counter() - start
    assert len(chunks) == 1000
    assert elapsed < 5.0, f"Too slow: {elapsed:.3f}s"
    return elapsed


if __name__ == "__main__":
    test_normal_pdf_and_section_boundaries()
    test_ocr_blocks_and_empty_content()
    test_mixed_text_and_oversized_table_header_repeat()
    test_wide_table_column_groups_and_oversized_headers()
    test_impossible_table_target_tokens_raises()
    test_oversized_single_table_row_preserves_columns_and_words()
    test_spreadsheet_blocks_and_db_row_validation()
    test_custom_tokenizer_and_multi_doc_isolation()
    test_multilingual_text_preservation()
    test_duplicate_block_id_rejected()
    test_oversized_text_block_with_overlap()
    t_1k = test_1000_page_document_performance()
    print(f"ALL 12 CHUNKING TEST SUITES PASSED (1,000-page doc chunked in {t_1k:.3f}s)")
