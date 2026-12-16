# Technical Requirements Document (TRD) — Saransh

## 1. System Architecture
Saransh is composed of **exactly three application components** (no additional microservices):
1. **Frontend (`frontend/`):** React + Vite (JavaScript), Tailwind CSS, Lucide React, React PDF. Handles auth, uploads, SSE progress, summaries, Q&A, and bounding-box citation highlighting.
2. **Main Backend (`backend/`):** Python 3.11 + FastAPI. Handles orchestration, native/spreadsheet extraction, storage, Qdrant indexing, hybrid retrieval, fact extraction, contradiction detection, summarization, LLM routing, and deadline enforcement.
3. **OCR Service (`ocr_service/`):** Independent FastAPI service running **PaddleOCR** to isolate CPU/memory-heavy OCR workloads.

## 2. Technology Stack
| Layer | Technology |
|---|---|
| Frontend | React + Vite (JS), Tailwind CSS, Lucide React, React PDF |
| Backend | Python 3.11, FastAPI, `httpx`, `asyncio`, `ProcessPoolExecutor` |
| Auth / DB / Storage | Supabase Auth, Supabase PostgreSQL, Supabase Storage |
| Document Parsing | PyMuPDF (`fitz`), OpenPyXL, `csv` |
| OCR | PaddleOCR (in `ocr_service/`) |
| Embeddings & Search | FastEmbed (`BGE-small` dense, `BM25` sparse), Qdrant, RRF, MiniLM cross-encoder |
| LLM Providers | Primary provider first (e.g., Gemini); Groq / OpenRouter fallback after core works |
| Progress Streaming | Server-Sent Events (SSE) |
| Deployment | Docker, Vercel/Cloudflare Pages, HF Spaces/Render |

## 3. Document Processing Engine (Stages A–F)
- **Stage A — Triage (`PyMuPDF`):** Page-level classification into `native`, `scanned`, or `hybrid`.
- **Stage B — Native Extraction (Queue A):** Extract text, structured tables, headings, units, numerical values, reading order, and bounding boxes.
- **Stage C — Image Pointer Extraction:** Emit logical pointers (`document_id`, `page`, `block_id`, `bbox`, `reading_order`, image ref) for scanned/image regions so native extraction never blocks on OCR.
- **Stage D — OCR Processing (Queue B):** Async HTTP calls (`httpx`) to `ocr_service/`. Returns text, `pointer_id`, mapped PDF-page coordinates, confidence (or `null`), and status. Never fabricate confidence or silently drop failures.
- **Stage E — Aggregation:** Merge native, table, and OCR blocks into original reading order; deduplicate; explicitly track failed/incomplete regions.
- **Stage F — Spreadsheet Processing:** Convert `.xlsx` and `.csv` into structured table blocks with `sheet_name`, `row_range`, headers, units, and values.

## 4. Shared Extraction Contract
All blocks passed between the Extraction Engine and Intelligence Engine follow this structure:
```json
{
  "document_id": "doc_001",
  "filename": "annual_report.pdf",
  "page": 12,
  "block_id": "block_004",
  "type": "table",
  "content": "Revenue: INR 1250 crore",
  "bbox": [50, 120, 450, 300],
  "reading_order": 4,
  "extraction_method": "pymupdf",
  "confidence": null,
  "sheet_name": null,
  "row_range": null
}
```
**Contract Rules:**
- PDF `page` is 1-based.
- `block_id` is stable and unique per document.
- `bbox` uses original PDF page coordinates; OCR coordinates must map back to original page coordinates.
- Missing values are explicitly `null`.
- Exact schemas must be documented in `CONTRACTS.md` before independent implementation.

## 5. Document Intelligence Engine
### Path A — Hybrid Retrieval (Q&A)
1. Section-aware and table-aware chunking preserving source metadata.
2. Generate `BGE-small` dense embeddings and `BM25` sparse vectors via FastEmbed.
3. Upsert into Qdrant with workspace & document metadata filters.
4. Query Qdrant (dense + sparse) restricted to authorized workspace documents.
5. Fuse results via **Reciprocal Rank Fusion (RRF)**.
6. Optionally rerank top candidates with **MiniLM cross-encoder**.
7. Pass ranked evidence to LLM and validate citations.

### Path B — Comprehensive Evidence Extraction & Summarization
1. Batch-process all extracted blocks to extract structured facts (`entity`, `metric`, `value`, `unit`, `date`, `reporting_period`, `obligation`, `condition`, `exception`, `source_ref`).
2. Persist facts in the **PostgreSQL evidence ledger**.
3. Run **Contradiction Detection** across related facts, comparing entity, metric, period, units, conditions, revision, and context; classify into *potential contradiction*, *legitimate difference*, or *unresolved conflict*.
4. Generate collection-wide summaries via **hierarchical Map-Reduce** over the evidence ledger and supporting blocks.

## 6. Concurrency & Shared Response Deadline
- **Ingestion:** Implement sequential pipeline first; then add bounded parallelism—`ProcessPoolExecutor` for CPU-bound Queue A, `asyncio` + `httpx` for network-bound Queue B—preserving deterministic source references. No Redis or Celery.
- **Query Deadline:** Enforce a shared `asyncio` deadline across retrieval, reranking, evidence selection, LLM generation, and citation validation. Return explicitly marked partial results or timeout status on expiry. Measure ingestion time separately from Q&A latency.

## 7. Data Stores & Security
- **Supabase PostgreSQL:** Workspaces, document metadata, processing jobs, extracted blocks, structured facts, contradiction records, generated summaries.
- **Supabase Storage:** Original uploaded files.
- **Qdrant:** Vector embeddings + source-aware chunk payloads.
- **Security:** Enforce user/workspace isolation on all DB, Storage, and Qdrant operations. Never expose Supabase service-role keys to the frontend or hardcode credentials.

## 8. Developer Ownership & Milestones
- **Himanshu:** `services/ingestion/`, `services/extraction/`, `services/ocr/`, `services/processing/pipeline.py`, `services/processing/aggregator.py`, `workers/pool_executor.py`, `schemas/pointer.py`, `ocr_service/`, `tests/test_triage_and_pointers.py`.
- **Sudeep:** `backend/main.py`, `backend/config.py`, `routes/`, `auth/`, `services/processing/deadline.py`, `services/retrieval/`, `services/intelligence/`, `providers/`, `database/`, `schemas/document.py`, `schemas/evidence.py`, `frontend/`, `benchmarks/`, `tests/test_contradiction_diff.py`, root deployment configs.

**Milestones:**
- **M1:** Native PDF extraction produces valid structured blocks.
- **M2:** OCR & table extraction integrate with aggregation.
- **M3:** Extracted blocks stored, indexed, and searchable.
- **M4:** Summaries & answers include valid source citations.
- **M5:** Facts, exceptions, and contradictions preserved.
- **M6:** Parallel execution improves ingestion performance.
- **M7:** Frontend & deployed services integrated end-to-end.
- **M8:** 1,000+ page evaluation & baseline RAG comparison.

