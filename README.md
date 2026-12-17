# Saransh

**Source-backed AI Document Intelligence for PDFs, Scanned Files, and Spreadsheets**

Saransh transforms multi-format document collections—native PDFs, scanned PDFs, hybrid PDFs, Excel workbooks (`.xlsx`), and `.csv` files—into structured, source-traceable blocks, an evidence ledger, contradiction analyses, collection-wide summaries, and cited Q&A responses.

---

## A. Project Identity

### Problem Statement
Conventional top-K chunk-based RAG pipelines retrieve only a small subset of text chunks per query and summarize from those fragments. For legal, financial, regulatory, and audit workflows, this approach has structural weaknesses:
- Important facts outside the retrieved top-K chunks are missed.
- Numbers, units, dates, conditions, and exceptions are easily dropped or detached from table headers.
- Contradictions across documents remain undetected.
- Generated claims are difficult to verify against exact pages, bounding boxes, or spreadsheet rows.

### Why Saransh Exists
Saransh separates **comprehensive extraction** from **retrieval and synthesis**:
1. Every document is parsed into deterministic, contract-validated [`StructuredBlock`](backend/schemas/document.py) records that retain `document_id`, `filename`, 1-based `page` (or `sheet_name` + `row_range`), `reading_order`, `bbox`, `extraction_method`, and `confidence`.
2. Extracted blocks feed both **hybrid search** (dense `BAAI/bge-small-en-v1.5` embeddings + keyword search + Reciprocal Rank Fusion) and an **evidence ledger** (structured facts, cross-document contradiction detection, and hierarchical Map-Reduce summarization).
3. Claims in Q&A and summaries are validated against extracted source blocks before being returned.

### What Makes Saransh Different from a Basic PDF Chatbot
- **Page-level PDF triage** (`native`, `scanned`, `hybrid`, `blank`, `review`, `failed`) instead of assuming an entire PDF has one format.
- **Dedicated RapidOCR microservice** (`ocr_service/`) isolated from the main backend API.
- **Spreadsheet-native extraction** (`openpyxl` + `csv`) preserving sheet names, formulas, percentages, dates, and 1-based row ranges as Markdown tables.
- **Evidence ledger & contradiction detection** comparing entity, metric, period, units, and context across documents.
- **Strict citation validation** linking claims to `document_id`, `page`, `block_id`, `bbox`, or `sheet_name` / `row_range`.

---

## B. Key Features

| Category | Feature | Status | Notes |
|---|---|---|---|
| **Document Ingestion** | Multi-file upload (`.pdf`, `.xlsx`, `.csv`, <= 50 MB default) to Supabase Storage | Implemented | [backend/routes/documents.py](backend/routes/documents.py) |
| **Classification & Triage** | Page-level PDF triage (`native`, `scanned`, `hybrid`, `blank`, `review`, `failed`) | Implemented | [backend/services/ingestion/triage_router.py](backend/services/ingestion/triage_router.py) |
| **PDF Extraction** | Native text, heading classification, Markdown tables, and image pointers | Implemented | [backend/services/extraction/text_tables.py](backend/services/extraction/text_tables.py), [image_pointer.py](backend/services/extraction/image_pointer.py) |
| **OCR Processing** | Isolated RapidOCR (`3.10.1`) + ONNX Runtime service with async `httpx` client & bbox scaling | Implemented | [ocr_service/app.py](ocr_service/app.py), [backend/services/ocr/client.py](backend/services/ocr/client.py) |
| **Spreadsheet Extraction** | Multi-sheet `.xlsx` (formulas, dates, percentages, merged cells) & `.csv` (BOM, quotes, newlines) | Implemented | [backend/services/ingestion/spreadsheet_parser.py](backend/services/ingestion/spreadsheet_parser.py) |
| **Structured Preservation** | Canonical `StructuredBlock` contract & deterministic `aggregate_blocks` | Implemented | [docs/CONTRACTS.md](docs/CONTRACTS.md), [backend/services/processing/aggregator.py](backend/services/processing/aggregator.py) |
| **Intelligence & Retrieval** | Section/table-aware chunking, FastEmbed `BGE-small`, Supabase `pgvector` hybrid RRF search, fact extraction, contradiction detection, Map-Reduce summary, citation validation | Implemented | [backend/services/retrieval/](backend/services/retrieval), [backend/services/intelligence/](backend/services/intelligence) |
| **Concurrency** | Sequential pipeline + `asyncio.to_thread` orchestration | Implemented | [backend/services/processing/pipeline.py](backend/services/processing/pipeline.py), [orchestrator.py](backend/services/processing/orchestrator.py) |
| **Parallel Pool Execution** | `ProcessPoolExecutor` worker pool (`backend/workers/pool_executor.py`) | Planned | Placeholder file (`0 B`) |
| **Qdrant Vector Store** | `backend/database/qdrant.py` adapter | Planned | Placeholder file (`0 B`); PostgreSQL `pgvector` + SQL RPCs handle vector search |
| **Query Deadline** | Shared query deadline (`backend/services/processing/deadline.py`) | Partially Implemented | `deadline.py` is `0 B`; search/QA routes track latencies & `partial` flags |
| **User Experience** | React + Vite workspace (Auth, Dashboard, Live SSE Processing, Summary, Evidence, Contradictions, Tables, Chat) | Implemented | [frontend/src/](frontend/src) |

---

## C. Screenshots and Product Preview

Actual UI screenshots from the repository (`UI_images/`):

| View | Preview |
|---|---|
| **Main Workspace / Landing** | ![Main Window](UI_images/main_window.png) |
| **Workspace History** | ![Workspace History](UI_images/workspace%20history%20UI.png) |
| **Live Backend Processing Tracker** | ![Live Processing](UI_images/processing%20UI%20dynamic%20backend%20oriented%20live.png) |
| **Post-Processed Summary** | ![Summary View](UI_images/post%20processed%20UI%20summary%20and%20other%20section.png) |
| **Documents & Source References** | ![Documents and References](UI_images/documents%20used%20post%20analysis%20and%20refernces%20links.png) |
| **Extracted Tables View** | ![Tables View](UI_images/tables%20post%20analysis.png) |
| **Contradiction Detection View** | ![Contradictions View](UI_images/contradictions%20ui%20post%20analysis.png) |
| **Cited Q&A Chat** | ![Q&A Chat](UI_images/post%20analysis%20UI%20chat%20for%20queries%20related%20to%20documents.png) |

---

## D. System Architecture

Saransh consists of **three runtime components** backed by **Supabase** (Auth, PostgreSQL + `pgvector`, Storage) and external LLM APIs (Gemini / OpenRouter):

```mermaid
flowchart LR
    User["User (Browser)"] --> FE["Frontend (React + Vite)"]
    FE -->|REST + SSE + JWT| BE["Main Backend API (FastAPI :8000)"]
    FE -->|Supabase Auth| SBAuth["Supabase Auth"]

    BE -->|Validate JWT & RLS| SBAuth
    BE -->|Upload / Download Files| SBStore["Supabase Storage"]
    BE -->|Orchestrate Ingestion| Orch["Orchestrator & Unified Pipeline"]

    Orch -->|".pdf"| Triage["Page Triage & Native Extraction (PyMuPDF)"]
    Orch -->|".xlsx / .csv"| Sheet["Spreadsheet Parser (OpenPyXL / csv)"]
    Triage -->|"scanned / hybrid PNG"| OCRClient["Async HTTPX OCR Client"]
    OCRClient -->|"POST /ocr"| OCRSvc["OCR Service (FastAPI + RapidOCR :8001)"]
    OCRSvc -->|text, confidence, bboxes| OCRClient

    Triage --> Agg["Block Aggregator (StructuredBlock[])"]
    OCRClient --> Agg
    Sheet --> Agg

    Agg -->|Chunk + BGE-small Embeddings| DB["Supabase PostgreSQL (pgvector + Evidence Ledger)"]
    Agg -->|Fact Extraction + Contradictions + Map-Reduce| Intel["Intelligence Engine + LLM Router"]
    Intel --> DB

    FE -->|POST /search or /qa| BE
    BE -->|Hybrid RRF Retrieval| DB
    BE -->|Evidence + Citation Validation| Intel
    BE -->|Answer + Source Citations| FE
```

### Component Responsibilities
1. **Frontend (`frontend/`):** React 19 + Vite SPA handling authentication, workspace creation, multi-file uploads, live SSE progress tracking, structured summaries, extracted table browsing, contradiction inspection, and cited Q&A.
2. **Main Backend (`backend/`):** FastAPI service (`:8000`) handling JWT verification, Supabase Storage/PostgreSQL persistence, unified document ingestion (`process_document`), chunking, `BAAI/bge-small-en-v1.5` embeddings, hybrid search, fact extraction, contradiction detection, Map-Reduce summarization, and citation validation.
3. **OCR Service (`ocr_service/`):** Independent FastAPI service (`:8001`) running `RapidOCR 3.10.1` on `onnxruntime 1.32.0` to isolate CPU/memory-heavy OCR inference from API request handling.

---

## E. Technology Stack

Verified directly from [backend/requirements.txt](backend/requirements.txt), [ocr_service/requirements.txt](ocr_service/requirements.txt), and [frontend/package.json](frontend/package.json):

| Layer | Technology & Verified Version |
|---|---|
| **Frontend** | React `^19.3.1`, Vite `^8.4.3`, React Router `^7.18.7`, Tailwind CSS `^4.3.5`, Lucide React `^1.93.0`, React PDF `^11.1.0`, Axios `^1.22.0`, `@supabase/supabase-js` `^2.120.1` |
| **Backend Language & API** | Python `3.11` (`3.11.9` local), FastAPI `0.168.1`, Uvicorn `0.58.0`, Pydantic `2.14.4`, Pydantic Settings `2.16.4` |
| **PDF Processing** | PyMuPDF `2.2` (`import pymupdf`) |
| **OCR Service** | RapidOCR `3.10.1`, ONNX Runtime `1.32.0`, Pillow `13.0.0`, NumPy `2.3.5` |
| **Spreadsheet Processing** | OpenPyXL `3.1.5`, Python stdlib `csv` |
| **Database, Auth & Storage** | Supabase `2.34.2` (Supabase Auth JWT/JWKS, PostgreSQL + `pgvector` migrations `001`–`005`, Supabase Storage), `pyjwt[crypto]` `2.15.1` |
| **Embeddings & Retrieval** | FastEmbed `0.10.0` (`BAAI/bge-small-en-v1.5`), Tokenizers `0.23.3`, NumPy `2.4.6`, PostgreSQL hybrid RRF SQL functions |
| **LLM Integrations** | HTTPX-based router supporting Gemini (`gemini-3.5-flash-lite` default) and OpenRouter (`openrouter/free` default) |
| **Networking** | `httpx` (`0.28.1` in backend requirements), `asyncio`, Server-Sent Events (SSE) |
| **Containerization** | Separate Dockerfiles for `backend/` (`python:3.11-slim`) and `ocr_service/` (`python:3.11-slim`) |
| **Testing & Linting** | `pytest` (`9.2.0` in `backend/.venv`), `oxlint` `^1.97.0` (frontend) |

---

## F. Project Directory Structure

```text
Saransh/
├── README.md
├── PRD.md                                  # Product Requirements Document
├── TRD.md                                  # Technical Requirements Document
├── Himanshu.txt                            # Extraction & Processing ownership guide
├── sudeep.txt                              # Intelligence, API & Frontend ownership guide
├── docs/
│   ├── API_CONTRACT.md                     # Backend REST & SSE endpoint contract
│   └── CONTRACTS.md                        # Shared StructuredBlock v1 schema contract
├── UI_images/                              # UI screenshots
├── backend/
│   ├── Dockerfile                          # Backend container definition (:8000)
│   ├── .dockerignore
│   ├── .env.example                        # Template for backend environment variables
│   ├── config.py                           # Pydantic Settings loader
│   ├── main.py                             # FastAPI entry point & CORS setup
│   ├── requirements.txt
│   ├── auth/                               # Supabase JWT / JWKS verification dependencies
│   ├── database/
│   │   ├── migrations/                     # SQL migrations 001–005 (schema, pgvector, RPCs)
│   │   ├── supabase_client.py              # Admin & per-request RLS-scoped Supabase clients
│   │   ├── document_repository.py          # Document, block, chunk & vector persistence
│   │   └── evidence_repository.py          # Facts, contradictions & summary persistence
│   ├── routes/                             # auth, workspaces, documents, progress, search, summary
│   ├── schemas/
│   │   ├── document.py                     # StructuredBlock & validate_unique_block_ids
│   │   ├── evidence.py                     # EvidenceFact, ContradictionRecord, Summary schemas
│   │   └── pointer.py                      # ImagePointer schema
│   ├── services/
│   │   ├── ingestion/
│   │   │   ├── triage_router.py            # PDF page-level classification
│   │   │   └── spreadsheet_parser.py       # XLSX & CSV Markdown table extraction
│   │   ├── extraction/
│   │   │   ├── text_tables.py              # Native PDF text, headings & Markdown tables
│   │   │   └── image_pointer.py            # Logical image pointers on PDF pages
│   │   ├── ocr/
│   │   │   └── client.py                   # Async HTTPX client for ocr_service
│   │   ├── processing/
│   │   │   ├── pipeline.py                 # process_pdf & unified process_document router
│   │   │   ├── aggregator.py               # Deterministic block ordering & validation
│   │   │   └── orchestrator.py             # End-to-end DB/Storage/Intelligence job runner
│   │   ├── retrieval/                      # Chunking, FastEmbed embeddings, hybrid search
│   │   ├── intelligence/                   # Fact extractor, contradiction detector, summarizer, citations
│   │   └── providers/                      # LLM router (Gemini / OpenRouter)
│   └── tests/                              # Backend unit, contract & integration tests
├── ocr_service/
│   ├── Dockerfile                          # OCR service container definition (:8001)
│   ├── .dockerignore
│   ├── requirements.txt
│   ├── engine.py                           # RapidOCREngine singleton wrapper
│   └── app.py                              # FastAPI /health & /ocr endpoints
├── frontend/
│   ├── package.json
│   ├── .env.example                        # VITE_API_BASE_URL
│   └── src/                                # Pages, components, AuthContext, API client
├── benchmarks/                             # Baseline RAG vs. Saransh & embedding benchmarks
└── tests/                                  # Extraction, OCR, spreadsheet & pipeline tests
```

---

## G. Document Processing Lifecycle

1. **Upload & Validation (`POST /workspaces/{workspace_id}/documents`):** Validates extension (`.pdf`, `.xlsx`, `.csv`), MIME type, and per-file size (`MAX_UPLOAD_SIZE_MB`, default `50` MB), stores original bytes in Supabase Storage, and records metadata in PostgreSQL.
2. **Job Orchestration (`POST /workspaces/{workspace_id}/documents/process`):** `orchestrator.py` downloads the file into a temporary directory, routes it by extension through `process_document(...)`, and updates progress stages for SSE streaming.
3. **PDF Path (`process_pdf`):**
   - **Page-level triage (`classify_pdf`):** Inspects each page independently using PyMuPDF character counts, union image coverage, and drawing counts:
     - `native`: >= 20 non-whitespace chars and < 8% image coverage → native text/table extraction only (`pymupdf`), no OCR call.
     - `scanned`: < 20 chars and >= 20% image coverage → rasterizes at 200 DPI to PNG and sends to `ocr_service`.
     - `hybrid`: >= 20 chars and >= 8% image coverage → extracts native blocks first, then runs OCR and deduplicates lines already captured verbatim in native text.
     - `blank`: 0 chars, 0 images, 0 drawings → safely skipped (`0` blocks).
     - `review`: insufficient text/image evidence → extracts native blocks without OCR.
     - `failed`: page load/triage error → emits an explicit `type="failed"` block without aborting remaining pages.
4. **Spreadsheet Path (`extract_xlsx_blocks` / `extract_csv_blocks`):**
   - **XLSX:** Opens with `openpyxl(..., data_only=False)` to preserve formulas, dates (ISO), fractional percentages, booleans, and merged-cell layout without duplicating values; chunks large sheets into bounded Markdown tables (`max_rows_per_block=200`).
   - **CSV:** Decodes UTF-8 / UTF-8 BOM (`utf-8-sig`) with `csv.reader(..., strict=True)`, preserves quoted delimiters and embedded newlines, sets `sheet_name="Sheet1"`, and tracks 1-based physical source line `row_range`.
5. **Aggregation (`aggregate_blocks`):** Sorts blocks deterministically by `(page or 0, sheet_order, reading_order)`, enforces `validate_unique_block_ids`, prevents mixing PDF and spreadsheet metadata, and summarizes `failed_blocks`.
6. **Indexing & Intelligence (`orchestrator.py`):** Chunks blocks (`chunking.py`), generates `BAAI/bge-small-en-v1.5` embeddings (`embeddings.py`), stores chunks/vectors in PostgreSQL, extracts structured facts into the evidence ledger, detects cross-document contradictions, and enables Map-Reduce summarization and cited Q&A.

---

## H. Extraction Architecture and Data Model

Defined in [docs/CONTRACTS.md](docs/CONTRACTS.md) and enforced in [backend/schemas/document.py](backend/schemas/document.py) (`StructuredBlock`, `extra="forbid"`):

| Field | Type | Rules |
|---|---|---|
| `document_id` | `UUID` | Valid UUID, serialized as string |
| `filename` | `str` | Non-empty original filename |
| `page` | `int \| None` | 1-based (`>= 1`) for PDF/OCR; `null` for spreadsheets |
| `block_id` | `str` | Deterministic and unique within `document_id` |
| `type` | `Literal` | `"text"`, `"heading"`, `"table"`, `"ocr_text"`, `"list"`, `"failed"` |
| `content` | `str` | Extracted text; Markdown table (`\|` and `---`) when `type == "table"` |
| `bbox` | `list[float] \| None` | `[x0, y0, x1, y1]` in PDF points (top-left origin); `null` for spreadsheets/failed |
| `reading_order` | `int` | 0-based within each page or sheet |
| `extraction_method` | `Literal` | `"pymupdf"`, `"paddleocr"`, `"rapidocr"`, `"openpyxl"`, `"csv"` |
| `confidence` | `float \| None` | `[0.0, 1.0]` when reported (e.g., RapidOCR); `null` when unavailable |
| `sheet_name` | `str \| None` | Non-empty sheet name for spreadsheets (`"Sheet1"` for CSV); `null` for PDFs |
| `row_range` | `list[int] \| None` | 1-based inclusive `[start_row, end_row]` for spreadsheets; `null` for PDFs |

[`ImagePointer`](backend/schemas/pointer.py) separately tracks image occurrences (`document_id`, `filename`, `page`, `block_id`, `bbox`, `reading_order`, `image_ref`, `xref`) extracted by [image_pointer.py](backend/services/extraction/image_pointer.py).

---

## I. OCR Architecture

- **Service Isolation:** RapidOCR and ONNX Runtime run in `ocr_service/` so heavy model memory and CPU inference stay decoupled from the main FastAPI backend.
- **Engine Singleton ([ocr_service/engine.py](ocr_service/engine.py)):** `RapidOCREngine` initializes `RapidOCR()` once on startup (`@app.on_event("startup")` warmup) using a thread-safe lock. Empty, invalid, or blank images are handled explicitly without fabricating confidence scores (`None` when unavailable).
- **HTTP Transport ([backend/services/ocr/client.py](backend/services/ocr/client.py)):** `OCRClient` sends rendered 200 DPI PNG bytes as `multipart/form-data` to `POST /ocr` via `httpx.AsyncClient`. Timeouts, HTTP errors, and network failures return explicit `status="timeout"` / `"error"` payloads, which `pipeline.py` converts into `type="failed"` blocks rather than crashing the document job.
- **Coordinate Scaling ([pipeline.py](backend/services/processing/pipeline.py)):** `scale_ocr_bbox_to_pdf(...)` maps RapidOCR pixel bounding boxes `[x0, y0, x1, y1]` back into original PDF page point coordinates using `page_width / render_width` and `page_height / render_height`.

### OCR Service Endpoints

- **`GET /health`** → `{"status": "healthy", "engine": "rapidocr"}`
- **`POST /ocr`** (`multipart/form-data`: `file` required, `pointer_id` optional; max 20 MB; `PNG`, `JPEG`, `WEBP`, `TIFF`, `BMP`) → Returns `OCRResponseSchema` (`pointer_id`, `text`, `confidence`, `bounding_boxes`, `lines`, `image_width`, `image_height`, `status`, `error`).

---

## J. API Documentation

### Main Backend API (`:8000`)
Full schemas and examples are documented in [docs/API_CONTRACT.md](docs/API_CONTRACT.md).

| Method | Endpoint | Auth | Purpose |
|---|---|---|---|
| `GET` | `/` | No | Root status check (`{"message": "Saransh API is running"}`) |
| `GET` | `/health` | No | Health probe (`{"status": "healthy"}`) |
| `POST` | `/auth/register` | No | Register user via Supabase Auth (`201`) |
| `POST` | `/auth/login` | No | Sign in and obtain `access_token` |
| `GET` | `/auth/me` | Bearer JWT | Return current authenticated user |
| `POST` | `/workspaces` | Bearer JWT | Create isolated workspace (`201`) |
| `GET` | `/workspaces` | Bearer JWT | List user's workspaces |
| `GET` | `/workspaces/{workspace_id}` | Bearer JWT | Get workspace details |
| `POST` | `/workspaces/{workspace_id}/documents` | Bearer JWT | Upload `.pdf`/`.xlsx`/`.csv` files (`multipart/form-data`, `201`) |
| `GET` | `/workspaces/{workspace_id}/documents` | Bearer JWT | List documents in workspace |
| `GET` | `/workspaces/{workspace_id}/documents/{document_id}/preview` | Bearer JWT | Generate signed Supabase Storage preview URL |
| `POST` | `/workspaces/{workspace_id}/documents/process` | Bearer JWT | Trigger background processing (`202` / `409`) |
| `GET` | `/workspaces/{workspace_id}/progress` | Bearer JWT | Workspace-wide processing progress |
| `GET` | `/workspaces/{workspace_id}/documents/{document_id}/progress` | Bearer JWT | Single-document progress |
| `GET` | `/workspaces/{workspace_id}/progress/stream` | Bearer JWT | SSE stream (`text/event-stream`) of progress events |
| `POST` | `/workspaces/{workspace_id}/search` | Bearer JWT | Hybrid dense + keyword RRF search |
| `POST` | `/workspaces/{workspace_id}/qa` | Bearer JWT | Cited question answering |
| `POST` | `/workspaces/{workspace_id}/summary` | Bearer JWT | Generate Map-Reduce workspace summary |
| `GET` | `/workspaces/{workspace_id}/evidence` | Bearer JWT | Query extracted evidence ledger facts |
| `GET` | `/workspaces/{workspace_id}/contradictions` | Bearer JWT | List detected cross-document contradictions |

Example health and OCR calls:
```bash
# Backend health
curl -s http://127.0.0.1:8000/health

# OCR service health
curl -s http://127.0.0.1:8001/health

# OCR service inference
curl -X POST http://127.0.0.1:8001/ocr \
  -F "file=@sample_page.png" \
  -F "pointer_id=doc_p1_ocr"
```

---

## K. Installation and Local Development

### Prerequisites
- Python `3.11` (`3.11.9` verified)
- Node.js (compatible with Vite `8` / React `19`)
- Docker (optional, for containerized execution)
- Supabase project (with migrations in `backend/database/migrations/` applied)

### 1. OCR Service (`ocr_service/.venv`)

**Windows PowerShell:**
```powershell
python -m venv ocr_service\.venv
.\ocr_service\.venv\Scripts\python.exe -m pip install -r ocr_service\requirements.txt
.\ocr_service\.venv\Scripts\uvicorn.exe ocr_service.app:app --host 0.0.0.0 --port 8001
```

**Linux / macOS:**
```bash
python3.11 -m venv ocr_service/.venv
./ocr_service/.venv/bin/python -m pip install -r ocr_service/requirements.txt
./ocr_service/.venv/bin/uvicorn ocr_service.app:app --host 0.0.0.0 --port 8001
```

### 2. Main Backend (`backend/.venv`)

Create `backend/.env` from `backend/.env.example`, then run:

**Windows PowerShell:**
```powershell
python -m venv backend\.venv
.\backend\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
.\backend\.venv\Scripts\uvicorn.exe backend.main:app --host 0.0.0.0 --port 8000 --reload
```

**Linux / macOS:**
```bash
python3.11 -m venv backend/.venv
./backend/.venv/bin/python -m pip install -r backend/requirements.txt
./backend/.venv/bin/uvicorn backend.main:app --host 0.0.0.0 --port 8000 --reload
```

### 3. Frontend (`frontend/`)

Configure `frontend/.env` from `frontend/.env.example` (`VITE_API_BASE_URL=http://localhost:8000`), then run:
```bash
cd frontend
npm install
npm run dev
```

Local URLs:
- Frontend: `http://localhost:5173`
- Backend API: `http://localhost:8000` (Swagger UI at `/docs`)
- OCR Service: `http://localhost:8001`

---

## L. Environment Variables

Verified from [backend/config.py](backend/config.py), [backend/database/supabase_client.py](backend/database/supabase_client.py), [backend/routes/documents.py](backend/routes/documents.py), [backend/services/ocr/client.py](backend/services/ocr/client.py), [backend/services/retrieval/embeddings.py](backend/services/retrieval/embeddings.py), and [frontend/.env.example](frontend/.env.example):

| Variable | Service | Required | Default | Example |
|---|---|---|---|---|
| `SUPABASE_URL` | Backend | Yes (runtime) | `""` | `https://your-project.supabase.co` |
| `SUPABASE_PUBLISHABLE_KEY` *(or `SUPABASE_ANON_KEY`)* | Backend | Yes (runtime) | `""` | `sb_publishable_...` |
| `SUPABASE_SECRET_KEY` *(or `SUPABASE_SERVICE_ROLE_KEY`)* | Backend | Yes (runtime) | `""` | `sb_secret_...` |
| `SUPABASE_JWKS_URL` | Backend | No | Derived from `SUPABASE_URL` | `https://your-project.supabase.co/auth/v1/.well-known/jwks.json` |
| `SUPABASE_JWT_SECRET` | Backend | No | `""` | `legacy-hs256-secret` |
| `SUPABASE_STORAGE_BUCKET` | Backend | No | `saransh` | `saransh` |
| `OCR_SERVICE_URL` | Backend | No | `http://localhost:8001` | `http://saransh-ocr:8001` |
| `OCR_TIMEOUT_SECONDS` | Backend | No | `30.0` | `30.0` |
| `GEMINI_API_KEY` | Backend | For LLM calls | `""` | `your-gemini-api-key` |
| `GEMINI_MODEL` | Backend | No | `gemini-3.5-flash-lite` | `gemini-3.5-flash-lite` |
| `OPENROUTER_API_KEY` *(or `OPENROUTER_API`)* | Backend | Fallback LLM | `""` | `your-openrouter-key` |
| `OPENROUTER_MODEL` | Backend | No | `openrouter/free` | `openrouter/free` |
| `LLM_TIMEOUT_SECONDS` | Backend | No | `30.0` | `30.0` |
| `CORS_ORIGINS` | Backend | No | `["http://localhost:5173"]` | `["http://localhost:5173"]` |
| `MAX_UPLOAD_SIZE_MB` | Backend | No | `50` | `50` |
| `FASTEMBED_CACHE_PATH` | Backend | No | `~/.cache/saransh_fastembed` | `/tmp/saransh_fastembed` |
| `XDG_CACHE_HOME` | Backend | No | `~/.cache` | `/tmp/.cache` |
| `VITE_API_BASE_URL` | Frontend | No | `http://localhost:8000` | `http://localhost:8000` |

---

## M. Docker Deployment

Separate Docker configurations exist for [backend/Dockerfile](backend/Dockerfile) and [ocr_service/Dockerfile](ocr_service/Dockerfile) (with `.dockerignore` files excluding `.venv/`, `.env`, caches, and Git metadata).

### Build Images
```powershell
docker build -t saransh-ocr:local ./ocr_service
docker build -t saransh-backend:local ./backend
```

### Run on a Shared Docker Network
Container-to-container communication uses container DNS names (not `localhost`):

```powershell
docker network create saransh-net

# 1. Start OCR service (:8001) — RapidOCR ONNX models are pre-downloaded at image build time
docker run -d --name saransh-ocr --network saransh-net -p 8001:8001 saransh-ocr:local

# 2. Start Backend API (:8000) — pass secrets at runtime via --env-file, never bake into image
docker run -d --name saransh-backend --network saransh-net -p 8000:8000 `
  --env-file backend/.env `
  -e OCR_SERVICE_URL=http://saransh-ocr:8001 `
  saransh-backend:local
```

Both containers include Python `urllib.request` `HEALTHCHECK` probes against `/health`.

---

## N. Testing and Quality Assurance

`backend/.venv` and `ocr_service/.venv` are intentionally isolated (`rapidocr` lives only in `ocr_service/.venv`, while `pytest` lives in `backend/.venv`). [tests/conftest.py](tests/conftest.py) ignores `test_ocr_engine.py` during `pytest` collection so backend tests run without RapidOCR installed.

- **Backend & Extraction Test Suite (`pytest`):**
  ```powershell
  .\backend\.venv\Scripts\python.exe -m pytest -v
  ```
  Covers `backend/tests/` (contract validation, chunking, embeddings, hybrid search, fact extraction, contradiction detection, summarization, API integration) and `tests/` (triage, image pointers, native text/tables, OCR client mocks, PDF OCR pipeline, XLSX/CSV parser).
- **OCR Service Standalone Check (`ocr_service/.venv`):**
  ```powershell
  .\ocr_service\.venv\Scripts\python.exe -c "import runpy, sys; sys.path.insert(0, '.'); runpy.run_path('tests/test_ocr_engine.py', run_name='__main__')"
  ```
- **Frontend Lint:**
  ```bash
  cd frontend && npm run lint
  ```
- **Benchmarks:** See [benchmarks/README.md](benchmarks/README.md) for `benchmarks.evaluate` and `benchmarks.embedding_benchmark`.

---

## O. Performance and Engineering Decisions

- **Process isolation for OCR:** Running RapidOCR in `ocr_service/` prevents ONNX Runtime model allocations from competing with API request threads.
- **Page-level triage before OCR:** Native PDF pages bypass rasterization and OCR entirely, preserving exact vector text and tables.
- **Deterministic block IDs:** Predictable per-page/per-sheet IDs (`{document_id}_p{page}_b{order}`, `_ocr_{idx}`, `_s{sheet}_b{chunk}`) enable idempotent re-runs and exact citation tracing.
- **Coordinate normalization:** RapidOCR pixel boxes are scaled back into PDF points (`page_width / render_width`) so frontend PDF highlighting aligns with native blocks.
- **Explicit failure tracking:** Triage, table extraction, and OCR failures emit `type="failed"` blocks rather than silently dropping pages or fabricating confidence scores.

---

## P. Security and Reliability

- **Authentication & Isolation:** Protected routes verify Supabase Auth JWTs via JWKS/JWT secret ([backend/auth/dependencies.py](backend/auth/dependencies.py)) and execute database/storage operations through per-request user-scoped clients enforcing PostgreSQL & Storage RLS.
- **Upload Validation:** Extension, MIME type, and streaming size checks (`MAX_UPLOAD_SIZE_MB`) in `documents.py`; image format (`PNG`, `JPEG`, `WEBP`, `TIFF`, `BMP`) and 20 MB limit in `ocr_service/app.py`.
- **Secret Hygiene:** `.env` files are excluded by `.gitignore` and `.dockerignore`; `supabase_client.py` redacts secret keys from exception messages.
- **CORS:** Configured via `CORS_ORIGINS` in `backend/config.py`.
- **Recommended Hardening:** Place `ocr_service` on an internal-only network (never publicly exposed without auth/ingress rules) and add rate limiting on `/auth/*` and `/workspaces/*/documents/process` for public deployments.

---

## Q. Current Limitations and Roadmap

- **Completed:**
  - Page-level PDF triage, native text/table extraction, image pointers, RapidOCR service, async OCR client, unified `process_document` pipeline, XLSX/CSV parser, `StructuredBlock` contract, PostgreSQL `pgvector` hybrid retrieval, evidence ledger, contradiction detection, Map-Reduce summarizer, React workspace UI, and local Dockerfiles for `backend` and `ocr_service`.
- **In Progress / Partial:**
  - `backend/services/processing/deadline.py` (`0 B` placeholder) — per-stage latency tracking exists in search/QA, while a unified shared `asyncio` deadline module is not yet populated.
- **Planned:**
  - Bounded `ProcessPoolExecutor` parallelism in `backend/workers/pool_executor.py` (`0 B` placeholder).
  - Multi-table detection within a single Excel worksheet and non-UTF-8 CSV encoding fallback.
  - Root `docker-compose.yml` (`0 B` placeholder) and Azure Container Apps deployment manifests.

---

## R. Contributing

1. Create a feature branch from `main`.
2. Respect module boundaries and the shared schemas in [docs/CONTRACTS.md](docs/CONTRACTS.md) and [docs/API_CONTRACT.md](docs/API_CONTRACT.md).
3. Install dependencies in the appropriate virtual environment (`backend/.venv`, `ocr_service/.venv`, or `frontend/node_modules`).
4. Run the relevant test suites (`pytest` in `backend/.venv`, `tests/test_ocr_engine.py` in `ocr_service/.venv`, and `npm run lint` in `frontend/`) before opening a pull request.

---

## S. License

No `LICENSE` file has been specified in this repository yet. All rights remain reserved by the project authors until a license is added.

---

## T. Acknowledgements and Project Information

Saransh is developed as a modular Document Intelligence System with two primary engineering tracks documented in the repository:
- **Extraction & Processing Engine:** Himanshu ([Himanshu.txt](Himanshu.txt))
- **Intelligence, APIs, Retrieval & Frontend:** Sudeep ([sudeep.txt](sudeep.txt))
