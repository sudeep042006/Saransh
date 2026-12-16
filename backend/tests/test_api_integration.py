"""Unit and live integration tests for Task 12 (API routes + multi-level tree reduction)."""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

from fastapi.testclient import TestClient

from backend.database.document_repository import DocumentRepository
from backend.database.evidence_repository import EvidenceRepository
from backend.database.supabase_client import (
    delete_from_storage,
    get_supabase_auth_client,
    get_supabase_client,
    get_user_scoped_client,
)
from backend.main import app
from backend.schemas.document import StructuredBlock
from backend.schemas.evidence import EvidenceFact, deterministic_fact_id
from backend.services.intelligence.contradiction import detect_contradictions
from backend.services.intelligence.summarizer import (
    MapSummaryLLMOutput,
    ReduceSummaryLLMOutput,
    summarize_workspace,
)
from backend.services.providers.llm_router import LLMStructuredResponse
from backend.services.retrieval.chunking import chunk_blocks
from backend.services.retrieval.embeddings import get_embedding_engine


def test_unit_multi_level_tree_reduction_and_unauth():
    # 1. Multi-level tree reduction: 14 facts, max_map_items=1, fanout=3 -> 14 -> 5 -> 2 -> final reduce (3 levels)
    ws = str(uuid4())
    d1 = str(uuid4())
    facts = [
        EvidenceFact(
            id=deterministic_fact_id(d1, f"b{i}", "metric", f"Metric {i} value was {100 + i} crore."),
            workspace_id=ws, document_id=d1, block_id=f"b{i}", filename="big.pdf", page=i + 1,
            bbox=[50.0, 50.0, 400.0, 80.0], fact_type="metric", entity="Acme", metric=f"m{i}",
            numeric_value=float(100 + i), raw_value=f"{100 + i} crore", unit="crore",
            statement=f"Metric {i} value was {100 + i} crore.", supporting_excerpt=f"{100 + i} crore",
        )
        for i in range(14)
    ]

    class TreeRouter:
        def __init__(self):
            self.calls = 0

        async def generate_structured(self, prompt, schema, **kw):
            self.calls += 1
            if schema is MapSummaryLLMOutput:
                return LLMStructuredResponse(
                    parsed=MapSummaryLLMOutput(
                        important_facts=[{"text": "Metric 0 value was 100 crore.", "source_ids": ["S1"]}]
                    ),
                    raw_text="{}", provider="gemini", model="mock", latency_ms=2.0,
                )
            return LLMStructuredResponse(
                parsed=ReduceSummaryLLMOutput(
                    executive_overview="Tree reduced summary across 14 batches.",
                    important_facts=[{"text": "Metric 0 value was 100 crore.", "source_ids": ["S1"]}],
                ),
                raw_text="{}", provider="gemini", model="mock", latency_ms=2.0,
            )

    res = asyncio.run(
        summarize_workspace(
            workspace_id=ws,
            facts=facts,
            blocks=[],
            contradictions=[],
            llm_router=TreeRouter(),
            max_map_items=1,
            tree_reduce_fanout=3,
            max_concurrency=4,
        )
    )
    assert res.map_batches == 14
    assert res.reduce_levels == 3  # 14 -> 5 (L1) -> 2 (L2) -> final (L3)
    assert res.api_requests == 14 + 5 + 2 + 1
    assert res.complete_coverage is True
    assert len(res.citations) == 1

    # 2. Unauthenticated checks on all new endpoints
    tc = TestClient(app)
    r_ws, r_doc = uuid4(), uuid4()
    assert tc.get(f"/workspaces/{r_ws}/progress").status_code == 401
    assert tc.get(f"/workspaces/{r_ws}/documents/{r_doc}/progress").status_code == 401
    assert tc.get(f"/workspaces/{r_ws}/documents/{r_doc}/preview").status_code == 401
    assert tc.post(f"/workspaces/{r_ws}/documents/process").status_code == 401
    assert tc.post(f"/workspaces/{r_ws}/summary").status_code == 401
    assert tc.get(f"/workspaces/{r_ws}/evidence").status_code == 401
    assert tc.get(f"/workspaces/{r_ws}/contradictions").status_code == 401
    assert tc.post(f"/workspaces/{r_ws}/search", json={"query": "x"}).status_code == 401
    assert tc.post(f"/workspaces/{r_ws}/qa", json={"query": "x"}).status_code == 401


def run_live_api_integration_tests():
    admin = get_supabase_client()
    auth_client = get_supabase_auth_client()
    tc = TestClient(app)

    tag = uuid4().hex[:8]
    email_a = f"saransh_api_a_{tag}@example.com"
    email_b = f"saransh_api_b_{tag}@example.com"
    password = f"TestPass!_{tag}"
    user_a_id = None
    user_b_id = None
    ws_id = None
    storage_paths = []

    try:
        ua = admin.auth.admin.create_user({"email": email_a, "password": password, "email_confirm": True})
        ub = admin.auth.admin.create_user({"email": email_b, "password": password, "email_confirm": True})
        user_a_id = str(ua.user.id)
        user_b_id = str(ub.user.id)

        tok_a = auth_client.auth.sign_in_with_password({"email": email_a, "password": password}).session.access_token
        tok_b = auth_client.auth.sign_in_with_password({"email": email_b, "password": password}).session.access_token
        ha = {"Authorization": f"Bearer {tok_a}"}
        hb = {"Authorization": f"Bearer {tok_b}"}

        # 1. Create workspace & upload real PDF via API
        ws_id = tc.post("/workspaces", json={"name": f"API Int {tag}"}, headers=ha).json()["id"]
        up = tc.post(
            f"/workspaces/{ws_id}/documents",
            files=[("files", ("api_doc.pdf", b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n", "application/pdf"))],
            headers=ha,
        )
        assert up.status_code == 201, up.text
        doc_id = up.json()["uploaded"][0]["id"]
        storage_paths.append(up.json()["uploaded"][0]["storage_path"])

        # 2. Preview endpoint returns live signed URL
        prev = tc.get(f"/workspaces/{ws_id}/documents/{doc_id}/preview", headers=ha)
        assert prev.status_code == 200 and "signed_url" in prev.json()

        # 3. Process initiation reports 503 (Himanshu's pipeline not yet implemented) & 409 when active
        proc_503 = tc.post(f"/workspaces/{ws_id}/documents/process", headers=ha)
        assert proc_503.status_code == 503, proc_503.text

        admin.table("documents").update({"processing_status": "extracting"}).eq("id", doc_id).execute()
        proc_409 = tc.post(f"/workspaces/{ws_id}/documents/process", headers=ha)
        assert proc_409.status_code == 409, proc_409.text
        admin.table("documents").update({"processing_status": "completed", "progress_percent": 100}).eq("id", doc_id).execute()

        # 4. Progress endpoints
        ws_prog = tc.get(f"/workspaces/{ws_id}/progress", headers=ha)
        assert ws_prog.status_code == 200 and ws_prog.json()["completed"] == 1
        doc_prog = tc.get(f"/workspaces/{ws_id}/documents/{doc_id}/progress", headers=ha)
        assert doc_prog.status_code == 200 and doc_prog.json()["progress_percent"] == 100

        # 5. Seed blocks, chunks, embeddings, facts, contradictions for API route verification
        client_a = get_user_scoped_client(tok_a)
        engine = get_embedding_engine()
        blocks = [
            StructuredBlock(document_id=doc_id, filename="api_doc.pdf", page=1, block_id=f"{doc_id}_p1_b0", type="text", content="Consolidated revenue for FY2024 was INR 1,250 crore.", bbox=[50.0, 50.0, 450.0, 90.0], reading_order=0, extraction_method="pymupdf"),
            StructuredBlock(document_id=doc_id, filename="api_doc.pdf", page=2, block_id=f"{doc_id}_p2_b0", type="text", content="Audited revenue for FY2024 was INR 1,180 crore.", bbox=[50.0, 100.0, 450.0, 140.0], reading_order=0, extraction_method="pymupdf"),
        ]
        chunks = chunk_blocks(blocks, tokenizer=engine.tokenizer)
        doc_repo = DocumentRepository(client_a)
        assert doc_repo.persist_document_extraction(ws_id, doc_id, blocks, chunks, user_id=user_a_id).ok
        assert doc_repo.embed_and_persist_document_chunks(ws_id, doc_id, embedding_engine=engine, user_id=user_a_id)[0] == 2

        facts = [
            EvidenceFact(id=deterministic_fact_id(doc_id, blocks[0].block_id, "metric", "Consolidated revenue for FY2024 was INR 1,250 crore."), workspace_id=ws_id, document_id=doc_id, block_id=blocks[0].block_id, filename="api_doc.pdf", page=1, bbox=blocks[0].bbox, fact_type="metric", entity="Acme", metric="revenue", numeric_value=1250.0, raw_value="INR 1,250 crore", unit="INR crore", reporting_period="FY2024", statement="Consolidated revenue for FY2024 was INR 1,250 crore.", supporting_excerpt="INR 1,250 crore"),
            EvidenceFact(id=deterministic_fact_id(doc_id, blocks[1].block_id, "metric", "Audited revenue for FY2024 was INR 1,180 crore."), workspace_id=ws_id, document_id=doc_id, block_id=blocks[1].block_id, filename="api_doc.pdf", page=2, bbox=blocks[1].bbox, fact_type="metric", entity="Acme", metric="revenue", numeric_value=1180.0, raw_value="INR 1,180 crore", unit="INR crore", reporting_period="FY2024", statement="Audited revenue for FY2024 was INR 1,180 crore.", supporting_excerpt="INR 1,180 crore"),
        ]
        ev_repo = EvidenceRepository(client_a)
        assert ev_repo.persist_facts(ws_id, doc_id, facts, user_id=user_a_id)[0] == 2
        assert asyncio.run(detect_contradictions(workspace_id=ws_id, facts=facts, evidence_repo=ev_repo, user_id=user_a_id)).contradictions_found == 1

        # 6. Evidence, Contradictions, Search, QA, Summary APIs
        ev_res = tc.get(f"/workspaces/{ws_id}/evidence?limit=1&offset=0", headers=ha)
        assert ev_res.status_code == 200 and ev_res.json()["total"] == 2 and len(ev_res.json()["items"]) == 1

        con_res = tc.get(f"/workspaces/{ws_id}/contradictions", headers=ha)
        assert con_res.status_code == 200 and con_res.json()["total"] == 1

        srch_res = tc.post(f"/workspaces/{ws_id}/search", json={"query": "FY2024 revenue"}, headers=ha)
        assert srch_res.status_code == 200 and len(srch_res.json()["results"]) >= 1

        qa_res = tc.post(f"/workspaces/{ws_id}/qa", json={"query": "What was consolidated revenue for FY2024?"}, headers=ha)
        assert qa_res.status_code == 200 and len(qa_res.json()["citations"]) >= 1

        sum_res = tc.post(f"/workspaces/{ws_id}/summary", json={}, headers=ha)
        assert sum_res.status_code == 200 and len(sum_res.json()["citations"]) >= 1

        # 7. Cross-user isolation (User B)
        assert tc.get(f"/workspaces/{ws_id}/progress", headers=hb).status_code == 404
        assert tc.get(f"/workspaces/{ws_id}/evidence", headers=hb).status_code == 404
        assert tc.post(f"/workspaces/{ws_id}/search", json={"query": "revenue"}, headers=hb).status_code == 404

        print(json.dumps({
            "status": "ALL LIVE API INTEGRATION TESTS PASSED",
            "qa_latency_ms": qa_res.json()["total_latency_ms"],
            "summary_latency_ms": sum_res.json()["latency_ms"],
            "process_status_when_pipeline_missing": proc_503.status_code,
            "process_status_when_duplicate_active": proc_409.status_code,
        }, indent=2), flush=True)
    finally:
        if storage_paths:
            delete_from_storage(admin, storage_paths)
        if ws_id:
            admin.table("workspaces").delete().eq("id", ws_id).execute()
        if user_a_id:
            admin.auth.admin.delete_user(user_a_id)
        if user_b_id:
            admin.auth.admin.delete_user(user_b_id)
        print("CLEANUP COMPLETED", flush=True)


if __name__ == "__main__":
    test_unit_multi_level_tree_reduction_and_unauth()
    print("ALL TASK 12 UNIT TESTS PASSED")
    run_live_api_integration_tests()

