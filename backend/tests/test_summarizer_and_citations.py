"""Unit and live Supabase/LLM tests for Task 11 (summarizer & citations)."""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

from backend.database.document_repository import DocumentRepository
from backend.database.evidence_repository import EvidenceRepository
from backend.database.supabase_client import (
    get_supabase_auth_client,
    get_supabase_client,
    get_user_scoped_client,
)
from backend.schemas.document import StructuredBlock
from backend.schemas.evidence import EvidenceFact, deterministic_fact_id
from backend.services.intelligence.citations import (
    build_source_map_from_facts_and_blocks,
    validate_and_resolve_citations,
)
from backend.services.intelligence.contradiction import detect_contradictions
from backend.services.intelligence.summarizer import (
    MapSummaryLLMOutput,
    ReduceSummaryLLMOutput,
    answer_question,
    summarize_workspace,
)
from backend.services.providers.llm_router import LLMStructuredResponse, get_llm_router
from backend.services.retrieval.chunking import chunk_blocks
from backend.services.retrieval.embeddings import get_embedding_engine


def test_unit_citation_validation_and_map_reduce():
    ws = str(uuid4())
    d1 = str(uuid4())
    facts = [
        EvidenceFact(
            id=deterministic_fact_id(d1, "b1", "metric", "Revenue was INR 1,250 crore in FY2024."),
            workspace_id=ws, document_id=d1, block_id="b1", filename="report.pdf", page=12,
            bbox=[50.0, 50.0, 400.0, 90.0], fact_type="metric", entity="Acme", metric="revenue",
            numeric_value=1250.0, raw_value="INR 1,250 crore", unit="INR crore", reporting_period="FY2024",
            statement="Revenue was INR 1,250 crore in FY2024.", supporting_excerpt="INR 1,250 crore in FY2024",
        )
    ]
    smap = build_source_map_from_facts_and_blocks(facts)
    val = validate_and_resolve_citations(
        [
            ("Acme revenue reached INR 1,250 crore in FY2024.", ["S1", "S999"]),  # S999 fabricated
            ("Unrelated claim about 999 billion USD.", ["S1"]),  # unsupported number
        ],
        smap,
    )
    assert val.rejected_citations == 2
    assert val.unsupported_claims == 1
    assert val.claims[0].verified is True and val.claims[0].citation_ids == [1]
    assert val.claims[1].verified is False and val.claims[1].citation_ids == []
    assert val.citations[0].page == 12 and val.citations[0].bbox == [50.0, 50.0, 400.0, 90.0]

    # Insufficient evidence when empty
    empty_sum = asyncio.run(summarize_workspace(workspace_id=ws, facts=[], blocks=[]))
    assert empty_sum.insufficient_evidence is True and empty_sum.api_requests == 0

    # Mocked Map-Reduce with 1 batch failure
    class FlakyMapRouter:
        def __init__(self):
            self.n = 0

        async def generate_structured(self, prompt, schema, **kw):
            self.n += 1
            if schema is MapSummaryLLMOutput:
                return LLMStructuredResponse(
                    parsed=MapSummaryLLMOutput(
                        important_facts=[{"text": "Revenue was INR 1,250 crore in FY2024.", "source_ids": ["S1"]}]
                    ),
                    raw_text="{}", provider="gemini", model="mock", latency_ms=5.0,
                )
            return LLMStructuredResponse(
                parsed=ReduceSummaryLLMOutput(
                    executive_overview="Acme revenue was INR 1,250 crore.",
                    important_facts=[{"text": "Revenue was INR 1,250 crore in FY2024.", "source_ids": ["S1"]}],
                ),
                raw_text="{}", provider="gemini", model="mock", latency_ms=5.0,
            )

    res = asyncio.run(
        summarize_workspace(
            workspace_id=ws,
            facts=facts,
            blocks=[],
            contradictions=[],
            llm_router=FlakyMapRouter(),
        )
    )
    assert res.complete_coverage is True
    assert len(res.citations) == 1 and res.important_facts[0].verified is True


def run_live_task11_tests():
    admin = get_supabase_client()
    auth_client = get_supabase_auth_client()
    tag = uuid4().hex[:8]
    email = f"saransh_sum_{tag}@example.com"
    password = f"TestPass!_{tag}"
    user_id = None
    ws_id = None

    try:
        u = admin.auth.admin.create_user({"email": email, "password": password, "email_confirm": True})
        user_id = str(u.user.id)
        tok = auth_client.auth.sign_in_with_password({"email": email, "password": password}).session.access_token
        client = get_user_scoped_client(tok)

        ws_id = client.table("workspaces").insert({"user_id": user_id, "name": f"Sum WS {tag}"}).execute().data[0]["id"]
        doc_a = str(uuid4())
        doc_b = str(uuid4())
        for d, fn in ((doc_a, "annual_2024.pdf"), (doc_b, "audit_2024.pdf")):
            client.table("documents").insert({
                "id": d, "workspace_id": ws_id, "filename": fn,
                "storage_bucket": "saransh", "storage_path": f"{ws_id}/{d}/{fn}",
                "processing_status": "pending",
            }).execute()

        blocks_a = [
            StructuredBlock(document_id=doc_a, filename="annual_2024.pdf", page=12, block_id=f"{doc_a}_p12_b0", type="text", content="Consolidated revenue for FY2024 was INR 1,250 crore.", bbox=[50.0, 50.0, 450.0, 90.0], reading_order=0, extraction_method="pymupdf"),
            StructuredBlock(document_id=doc_a, filename="annual_2024.pdf", page=15, block_id=f"{doc_a}_p15_b0", type="text", content="Force majeure penalty waiver requires written notice within 15 business days.", bbox=[50.0, 100.0, 480.0, 140.0], reading_order=0, extraction_method="pymupdf"),
        ]
        blocks_b = [
            StructuredBlock(document_id=doc_b, filename="audit_2024.pdf", page=48, block_id=f"{doc_b}_p48_b0", type="text", content="Audited revenue for FY2024 was INR 1,180 crore.", bbox=[40.0, 60.0, 440.0, 100.0], reading_order=0, extraction_method="pymupdf"),
        ]

        engine = get_embedding_engine()
        doc_repo = DocumentRepository(client, embedding_batch_size=16)
        chunks_a = chunk_blocks(blocks_a, tokenizer=engine.tokenizer)
        chunks_b = chunk_blocks(blocks_b, tokenizer=engine.tokenizer)

        assert doc_repo.persist_document_extraction(ws_id, doc_a, blocks_a, chunks_a, user_id=user_id).ok
        assert doc_repo.persist_document_extraction(ws_id, doc_b, blocks_b, chunks_b, user_id=user_id).ok
        assert doc_repo.embed_and_persist_document_chunks(ws_id, doc_a, embedding_engine=engine, user_id=user_id)[0] == 2
        assert doc_repo.embed_and_persist_document_chunks(ws_id, doc_b, embedding_engine=engine, user_id=user_id)[0] == 1

        facts = [
            EvidenceFact(id=deterministic_fact_id(doc_a, blocks_a[0].block_id, "metric", "Consolidated revenue for FY2024 was INR 1,250 crore."), workspace_id=ws_id, document_id=doc_a, block_id=blocks_a[0].block_id, filename="annual_2024.pdf", page=12, bbox=blocks_a[0].bbox, fact_type="metric", entity="Acme", metric="revenue", numeric_value=1250.0, raw_value="INR 1,250 crore", unit="INR crore", reporting_period="FY2024", statement="Consolidated revenue for FY2024 was INR 1,250 crore.", supporting_excerpt="INR 1,250 crore"),
            EvidenceFact(id=deterministic_fact_id(doc_a, blocks_a[1].block_id, "obligation", "Force majeure penalty waiver requires written notice within 15 business days."), workspace_id=ws_id, document_id=doc_a, block_id=blocks_a[1].block_id, filename="annual_2024.pdf", page=15, bbox=blocks_a[1].bbox, fact_type="obligation", entity="Counterparty", metric="force_majeure_notice", statement="Force majeure penalty waiver requires written notice within 15 business days.", supporting_excerpt="within 15 business days"),
            EvidenceFact(id=deterministic_fact_id(doc_b, blocks_b[0].block_id, "metric", "Audited revenue for FY2024 was INR 1,180 crore."), workspace_id=ws_id, document_id=doc_b, block_id=blocks_b[0].block_id, filename="audit_2024.pdf", page=48, bbox=blocks_b[0].bbox, fact_type="metric", entity="Acme", metric="revenue", numeric_value=1180.0, raw_value="INR 1,180 crore", unit="INR crore", reporting_period="FY2024", statement="Audited revenue for FY2024 was INR 1,180 crore.", supporting_excerpt="INR 1,180 crore"),
        ]
        ev_repo = EvidenceRepository(client)
        assert ev_repo.persist_facts(ws_id, doc_a, facts[:2], user_id=user_id)[0] == 2
        assert ev_repo.persist_facts(ws_id, doc_b, facts[2:], user_id=user_id)[0] == 1

        router = get_llm_router()
        con_rep = asyncio.run(detect_contradictions(workspace_id=ws_id, facts=facts, llm_router=router, evidence_repo=ev_repo, user_id=user_id))
        assert con_rep.contradictions_found == 1

        # 1. Comprehensive Map-Reduce Summary
        sum_resp = asyncio.run(summarize_workspace(workspace_id=ws_id, client=client, llm_router=router))
        assert not sum_resp.insufficient_evidence
        assert sum_resp.complete_coverage is True
        assert sum_resp.total_facts_used == 3 and sum_resp.total_contradictions_used == 1
        assert len(sum_resp.citations) >= 1

        # 2. Targeted Q&A via Hybrid Retrieval
        qa_resp = asyncio.run(
            answer_question(
                workspace_id=ws_id,
                query="How many business days are required for force majeure notice?",
                client=client,
                embedding_engine=engine,
                llm_router=router,
            )
        )
        assert not qa_resp.insufficient_evidence
        assert "15" in qa_resp.answer
        assert len(qa_resp.citations) >= 1 and qa_resp.citations[0].page == 15

        print(json.dumps({
            "status": "ALL LIVE SUMMARIZER & CITATION TESTS PASSED",
            "summary_latency_ms": sum_resp.latency_ms,
            "summary_api_requests": sum_resp.api_requests,
            "summary_citations": len(sum_resp.citations),
            "summary_rejected_citations": sum_resp.rejected_citations,
            "qa_total_latency_ms": qa_resp.total_latency_ms,
            "qa_retrieval_ms": qa_resp.retrieval_latency_ms,
            "qa_generation_ms": qa_resp.generation_latency_ms,
            "qa_citations": len(qa_resp.citations),
        }, indent=2), flush=True)
    finally:
        if ws_id:
            admin.table("workspaces").delete().eq("id", ws_id).execute()
        if user_id:
            admin.auth.admin.delete_user(user_id)
        print("CLEANUP COMPLETED", flush=True)


if __name__ == "__main__":
    test_unit_citation_validation_and_map_reduce()
    print("ALL SUMMARIZER & CITATION UNIT TESTS PASSED")
    run_live_task11_tests()

