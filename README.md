# Saransh — AI Document Intelligence System

**Saransh** is an AI Document Intelligence System built to summarize and query massive document collections (1,000+ pages across native PDFs, scanned PDFs, tables, and spreadsheets) without losing critical numbers, dates, conditions, or exceptions—while keeping every factual claim traceable to its original page and bounding box.

## What We Are Building
1. **Comprehensive Extraction Engine (`backend/services/extraction/`, `ingestion/`, `ocr/`, `ocr_service/`):**
   - Page-level triage (`native`, `scanned`, `hybrid`) using PyMuPDF.
   - Native text & table extraction + OpenPyXL/CSV spreadsheet parsing.
   - Logical image pointers & an independent **PaddleOCR** FastAPI service (`ocr_service/`).
   - Deterministic aggregation into a shared `StructuredBlock` JSON contract.
2. **Intelligence & Retrieval Engine (`backend/services/retrieval/`, `intelligence/`, `providers/`, `database/`):**
   - **Hybrid Retrieval (Path A):** `BGE-small` dense + `BM25` sparse embeddings via FastEmbed, stored in **Qdrant**, fused with **RRF**, and reranked with **MiniLM**.
   - **Evidence Ledger & Contradiction Detection (Path B):** Batch fact extraction into **Supabase PostgreSQL**, cross-document contradiction detection, hierarchical Map-Reduce summarization, and strict citation validation.
   - **Shared Response Deadline:** Measurable, bounded Q&A latency with explicit partial/timeout handling.
3. **Material 3 Frontend (`frontend/`):**
   - React + Vite + Tailwind CSS light-mode workspace (inspired by NotebookLM & Gemini) with Supabase Auth, real-time SSE ingestion progress, structured summaries, conversational Q&A, and clickable citations that open and highlight the exact PDF page region.

## Documentation Index
- [PRD.md](./PRD.md) — Product Requirements, user workflow, acceptance criteria, and scope.
- [TRD.md](./TRD.md) — Technical Architecture, stack, data flow, and milestones.
- [Himanshu.txt](./Himanshu.txt) — AI agent instructions & ownership for Extraction & Processing.
- [sudeep.txt](./sudeep.txt) — AI agent instructions & ownership for Intelligence, APIs & Frontend.

