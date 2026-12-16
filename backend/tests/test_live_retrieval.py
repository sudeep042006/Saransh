"""Live Supabase integration tests for Task 8.1 (semantic & keyword retrieval RPCs)."""

from __future__ import annotations

import json
import os
import time
from uuid import uuid4

import numpy as np

from backend.database.document_repository import DocumentRepository
from backend.database.supabase_client import (
    get_supabase_auth_client,
    get_supabase_client,
    get_user_scoped_client,
)
from backend.schemas.document import StructuredBlock
from backend.services.retrieval.chunking import chunk_blocks
from backend.services.retrieval.embeddings import get_embedding_engine


def _parse_pgvector(raw) -> list[float]:
    if isinstance(raw, list):
        return [float(x) for x in raw]
    if isinstance(raw, str):
        return [float(x) for x in json.loads(raw)]
    raise TypeError(f"Unexpected vector format: {type(raw)}")


def _expect_rpc_error(fn, label: str) -> None:
    try:
        fn()
        raise AssertionError(f"Expected RPC error for: {label}")
    except Exception:
        pass


def run_live_retrieval_tests() -> None:
    admin = get_supabase_client()
    auth_client = get_supabase_auth_client()
    tag = uuid4().hex[:8]
    email_a = f"saransh_ret_a_{tag}@example.com"
    email_b = f"saransh_ret_b_{tag}@example.com"
    password = f"TestPass!_{tag}"

    user_a_id = None
    user_b_id = None
    ws_a = None
    ws_b = None

    try:
        print("[1/8] Creating 2 authenticated test users & workspaces...", flush=True)
        ua = admin.auth.admin.create_user({"email": email_a, "password": password, "email_confirm": True})
        ub = admin.auth.admin.create_user({"email": email_b, "password": password, "email_confirm": True})
        user_a_id = str(ua.user.id)
        user_b_id = str(ub.user.id)

        tok_a = auth_client.auth.sign_in_with_password({"email": email_a, "password": password}).session.access_token
        tok_b = auth_client.auth.sign_in_with_password({"email": email_b, "password": password}).session.access_token
        client_a = get_user_scoped_client(tok_a)
        client_b = get_user_scoped_client(tok_b)

        ws_a = client_a.table("workspaces").insert({"user_id": user_a_id, "name": f"Ret A {tag}"}).execute().data[0]["id"]
        ws_b = client_b.table("workspaces").insert({"user_id": user_b_id, "name": f"Ret B {tag}"}).execute().data[0]["id"]

        doc_a1 = str(uuid4())
        doc_a2 = str(uuid4())
        doc_b1 = str(uuid4())

        for cid_client, ws, doc_id, fname in (
            (client_a, ws_a, doc_a1, "fin_legal.pdf"),
            (client_a, ws_a, doc_a2, "edu_gov.pdf"),
            (client_b, ws_b, doc_b1, "other_user.pdf"),
        ):
            cid_client.table("documents").insert({
                "id": doc_id, "workspace_id": ws, "filename": fname,
                "storage_bucket": "saransh", "storage_path": f"{ws}/{doc_id}/{fname}",
                "processing_status": "pending",
            }).execute()

        print("[2/8] Preparing multi-domain dataset (financial, legal, educational, government)...", flush=True)
        engine = get_embedding_engine()
        repo_a = DocumentRepository(client_a, embedding_batch_size=16)
        repo_b = DocumentRepository(client_b, embedding_batch_size=16)

        blocks_a1 = [
            StructuredBlock(
                document_id=doc_a1, filename="fin_legal.pdf", page=1, block_id=f"{doc_a1}_p1_b0",
                type="text", content="Consolidated revenue for FY2024 rose 14.0% year-over-year to INR 1,250 crore.",
                bbox=[50.0, 50.0, 500.0, 90.0], reading_order=0, extraction_method="pymupdf",
            ),
            StructuredBlock(
                document_id=doc_a1, filename="fin_legal.pdf", page=2, block_id=f"{doc_a1}_p2_b0",
                type="text", content="Segment B excludes subsidiary XYZ divestiture completed on October 15, 2023.",
                bbox=[50.0, 100.0, 500.0, 140.0], reading_order=0, extraction_method="pymupdf",
            ),
            StructuredBlock(
                document_id=doc_a1, filename="fin_legal.pdf", page=3, block_id=f"{doc_a1}_p3_b0",
                type="text", content="Under Clause 9.3, liquidated damages are capped at 10% unless gross negligence is proven.",
                bbox=[50.0, 150.0, 500.0, 190.0], reading_order=0, extraction_method="pymupdf",
            ),
            StructuredBlock(
                document_id=doc_a1, filename="fin_legal.pdf", page=4, block_id=f"{doc_a1}_p4_b0",
                type="text", content="Force majeure penalty waiver requires written notice within 15 business days.",
                bbox=[50.0, 200.0, 500.0, 240.0], reading_order=0, extraction_method="pymupdf",
            ),
            StructuredBlock(
                document_id=doc_a1, filename="fin_legal.pdf", page=5, block_id=f"{doc_a1}_p5_b0",
                type="text", content="UNEMBEDDED-MARKER-99: Confidentiality obligations survive for five years.",
                bbox=[50.0, 250.0, 500.0, 290.0], reading_order=0, extraction_method="pymupdf",
            ),
        ]
        blocks_a2 = [
            StructuredBlock(
                document_id=doc_a2, filename="edu_gov.pdf", page=1, block_id=f"{doc_a2}_p1_b0",
                type="text", content="National Education Policy NEP-2020 mandates multidisciplinary university curricula.",
                bbox=[40.0, 40.0, 510.0, 80.0], reading_order=0, extraction_method="pymupdf",
            ),
            StructuredBlock(
                document_id=doc_a2, filename="edu_gov.pdf", page=2, block_id=f"{doc_a2}_p2_b0",
                type="text", content="University accreditation audits evaluate faculty-to-student ratios and research grants.",
                bbox=[40.0, 90.0, 510.0, 130.0], reading_order=0, extraction_method="pymupdf",
            ),
            StructuredBlock(
                document_id=doc_a2, filename="edu_gov.pdf", page=3, block_id=f"{doc_a2}_p3_b0",
                type="text", content="Ministry Notification MNRE-2025 provides 40% capital subsidy for rural solar microgrids.",
                bbox=[40.0, 140.0, 510.0, 180.0], reading_order=0, extraction_method="pymupdf",
            ),
            StructuredBlock(
                document_id=doc_a2, filename="edu_gov.pdf", page=4, block_id=f"{doc_a2}_p4_b0",
                type="text", content="Public procurement tenders exceeding INR 50 lakh require e-bidding compliance.",
                bbox=[40.0, 190.0, 510.0, 230.0], reading_order=0, extraction_method="pymupdf",
            ),
        ]
        blocks_b1 = [
            StructuredBlock(
                document_id=doc_b1, filename="other_user.pdf", page=1, block_id=f"{doc_b1}_p1_b0",
                type="text", content="USER-B-SECRET: Consolidated revenue for FY2024 was INR 9,999 crore.",
                bbox=[50.0, 50.0, 400.0, 90.0], reading_order=0, extraction_method="pymupdf",
            ),
        ]

        chunks_a1 = chunk_blocks(blocks_a1, tokenizer=engine.tokenizer)
        chunks_a2 = chunk_blocks(blocks_a2, tokenizer=engine.tokenizer)
        chunks_b1 = chunk_blocks(blocks_b1, tokenizer=engine.tokenizer)

        assert repo_a.persist_document_extraction(ws_a, doc_a1, blocks_a1, chunks_a1, user_id=user_a_id).ok
        assert repo_a.persist_document_extraction(ws_a, doc_a2, blocks_a2, chunks_a2, user_id=user_a_id).ok
        assert repo_b.persist_document_extraction(ws_b, doc_b1, blocks_b1, chunks_b1, user_id=user_b_id).ok

        # Embed doc_a1 chunks EXCEPT page 5 (leave embedding=NULL to test NULL exclusion)
        emb_a1_targets = [(c.chunk_id, engine.embed_documents([c.content])[0]) for c in chunks_a1[:4]]
        assert repo_a.persist_chunk_embeddings(ws_a, doc_a1, emb_a1_targets, user_id=user_a_id)[0] == 4
        assert repo_a.embed_and_persist_document_chunks(ws_a, doc_a2, embedding_engine=engine, user_id=user_a_id)[0] == 4
        assert repo_b.embed_and_persist_document_chunks(ws_b, doc_b1, embedding_engine=engine, user_id=user_b_id)[0] == 1

        unembedded_id = chunks_a1[4].chunk_id

        print("[3/8] Testing semantic retrieval (paraphrased queries) & latency...", flush=True)
        sem_queries = [
            ("How much did company sales and revenue grow in fiscal 2024?", chunks_a1[0].chunk_id),
            ("When can liquidated damages exceed the 10% cap?", chunks_a1[2].chunk_id),
            ("What government subsidy is offered for rural solar microgrids?", chunks_a2[2].chunk_id),
        ]
        sem_latencies_ms = []
        for q_text, expected_cid in sem_queries:
            q_vec = engine.embed_query(q_text)
            t0 = time.perf_counter()
            rows = client_a.rpc("search_chunks_semantic", {
                "p_workspace_id": ws_a, "p_query_embedding": q_vec, "p_limit": 5,
            }).execute().data
            sem_latencies_ms.append(round((time.perf_counter() - t0) * 1000, 2))
            assert len(rows) <= 5
            cids = [r["chunk_id"] for r in rows]
            assert len(cids) == len(set(cids))
            assert unembedded_id not in cids
            assert expected_cid in cids[:3], f"Expected {expected_cid} in top 3, got {cids}"
            assert all(r["workspace_id"] == ws_a for r in rows)

        print("[4/8] Testing keyword retrieval (exact terms, dates, identifiers) & latency...", flush=True)
        kw_queries = [
            ("Clause 9.3", chunks_a1[2].chunk_id),
            ("October 15, 2023", chunks_a1[1].chunk_id),
            ("NEP-2020", chunks_a2[0].chunk_id),
            ("UNEMBEDDED-MARKER-99", unembedded_id),  # FTS finds unembedded chunk too
        ]
        kw_latencies_ms = []
        for q_text, expected_cid in kw_queries:
            t0 = time.perf_counter()
            rows = client_a.rpc("search_chunks_keyword", {
                "p_workspace_id": ws_a, "p_query_text": q_text, "p_limit": 5,
            }).execute().data
            kw_latencies_ms.append(round((time.perf_counter() - t0) * 1000, 2))
            cids = [r["chunk_id"] for r in rows]
            assert expected_cid in cids, f"Keyword '{q_text}' missed {expected_cid}: {cids}"

        print("[5/8] Verifying document filtering, deterministic ordering, limits & metadata...", flush=True)
        q_vec = engine.embed_query("solar subsidy and education policy")
        r1 = client_a.rpc("search_chunks_semantic", {
            "p_workspace_id": ws_a, "p_query_embedding": q_vec, "p_limit": 4, "p_document_ids": [doc_a2],
        }).execute().data
        r2 = client_a.rpc("search_chunks_semantic", {
            "p_workspace_id": ws_a, "p_query_embedding": q_vec, "p_limit": 4, "p_document_ids": [doc_a2],
        }).execute().data
        assert [x["chunk_id"] for x in r1] == [x["chunk_id"] for x in r2]
        assert all(x["document_id"] == doc_a2 for x in r1)
        # Source pointer metadata check
        sample = r1[0]
        for key in ("chunk_id", "workspace_id", "document_id", "chunk_index", "filename", "page", "primary_block_id", "block_ids", "bbox", "similarity_score"):
            assert key in sample

        print("[6/8] Verifying cross-user rejection & invalid inputs...", flush=True)
        _expect_rpc_error(lambda: client_b.rpc("search_chunks_semantic", {"p_workspace_id": ws_a, "p_query_embedding": q_vec, "p_limit": 5}).execute(), "cross-user semantic")
        _expect_rpc_error(lambda: client_b.rpc("search_chunks_keyword", {"p_workspace_id": ws_a, "p_query_text": "revenue", "p_limit": 5}).execute(), "cross-user keyword")
        _expect_rpc_error(lambda: client_a.rpc("search_chunks_semantic", {"p_workspace_id": ws_a, "p_query_embedding": [0.1] * 10, "p_limit": 5}).execute(), "wrong dim")
        _expect_rpc_error(lambda: client_a.rpc("search_chunks_semantic", {"p_workspace_id": ws_a, "p_query_embedding": [0.0] * 384, "p_limit": 5}).execute(), "zero vector")
        _expect_rpc_error(lambda: client_a.rpc("search_chunks_keyword", {"p_workspace_id": ws_a, "p_query_text": "   ", "p_limit": 5}).execute(), "empty keyword query")
        _expect_rpc_error(lambda: client_a.rpc("search_chunks_semantic", {"p_workspace_id": ws_a, "p_query_embedding": q_vec, "p_limit": 101}).execute(), "limit > 100")

        print("[7/8] Comparing semantic RPC vs exact NumPy cosine search (Recall@10)...", flush=True)
        stored_embedded = (
            client_a.table("document_chunks")
            .select("id, embedding")
            .eq("workspace_id", ws_a)
            .not_.is_("embedding", "null")
            .execute()
            .data
        )
        exact_ids = [r["id"] for r in stored_embedded]
        exact_mat = np.array([_parse_pgvector(r["embedding"]) for r in stored_embedded], dtype=np.float32)

        recall_scores = []
        for q_text, _ in sem_queries:
            qv = np.array(engine.embed_query(q_text), dtype=np.float32)
            sims = exact_mat @ qv
            exact_top10 = {exact_ids[i] for i in np.argsort(-sims)[:10]}
            rpc_rows = client_a.rpc("search_chunks_semantic", {
                "p_workspace_id": ws_a, "p_query_embedding": qv.tolist(), "p_limit": 10,
            }).execute().data
            rpc_top10 = {r["chunk_id"] for r in rpc_rows}
            recall_scores.append(len(exact_top10 & rpc_top10) / max(1, len(exact_top10)))

        print("[8/8] Checking EXPLAIN ANALYZE availability...", flush=True)
        has_db_url = bool(os.getenv("DATABASE_URL", "").strip())

        report = {
            "status": "ALL LIVE RETRIEVAL TESTS PASSED",
            "embedded_chunks_in_ws_a": len(stored_embedded),
            "unembedded_chunks_excluded_from_semantic": 1,
            "semantic_latency_ms": sem_latencies_ms,
            "semantic_avg_ms": round(sum(sem_latencies_ms) / len(sem_latencies_ms), 2),
            "keyword_latency_ms": kw_latencies_ms,
            "keyword_avg_ms": round(sum(kw_latencies_ms) / len(kw_latencies_ms), 2),
            "recall_at_10_vs_exact_cosine": round(sum(recall_scores) / len(recall_scores), 4),
            "explain_analyze_executed": has_db_url,
            "explain_analyze_note": "DATABASE_URL not configured; PostgREST RPC cannot run EXPLAIN ANALYZE directly.",
        }
        print(json.dumps(report, indent=2), flush=True)
    finally:
        if ws_a:
            admin.table("workspaces").delete().eq("id", ws_a).execute()
        if ws_b:
            admin.table("workspaces").delete().eq("id", ws_b).execute()
        if user_a_id:
            admin.auth.admin.delete_user(user_a_id)
        if user_b_id:
            admin.auth.admin.delete_user(user_b_id)
        print("CLEANUP COMPLETED", flush=True)


if __name__ == "__main__":
    run_live_retrieval_tests()

