# Saransh

**Source-Backed AI Document Intelligence for PDFs, Scanned Files, and Spreadsheets**

Saransh transforms large multi-format document collections—native PDFs, scanned/hybrid PDFs, Excel workbooks (`.xlsx`), and `.csv` files—into deterministic `StructuredBlock` records, hybrid-indexed chunks, an evidence ledger, cross-document contradiction checks, relationship-aware summaries, and cited Q&A.

---

## Why Saransh vs. Generic ChatGPT / Gemini & Traditional RAG

Generic LLM chat interfaces and standard top-K RAG pipelines retrieve a handful of text fragments and generate fluent answers, which breaks down on legal, financial, and audit workloads:

| Capability | Generic GPT / Gemini Chat | Traditional Top-K RAG | **Saransh** |
|---|---|---|---|
| **Multi-Format Extraction** | Single-pass file parsing; scanned PDFs & spreadsheets lose structure | Flat text chunking; table headers & row ranges detach | **Page-level PDF triage** (`PyMuPDF` + isolated `RapidOCR`) & native `.xlsx`/`.csv` Markdown tables |
| **Retrieval** | Context-window stuffing or opaque vector lookup | Dense vector similarity only (misses exact IDs/codes) | **Hybrid `pgvector` HNSW + GIN full-text** fused with **Reciprocal Rank Fusion (RRF, `k=60`)** |
| **Contradiction Detection** | Misses conflicts across large multi-file sets | `0` detected in benchmark | **Context-aware contradiction engine** comparing entity/SKU, period, unit, and scope |
| **Citation Grounding** | Often unverified or page-approximate | File/chunk level only | **Programmatically validated citations** mapped to `document_id`, `page`, `bbox`, `sheet_name`, & `row_range` |
| **Measured Benchmark** ([results.json](benchmarks/results.json)) | — | `0.80` answer accuracy, `0` contradictions | **`1.00` answer accuracy**, **`2` contradictions detected** |

> **Honest Trade-Off:** Comprehensive extraction and fact-ledger generation require more upfront ingestion time (`20.3s` vs. `1.0s` in the benchmark) and `8` ingestion LLM calls (vs. `0` for Traditional RAG).

---

## System Architecture

Saransh runs as **three containerized services** deployed on **Azure Container Apps** (`uaenorth`) backed by **Supabase** (Auth, PostgreSQL + `pgvector`, Storage) and an **LLM Router** (**Azure OpenAI `gpt-4.1-mini` → Gemini → OpenRouter**):

```mermaid
flowchart LR
    User["User (Browser)"] --> FE["Frontend (React 19 + Vite)"]
    FE -->|REST + SSE + JWT| BE["Backend API (FastAPI :8000)"]
    FE -->|Auth| SBAuth["Supabase Auth (JWT / JWKS)"]

    BE -->|Verify JWT & RLS| SBAuth
    BE -->|Files| SBStore["Supabase Storage"]
    BE -->|".pdf"| Triage["Page Triage & PyMuPDF"]
    BE -->|".xlsx / .csv"| Sheet["OpenPyXL & CSV Parser"]
    Triage -->|"Scanned / Hybrid PNG"| OCR["OCR Service (FastAPI + RapidOCR :8001)"]

    Triage --> Agg["Block Aggregator (StructuredBlock[])"]
    OCR --> Agg
    Sheet --> Agg

    Agg -->|BGE-small-en-v1.5 (384d)| DB["Supabase PostgreSQL (pgvector HNSW + GIN + Ledger)"]
    Agg -->|Quota-Aware Router| LLM["Azure OpenAI gpt-4.1-mini → Gemini → OpenRouter"]
    LLM --> DB
```

### Core Pipeline
1. **Unified Ingestion (`process_document`):** PDFs undergo page-level triage (`native`, `scanned`, `hybrid`, `blank`, `review`, `failed`); `.xlsx` and `.csv` preserve sheet names, formulas, dates, leading zeros, and 1-based `row_range`.
2. **Token-Exact Chunking & Local Embeddings:** Chunks are sized using `BGEWordPieceTokenizer` (512-token limit) and embedded locally via **`BAAI/bge-small-en-v1.5`** (384-dim, FastEmbed/ONNX, offline-cached).
3. **Resilient Vector Persistence:** Adaptive batch splitting and exponential backoff handle PostgreSQL statement timeouts (`57014`) with idempotent `ON CONFLICT` upserts.
4. **Intelligence & Grounded Q&A:** Extracts structured `EvidenceFact` records, detects context-aware contradictions, builds relationship-aware summaries, and validates every claim's `citation_id` against persisted sources.

---

## Tech Stack

| Layer | Technologies |
|---|---|
| **Frontend** | React `^19.3`, Vite `^8.4`, Tailwind CSS `^4.3`, React Router `^7`, React PDF `^11.1`, Lucide React |
| **Backend** | Python `3.11`, FastAPI, Uvicorn, Pydantic v2, PyMuPDF `2.2`, OpenPyXL `3.1.5` |
| **OCR Service** | Isolated FastAPI service (`:8001`) with `RapidOCR 3.10.1` + `ONNX Runtime 1.32.0` |
| **Embeddings & Search** | `FastEmbed` (`BAAI/bge-small-en-v1.5`), PostgreSQL `pgvector` HNSW + GIN full-text RRF |
| **LLM Providers** | Azure OpenAI (`gpt-4.1-mini`, primary), Gemini (`gemini-3.5-flash-lite`), OpenRouter (`openrouter/free`) |
| **Infra & CI/CD** | Supabase, Docker, Azure Container Apps, GitHub Actions (OIDC, lint/build/test gates, rollback) |

---

## Key Backend Endpoints

Full contract: [docs/API_CONTRACT.md](docs/API_CONTRACT.md) · Block schema: [docs/CONTRACTS.md](docs/CONTRACTS.md)

- `POST /auth/register`, `POST /auth/login`, `GET /auth/me`
- `POST /workspaces`, `GET /workspaces`, `GET /workspaces/{id}`, `DELETE /workspaces/{id}`
- `POST /workspaces/{id}/documents`, `GET /workspaces/{id}/documents`, `GET /workspaces/{id}/documents/{doc_id}/preview`, `POST /workspaces/{id}/documents/process`
- `GET /workspaces/{id}/progress`, `GET /workspaces/{id}/progress/stream` (SSE)
- `POST /workspaces/{id}/search`, `POST /workspaces/{id}/qa`
- `POST /workspaces/{id}/summary`, `GET /workspaces/{id}/evidence`, `GET /workspaces/{id}/contradictions`
- `GET /workspaces/{id}/tables`, `GET /workspaces/{id}/blocks`

---

## Where We Still Need Improvements

1. **Paginate Summary Evidence Loading:** `_load_workspace_data` in [summarizer.py](backend/services/intelligence/summarizer.py) needs `.range()` pagination so workspaces with `>1,000` facts are never capped at Supabase PostgREST's 1,000-row default.
2. **Progressive Search Readiness & Faster Large-Book Ingestion:** Decouple Search/Q&A readiness (available in ~45–90s after vector indexing) from Path B fact-extraction batches, pack larger fact batches (`45k+` chars), and add **SHA-256 content-hash caching** to avoid re-running OCR/LLM on identical files.
3. **Exact Block-Level `bbox` Refinement for Q&A:** Chunks currently store a merged union `bbox` across multiple blocks; post-retrieval matching against `extracted_blocks` is needed to highlight the exact matching line/cell instead of a multi-paragraph box.
4. **OCR & Complex Layout Limits:** Heavily degraded/handwritten scans, complex mathematical notation, and arbitrary Excel macros/external links remain challenging for automated extraction.
5. **Compute Cost Optimization:** Configure `minReplicas: 0` on `ca-saransh-backend` (matching `ca-saransh-ocr` and `ca-saransh-frontend`) to eliminate idle compute charges.

---

## Local Development

### 1. OCR Service (`:8001`)
```powershell
python -m venv ocr_service\.venv
.\ocr_service\.venv\Scripts\python.exe -m pip install -r ocr_service\requirements.txt
.\ocr_service\.venv\Scripts\uvicorn.exe ocr_service.app:app --host 0.0.0.0 --port 8001
```

### 2. Backend API (`:8000`)
Copy `backend/.env.example` to `backend/.env` and configure Supabase + LLM keys, then run:
```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\backend\.venv\Scripts\uvicorn.exe backend.main:app --host 0.0.0.0 --port 8000 --reload
```

### 3. Frontend (`:5173`)
Copy `frontend/.env.example` to `frontend/.env` (`VITE_API_BASE_URL=http://localhost:8000`), then run:
```bash
cd frontend
npm install
npm run dev
```

### Verification Commands
```powershell
.\backend\.venv\Scripts\python.exe -m pytest -v
cd frontend && npm run lint && npm run build
```
