# Product Requirements Document (PRD) — Saransh

## 1. Overview
**Product Name:** Saransh  
**Category:** AI Document Intelligence System  
**Scope:** 24-hour Hackathon MVP  
**Core Objective:** Summarize massive document collections (1,000+ pages) without losing critical details—numbers, dates, conditions, exceptions—while making every factual claim traceable to its exact source page and region.

## 2. Problem Statement
Lawyers, auditors, researchers, and analysts routinely need answers across thousands of pages of contracts, reports, policies, scanned PDFs, and spreadsheets.

Conventional chunk-based RAG systems retrieve only a small top-K subset of chunks and summarize from those fragments, causing:
- Loss of critical facts outside retrieved chunks.
- Dropped numbers, dates, conditions, and exceptions.
- Undetected contradictions across documents.
- Unverifiable generated claims.
- Slow, expensive full-context LLM passes.

Saransh solves this with comprehensive multi-modal extraction, a structured PostgreSQL evidence ledger, hybrid retrieval, cross-document contradiction detection, and verifiable source-backed generation.

## 3. Target Users
- **Lawyers:** Reviewing contracts and case files.
- **Government Officials:** Reviewing policies and regulations.
- **Auditors:** Analyzing financial disclosures.
- **Corporate Employees:** Reviewing internal/external reports.
- **Researchers:** Analyzing academic publications.
- **Teachers & Students:** Reviewing study materials.

*(A single universal intelligence engine serves all user categories; user roles only influence summary presentation.)*

## 4. End-to-End User Workflow
1. User signs in via **Supabase Auth**.
2. User creates an isolated **document workspace**.
3. User uploads multiple documents (native PDFs, scanned PDFs, hybrid PDFs, XLSX, CSV).
4. Original files are stored in **Supabase Storage**.
5. Backend orchestrates page-level triage, parallel native/table extraction, OCR via the OCR service, and spreadsheet parsing, streaming real-time progress via **Server-Sent Events (SSE)**.
6. Extracted blocks (with page numbers and bounding boxes) are indexed in **Qdrant** (hybrid dense + sparse) and structured facts are stored in **PostgreSQL**.
7. Cross-document **contradiction detection** compares related facts.
8. A **collection-wide structured summary** is generated via hierarchical Map-Reduce over the evidence ledger.
9. User asks questions across selected documents within a configurable **response deadline**.
10. Hybrid retrieval + reranking supplies evidence to the LLM, which returns cited answers.
11. Clicking any citation opens the **PDF viewer** at the exact page and highlights the supporting bounding box.

## 5. Functional Requirements
- **FR1 — Large-Scale Multi-Format Ingestion:** Handle 1,000+ pages across native PDFs, scanned PDFs, hybrid PDFs, embedded tables, `.xlsx`, and `.csv`.
- **FR2 — Comprehensive Fact Preservation:** Extract and persist entities, numerical values, units, dates, reporting periods, obligations, conditions, and exceptions.
- **FR3 — Hybrid Search & Reranking:** Combine dense semantic search (BGE-small) and sparse keyword search (BM25) via Reciprocal Rank Fusion (RRF), optionally refined by MiniLM cross-encoder reranking.
- **FR4 — Collection-Wide Summarization:** Generate structured summaries (Executive Overview, Key Findings, Facts & Numbers, Timeline, Entities, Conditions & Exceptions, Contradictions, Supporting Evidence) without relying solely on top-K chunks.
- **FR5 — Contradiction Detection:** Compare entity, metric, reporting period, units, conditions, revision, and context across documents; distinguish potential contradictions from legitimate differences and unresolved conflicts.
- **FR6 — Verifiable Citations:** Attach `[n]` citations with `citation_id`, `document_id`, `filename`, `page` (or sheet/row), `block_id`, `excerpt`, and `bbox`; validate reference existence and claim support.
- **FR7 — Bounded Response Latency:** Enforce a shared query deadline across retrieval, reranking, evidence selection, LLM generation, and citation validation; return explicit partial/timeout responses if exceeded.
- **FR8 — Workspace Isolation:** Enforce strict user and workspace isolation across Auth, PostgreSQL, Storage, and Qdrant.

## 6. UI / UX Requirements
- **Design System:** Google Material 3 light mode inspired by NotebookLM and Gemini.
  - Background: `#F8FAFD` | Primary Cards: `#FFFFFF` | Secondary Surfaces: `#F0F4F9` | Borders: `#E1E5EA`
  - Primary Text: `#1F1F1F` | Muted Text: `#5F6368` | Brand Accent: `#0B57D0`
  - Typography: `Inter` or `Plus Jakarta Sans`, rounded panels, pill-shaped inputs.
- **Core Screens:**
  1. Home & document upload dashboard.
  2. Three-pane document intelligence workspace.
  3. Citation & contradiction verification view.
  4. Structured summary & document analytics view.
  5. Responsive mobile reader.
- **Authenticity:** All progress indicators, citations, and latency metrics must reflect actual backend responses.

## 7. Evaluation & MVP Acceptance Criteria
Compare Saransh against a conventional baseline RAG (standard chunking + top-K semantic retrieval + LLM) on identical documents and manually verified ground truth:
- **Metrics:** Key fact recall, numerical accuracy, exception retention, contradiction detection, citation accuracy, extraction coverage, sequential vs. parallel ingestion time, and Q&A response latency.
- **MVP Demo Must Show:** 1,000+ page real collection, native + scanned extraction, preserved tables/numbers, collection-wide summary, cross-document Q&A, contradiction detection, clickable citations with highlights, measured latency, and baseline RAG comparison.

## 8. Explicitly Out of Scope
- Multilingual processing, translation, or Sarvam integration.
- Audio summaries.
- Custom authentication infrastructure.
- Redis, Celery, or additional message brokers/microservices.
- API versioning or Kubernetes.
- Unsupported document formats.

