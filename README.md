# Saransh

**Saransh** is an AI Document Intelligence platform built to analyze large collections of PDFs, scanned documents, Excel workbooks (`.xlsx`), and `.csv` files—extracting structured facts, detecting contradictions across documents, generating summaries, and answering questions with verifiable source citations.

> **Live Deployment Notice 💸😅:** The current Azure deployment will not work right now—Azure Container Apps have been intentionally suspended because of cloud costs (1,000-page PDF tests aren't cheap on student credits!). You can still run the full stack locally using the commands below.

---

## Why Saransh vs. Generic ChatGPT / Gemini & Traditional RAG

- **Extracts everything first, doesn't guess from top-K fragments:** Generic chat and standard RAG only read a few retrieved chunks, often dropping numbers, table headers, and edge-case clauses. Saransh parses every document into validated `StructuredBlock` records with `page`, `bbox`, `sheet_name`, and `row_range`.
- **Hybrid Retrieval (Semantic + Exact Keyword):** Combines local `BAAI/bge-small-en-v1.5` (384-dim) vector search (`pgvector` HNSW) with PostgreSQL GIN full-text search using Reciprocal Rank Fusion (`RRF`, `k=60`), so both meaning and exact IDs/numbers rank accurately.
- **Cross-Document Contradiction Detection:** Compares extracted claims across files while respecting entity/SKU IDs, reporting periods, units, and context (`2` contradictions caught in [benchmarks/results.json](benchmarks/results.json) vs. `0` in Traditional RAG, with `1.00` vs. `0.80` answer accuracy).
- **Verified Citations:** Every summary claim and Q&A answer is programmatically validated against persisted source records before being shown.

---

## Architecture

- **Frontend (`frontend/`):** React 19 + Vite + Tailwind CSS workspace UI (Auth, Live SSE progress, Documents & PDF/Spreadsheet preview, Insights, Contradictions, Tables, Cited Chat).
- **Backend (`backend/`):** FastAPI (`:8000`) handling Supabase JWT auth, unified ingestion (`PyMuPDF`, `OpenPyXL`, `csv`), token-aware chunking (`BGEWordPieceTokenizer`), local embeddings, hybrid search, and intelligence pipelines.
- **OCR Service (`ocr_service/`):** Isolated FastAPI microservice (`:8001`) running `RapidOCR` + `ONNX Runtime` for scanned and hybrid PDF pages.
- **Database & AI:** Supabase (Auth, Storage, PostgreSQL + `pgvector`) and a quota-aware LLM router (**Azure OpenAI `gpt-4.1-mini` → Gemini → OpenRouter**).
- **Deployment:** Three containerized services on Azure Container Apps (`uaenorth`) with automated GitHub Actions CI/CD.

---

## Where We Still Need Improvements

- **1,000-Row Summary Cap:** `_load_workspace_data` in [summarizer.py](backend/services/intelligence/summarizer.py) needs `.range()` pagination so summaries load all facts when a workspace has `>1,000` evidence records.
- **Faster Large-PDF Ingestion:** Mark Search & Q&A ready immediately after vector indexing (~45–90s) while running fact extraction in the background, pack larger fact batches, and add SHA-256 content-hash caching.
- **Exact Block-Level `bbox` Highlighting:** Match retrieved Q&A chunks back to `extracted_blocks` so PDF citations highlight the exact line/block instead of the chunk's merged union box.
- **Complex Scans & Excel Macros:** Handwritten/low-DPI scans, dense math equations, and Excel VBA macros remain challenging.
- **Idle Cost Reduction:** Set `minReplicas: 0` on `ca-saransh-backend` so Azure scales to zero when idle.

---

## Quick Local Run

```powershell
# 1. OCR Service (:8001)
.\ocr_service\.venv\Scripts\uvicorn.exe ocr_service.app:app --host 0.0.0.0 --port 8001

# 2. Backend API (:8000)
.\backend\.venv\Scripts\uvicorn.exe backend.main:app --host 0.0.0.0 --port 8000 --reload

# 3. Frontend (:5173)
cd frontend && npm run dev
```

For full endpoint and schema details, see [docs/API_CONTRACT.md](docs/API_CONTRACT.md) and [docs/CONTRACTS.md](docs/CONTRACTS.md).
