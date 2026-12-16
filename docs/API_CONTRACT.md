# Saransh Backend API Contract (v1)

Base URL: `http://127.0.0.1:8000` (local)  
Authentication: All `/workspaces/*` and `/auth/me` endpoints require `Authorization: Bearer <supabase_access_token>` (Supabase Auth JWT). Missing/invalid tokens return `401 Unauthorized`. Cross-user workspace access returns `404 Not Found`.

---

## 1. Auth
- **`POST /auth/register`** — Body: `{"email": "user@example.com", "password": "Password123!"}` → `201 Created` (`AuthResponse`)
- **`POST /auth/login`** — Body: `{"email": "user@example.com", "password": "Password123!"}` → `200 OK` (`AuthResponse` with `access_token`)
- **`GET /auth/me`** — Auth required → `200 OK` (`{"user_id", "email", "role", "access_token"}`)

---

## 2. Workspaces
- **`POST /workspaces`** — Body: `{"name": "FY24 Audit", "description": "..."}` → `201 Created` (`WorkspaceResponse`)
- **`GET /workspaces`** → `200 OK` (`list[WorkspaceResponse]`)
- **`GET /workspaces/{workspace_id}`** → `200 OK` (`WorkspaceResponse`)

---

## 3. Documents, Processing & Preview
- **`POST /workspaces/{workspace_id}/documents`** — `multipart/form-data` (`files`: PDF/XLSX/CSV, <= 50 MB each) → `201 Created` (`{"workspace_id", "uploaded": [...], "failed": [...]}`)
- **`GET /workspaces/{workspace_id}/documents`** → `200 OK` (`list[DocumentResponse]`)
- **`GET /workspaces/{workspace_id}/documents/{document_id}/preview?expires_in=300`** (`expires_in` 60–3600) → `200 OK`:
  ```json
  {
    "workspace_id": "11111111-1111-1111-1111-111111111111",
    "document_id": "22222222-2222-2222-2222-222222222222",
    "filename": "annual_report.pdf",
    "mime_type": "application/pdf",
    "signed_url": "https://<project>.supabase.co/storage/v1/object/sign/saransh/...",
    "expires_in": 300
  }
  ```
- **`POST /workspaces/{workspace_id}/documents/process`** — Body (optional): `{"document_ids": ["..."]}` → `202 Accepted` (`ProcessInitiationResponse`), `409 Conflict` if already processing, or `503 Service Unavailable` if extraction pipeline is not yet available.

---

## 4. Progress & SSE Streaming
- **`GET /workspaces/{workspace_id}/progress`** → `200 OK` (`WorkspaceProgressResponse`: `total_documents`, `completed`, `processing`, `pending`, `failed`, `overall_progress_percent`, `documents`)
- **`GET /workspaces/{workspace_id}/documents/{document_id}/progress`** → `200 OK` (`DocumentProgressItem`)
- **`GET /workspaces/{workspace_id}/progress/stream?poll_interval=1.5&max_events=40`** → `text/event-stream` (`event: progress`, `data: <WorkspaceProgressResponse JSON>`)

---

## 5. Summary, Evidence Ledger & Contradictions
- **`POST /workspaces/{workspace_id}/summary`** — Body (optional): `{"document_ids": ["..."], "max_map_items": 15, "tree_reduce_fanout": 6}` → `200 OK` (`WorkspaceSummaryResponse` with `executive_overview`, `key_findings`, `important_facts`, `contradictions`, `limitations`, `citations`, `complete_coverage`, `map_batches`, `reduce_levels`, `failed_batches`, `api_requests`, `latency_ms`)
- **`GET /workspaces/{workspace_id}/evidence?document_id=...&fact_type=...&limit=50&offset=0`** → `200 OK` (`{"workspace_id", "total", "limit", "offset", "items"}`)
- **`GET /workspaces/{workspace_id}/contradictions?classification=...&limit=50&offset=0`** → `200 OK` (`{"workspace_id", "total", "limit", "offset", "items"}`)

---

## 6. Hybrid Search & Cited Q&A
- **`POST /workspaces/{workspace_id}/search`** — Body: `{"query": "...", "document_ids": ["..."], "candidate_limit": 20, "top_k": 10}` → `200 OK` (`HybridSearchResponse` with `results`, `semantic_count`, `keyword_count`, `partial`, `total_latency_ms`)
- **`POST /workspaces/{workspace_id}/qa`** — Body: `{"query": "...", "document_ids": ["..."], "candidate_limit": 20, "top_k": 10}` → `200 OK`:
  ```json
  {
    "workspace_id": "11111111-1111-1111-1111-111111111111",
    "query": "How many business days are required for force majeure notice?",
    "answer": "Written notice is required within 15 business days.",
    "claims": [
      { "claim": "Written notice is required within 15 business days.", "citation_ids": [1], "verified": true }
    ],
    "citations": [
      {
        "citation_id": 1,
        "source_id": "S1",
        "document_id": "22222222-2222-2222-2222-222222222222",
        "filename": "annual_2024.pdf",
        "page": 15,
        "block_id": "block_015",
        "bbox": [50.0, 100.0, 480.0, 140.0],
        "sheet_name": null,
        "row_range": null,
        "supporting_excerpt": "written notice within 15 business days"
      }
    ],
    "insufficient_evidence": false,
    "partial_retrieval": false,
    "rejected_citations": 0,
    "unsupported_claims": 0,
    "retrieval_latency_ms": 1025.5,
    "generation_latency_ms": 2249.2,
    "total_latency_ms": 3274.9,
    "api_requests": 1
  }
  ```

