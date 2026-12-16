"""Live Supabase comparison: semantic-only vs keyword-only vs hybrid RRF."""

from __future__ import annotations

import asyncio
import json
from uuid import uuid4

from backend.auth.dependencies import AuthenticatedUser
from backend.database.document_repository import DocumentRepository
from backend.database.supabase_client import (
    get_supabase_auth_client,
    get_supabase_client,
    get_user_scoped_client,
)
from backend.schemas.document import StructuredBlock
from backend.services.retrieval.chunking import chunk_blocks
from backend.services.retrieval.embeddings import get_embedding_engine
from backend.services.retrieval.hybrid_search import HybridSearchAuthError, hybrid_search


def run_live_hybrid_tests() -> None:
    admin = get_supabase_client()
    auth_client = get_supabase_auth_client()
    tag = uuid4().hex[:8]
    email_a = f"saransh_hyb_a_{tag}@example.com"
    email_b = f"saransh_hyb_b_{tag}@example.com"
    password = f"TestPass!_{tag}"

    user_a_id = None
    user_b_id = None
    ws_a = None

    try:
        ua = admin.auth.admin.create_user({"email": email_a, "password": password, "email_confirm": True})
        ub = admin.auth.admin.create_user({"email": email_b, "password": password, "email_confirm": True})
        user_a_id = str(ua.user.id)
        user_b_id = str(ub.user.id)

        tok_a = auth_client.auth.sign_in_with_password({"email": email_a, "password": password}).session.access_token
        tok_b = auth_client.auth.sign_in_with_password({"email": email_b, "password": password}).session.access_token

        user_a = AuthenticatedUser(user_id=user_a_id, email=email_a, role="authenticated", access_token=tok_a)
        user_b = AuthenticatedUser(user_id=user_b_id, email=email_b, role="authenticated", access_token=tok_b)
        client_a = get_user_scoped_client(tok_a)

        ws_a = client_a.table("workspaces").insert({"user_id": user_a_id, "name": f"Hyb A {tag}"}).execute().data[0]["id"]
        doc_fin = str(uuid4())
        doc_law = str(uuid4())
        for d, fn in ((doc_fin, "fin.pdf"), (doc_law, "law.pdf")):
            client_a.table("documents").insert({
                "id": d, "workspace_id": ws_a, "filename": fn,
                "storage_bucket": "saransh", "storage_path": f"{ws_a}/{d}/{fn}",
                "processing_status": "pending",
            }).execute()

        engine = get_embedding_engine()
        repo_a = DocumentRepository(client_a, embedding_batch_size=16)

        blocks_fin = [
            StructuredBlock(
                document_id=doc_fin, filename="fin.pdf", page=1, block_id=f"{doc_fin}_p1_b0",
                type="text", content="Consolidated revenue for FY2024 grew 14% to INR 1,250 crore.",
                bbox=[50.0, 50.0, 500.0, 90.0], reading_order=0, extraction_method="pymupdf",
            ),
            StructuredBlock(
                document_id=doc_fin, filename="fin.pdf", page=2, block_id=f"{doc_fin}_p2_b0",
                type="text", content="Note 14 excludes subsidiary XYZ divestiture from Segment B.",
                bbox=[50.0, 100.0, 500.0, 140.0], reading_order=0, extraction_method="pymupdf",
            ),
        ]
        blocks_law = [
            StructuredBlock(
                document_id=doc_law, filename="law.pdf", page=1, block_id=f"{doc_law}_p1_b0",
                type="text", content="Under Clause 9.3, liquidated damages are capped at 10% except for gross negligence.",
                bbox=[50.0, 50.0, 500.0, 90.0], reading_order=0, extraction_method="pymupdf",
            ),
            StructuredBlock(
                document_id=doc_law, filename="law.pdf", page=2, block_id=f"{doc_law}_p2_b0",
                type="text", content="Notification MNRE-2025 grants 40% subsidy for rural solar microgrids.",
                bbox=[50.0, 100.0, 500.0, 140.0], reading_order=0, extraction_method="pymupdf",
            ),
        ]

        c_fin = chunk_blocks(blocks_fin, tokenizer=engine.tokenizer)
        c_law = chunk_blocks(blocks_law, tokenizer=engine.tokenizer)
        assert repo_a.persist_document_extraction(ws_a, doc_fin, blocks_fin, c_fin, user_id=user_a_id).ok
        assert repo_a.persist_document_extraction(ws_a, doc_law, blocks_law, c_law, user_id=user_a_id).ok
        assert repo_a.embed_and_persist_document_chunks(ws_a, doc_fin, embedding_engine=engine, user_id=user_a_id)[0] == 2
        assert repo_a.embed_and_persist_document_chunks(ws_a, doc_law, embedding_engine=engine, user_id=user_a_id)[0] == 2

        labeled_queries = [
            ("How much did sales and revenue grow in FY2024?", c_fin[0].chunk_id),
            ("Clause 9.3 liquidated damages cap", c_law[0].chunk_id),
            ("MNRE-2025 solar subsidy", c_law[1].chunk_id),
            ("subsidiary XYZ divestiture", c_fin[1].chunk_id),
        ]

        sem_top1, kw_top1, hyb_top1 = 0, 0, 0
        latencies = []

        for q, expected_cid in labeled_queries:
            resp = asyncio.run(
                hybrid_search(
                    workspace_id=ws_a,
                    query=q,
                    user=user_a,
                    embedding_engine=engine,
                    candidate_limit=20,
                    top_k=10,
                )
            )
            assert not resp.partial
            latencies.append(resp.total_latency_ms)

            if resp.results and resp.results[0].chunk_id == expected_cid:
                hyb_top1 += 1
            sem_best = min((r for r in resp.results if r.semantic_rank is not None), key=lambda r: r.semantic_rank, default=None)
            kw_best = min((r for r in resp.results if r.keyword_rank is not None), key=lambda r: r.keyword_rank, default=None)
            if sem_best and sem_best.chunk_id == expected_cid:
                sem_top1 += 1
            if kw_best and kw_best.chunk_id == expected_cid:
                kw_top1 += 1

        # Document filter check
        filtered = asyncio.run(
            hybrid_search(workspace_id=ws_a, query="revenue subsidy", user=user_a, embedding_engine=engine, document_ids=[doc_fin])
        )
        assert all(r.document_id == doc_fin for r in filtered.results)

        # Cross-user rejection check
        try:
            asyncio.run(hybrid_search(workspace_id=ws_a, query="revenue", user=user_b, embedding_engine=engine))
            raise AssertionError("Expected HybridSearchAuthError for cross-user access")
        except HybridSearchAuthError:
            pass

        print(json.dumps({
            "status": "ALL LIVE HYBRID RETRIEVAL TESTS PASSED",
            "queries": len(labeled_queries),
            "semantic_top1_hits": sem_top1,
            "keyword_top1_hits": kw_top1,
            "hybrid_rrf_top1_hits": hyb_top1,
            "hybrid_latencies_ms": latencies,
            "hybrid_avg_latency_ms": round(sum(latencies) / len(latencies), 2),
        }, indent=2), flush=True)
    finally:
        if ws_a:
            admin.table("workspaces").delete().eq("id", ws_a).execute()
        if user_a_id:
            admin.auth.admin.delete_user(user_a_id)
        if user_b_id:
            admin.auth.admin.delete_user(user_b_id)
        print("CLEANUP COMPLETED", flush=True)


if __name__ == "__main__":
    run_live_hybrid_tests()

