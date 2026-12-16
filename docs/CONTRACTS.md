# Saransh Shared Extraction Contract — v1

This document defines the canonical **v1** interface between the **Extraction & Processing Engine** (Himanshu) and the **Intelligence & Integration Engine** (Sudeep).

Canonical Pydantic v2 implementation: [`backend/schemas/document.py`](../backend/schemas/document.py) (`StructuredBlock` and `validate_unique_block_ids`).

---

## 1. Schema (`StructuredBlock`)

| Field | Type | Required | Description |
|---|---|---|---|
| `document_id` | `string` | Yes | Unique document identifier (non-empty). |
| `filename` | `string` | Yes | Original uploaded filename (non-empty). |
| `page` | `integer \| null` | Conditional | **1-based** PDF page number (`>= 1`). Must be `null` for spreadsheets. |
| `block_id` | `string` | Yes | Stable block ID, **unique within `document_id`**, preserved across all downstream stages. |
| `type` | `enum` | Yes | One of: `"text"`, `"heading"`, `"table"`, `"ocr_text"`, `"list"`, `"failed"`. |
| `content` | `string` | Yes | Extracted text; **Markdown table** when `type == "table"`. |
| `bbox` | `[float, float, float, float] \| null` | Conditional | `[x0, y0, x1, y1]` in PDF points, **top-left origin**. `null` when unavailable (e.g., spreadsheets or failed regions). |
| `reading_order` | `integer` | Yes | **0-based** reading order within each page or sheet (`>= 0`). |
| `extraction_method` | `enum` | Yes | One of: `"pymupdf"`, `"paddleocr"`, `"openpyxl"`, `"csv"`. |
| `confidence` | `float \| null` | No | Confidence score in `[0.0, 1.0]` when provided by the engine; `null` when unavailable. |
| `sheet_name` | `string \| null` | Conditional | Non-empty sheet name for spreadsheets (`openpyxl`, `csv`); `null` for PDFs. |
| `row_range` | `string \| null` | Conditional | Non-empty row range (e.g., `"1-25"`) for spreadsheets; `null` for PDFs. |

Extra/unknown fields are forbidden (`extra="forbid"`).

---

## 2. Validation Rules

1. **1-Based Page Numbers:** `page >= 1` for all PDF/OCR blocks (`pymupdf`, `paddleocr`).
2. **0-Based Reading Order:** `reading_order >= 0` within each page (PDF) or sheet (spreadsheet).
3. **Bounding Boxes (`bbox`):**
   - Units: **PDF points** (`1 pt = 1/72 inch`) with a **top-left origin**.
   - Format: `[x0, y0, x1, y1]` with finite, non-negative coordinates satisfying `x1 >= x0` and `y1 >= y0`.
   - OCR coordinates must be mapped back to original PDF page coordinates before emitting a `StructuredBlock`.
4. **Confidence:** Must be in `[0.0, 1.0]` when available. Never fabricate confidence scores—use `null` when the extractor does not report one.
5. **Unavailable Metadata:** Always represent missing/inapplicable metadata explicitly as `null`.
6. **Tables as Markdown:** Any block with `type == "table"` must format `content` as a Markdown table (containing `|` delimiters and a `---` header separator row).
7. **Spreadsheets (`openpyxl`, `csv`):** Must set `page: null`, `bbox: null`, and provide non-empty `sheet_name` and `row_range`.
8. **Unique & Preserved Block IDs:** `block_id` must be unique per `document_id` (enforced via `validate_unique_block_ids`) and preserved intact through chunking, Qdrant payloads, PostgreSQL evidence records, and citations.

---

## 3. Example JSON Payloads

### A. Native PDF Text (`pymupdf`)
```json
{
  "document_id": "doc_001",
  "filename": "annual_report_2024.pdf",
  "page": 12,
  "block_id": "doc_001_p12_b000",
  "type": "text",
  "content": "Consolidated revenue grew 14% year-over-year, subject to regulatory approval in Clause 4.2.",
  "bbox": [54.0, 110.5, 540.0, 148.2],
  "reading_order": 0,
  "extraction_method": "pymupdf",
  "confidence": null,
  "sheet_name": null,
  "row_range": null
}
```

### B. OCR Text (`paddleocr`)
```json
{
  "document_id": "doc_002",
  "filename": "scanned_addendum.pdf",
  "page": 3,
  "block_id": "doc_002_p3_b001",
  "type": "ocr_text",
  "content": "Penalty waiver applies only if notice is filed within 15 business days.",
  "bbox": [62.0, 220.0, 512.5, 258.0],
  "reading_order": 1,
  "extraction_method": "paddleocr",
  "confidence": 0.94,
  "sheet_name": null,
  "row_range": null
}
```

### C. PDF Table (`pymupdf`)
```json
{
  "document_id": "doc_001",
  "filename": "annual_report_2024.pdf",
  "page": 12,
  "block_id": "doc_001_p12_b002",
  "type": "table",
  "content": "| Metric | FY2023 | FY2024 |\n| --- | --- | --- |\n| Revenue (INR Cr) | 1,096 | 1,250 |\n| EBITDA (INR Cr) | 210 | 265 |",
  "bbox": [50.0, 180.0, 520.0, 310.0],
  "reading_order": 2,
  "extraction_method": "pymupdf",
  "confidence": null,
  "sheet_name": null,
  "row_range": null
}
```

### D. Spreadsheet (`openpyxl` / `csv`)
```json
{
  "document_id": "doc_003",
  "filename": "disclosures_fy24.xlsx",
  "page": null,
  "block_id": "doc_003_s1_b000",
  "type": "table",
  "content": "| Entity | Period | Revenue (INR Cr) | Exception |\n| --- | --- | --- | --- |\n| Acme Ltd | FY2024 | 1250 | Excludes subsidiary B |",
  "bbox": null,
  "reading_order": 0,
  "extraction_method": "openpyxl",
  "confidence": null,
  "sheet_name": "FY24_Summary",
  "row_range": "1-2"
}
```

