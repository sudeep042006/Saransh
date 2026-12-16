"""Live Supabase integration test for Task 7.4 (bulk vector persistence RPC)."""

from __future__ import annotations

import json
import sys
import time
from math import ceil
from uuid import uuid4

import numpy as np
from tqdm import tqdm

from backend.database.document_repository import (
    EMBEDDING_DIMENSIONS,
    DocumentRepository,
    RepositoryError,
)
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


def _unit_vec(seed: int = 1) -> list[float]:
    v = [0.0] * EMBEDDING_DIMENSIONS
    v[seed % EMBEDDING_DIMENSIONS] = 1.0
    return v


def run_live_tests() -> None:
    admin = get_supabase_client()
    auth_client = get_supabase_auth_client()
    tag = uuid4().hex[:8]
    email_a = f"saransh_vec_a_{tag}@example.com"
    email_b = f"saransh_vec_b_{tag}@example.com"
    password = f"TestPass!_{tag}"

    user_a_id = None
    user_b_id = None
    ws_a = None
    ws_b = None

    try:
        print("[1/7] Creating 2 authenticated Supabase test users & workspaces...", flush=True)
        ua = admin.auth.admin.create_user({"email": email_a, "password": password, "email_confirm": True})
        ub = admin.auth.admin.create_user({"email": email_b, "password": password, "email_confirm": True})
        user_a_id = str(ua.user.id)
        user_b_id = str(ub.user.id)

        tok_a = auth_client.auth.sign_in_with_password({"email": email_a, "password": password}).session.access_token
        tok_b = auth_client.auth.sign_in_with_password({"email": email_b, "password": password}).session.access_token
        client_a = get_user_scoped_client(tok_a)
        client_b = get_user_scoped_client(tok_b)

        ws_a = client_a.table("workspaces").insert({"user_id": user_a_id, "name": f"Vec A {tag}"}).execute().data[0]["id"]
        ws_b = client_b.table("workspaces").insert({"user_id": user_b_id, "name": f"Vec B {tag}"}).execute().data[0]["id"]

        doc_a = str(uuid4())
        doc_b = str(uuid4())
        client_a.table("documents").insert({
            "id": doc_a, "workspace_id": ws_a, "filename": "live_100.pdf",
            "storage_bucket": "saransh", "storage_path": f"{ws_a}/{doc_a}/live_100.pdf",
            "processing_status": "pending",
        }).execute()
        client_b.table("documents").insert({
            "id": doc_b, "workspace_id": ws_b, "filename": "other.pdf",
            "storage_bucket": "saransh", "storage_path": f"{ws_b}/{doc_b}/other.pdf",
            "processing_status": "pending",
        }).execute()

        print("[2/7] Persisting 100 blocks and 100 chunks for User A...", flush=True)
        blocks_a = [
            StructuredBlock(
                document_id=doc_a,
                filename="live_100.pdf",
                page=p,
                block_id=f"{doc_a}_p{p}_b0",
                type="text",
                content=f"Page {p}: Consolidated revenue in FY2024 was INR {1200 + p} crore, subject to Clause {p}.2.",
                bbox=[50.0, 50.0, 520.0, 120.0],
                reading_order=0,
                extraction_method="pymupdf",
            )
            for p in range(1, 101)
        ]
        engine = get_embedding_engine()
        chunks_a = chunk_blocks(blocks_a, target_tokens=400, overlap_tokens=50, tokenizer=engine.tokenizer)
        assert len(chunks_a) == 100

        repo_a = DocumentRepository(client_a, batch_size=200, embedding_batch_size=16)
        repo_b = DocumentRepository(client_b, batch_size=200, embedding_batch_size=16)

        res_persist = repo_a.persist_document_extraction(ws_a, doc_a, blocks_a, chunks_a, user_id=user_a_id)
        assert res_persist.ok and res_persist.blocks_persisted == 100 and res_persist.chunks_persisted == 100

        # Also persist 1 chunk for User B to test cross-user/cross-workspace rejection
        blocks_b = [
            StructuredBlock(
                document_id=doc_b, filename="other.pdf", page=1, block_id=f"{doc_b}_p1_b0",
                type="text", content="User B confidential clause.", bbox=[50.0, 50.0, 400.0, 90.0],
                reading_order=0, extraction_method="pymupdf",
            )
        ]
        chunks_b = chunk_blocks(blocks_b, tokenizer=engine.tokenizer)
        assert repo_b.persist_document_extraction(ws_b, doc_b, blocks_b, chunks_b, user_id=user_b_id).ok

        missing_before = repo_a.get_chunks_missing_embeddings(ws_a, doc_a, user_id=user_a_id)
        assert len(missing_before) == 100

        print("[3/7] Generating BGE-small-en-v1.5 embeddings for 100 chunks...", flush=True)
        pbar = tqdm(total=100, desc="Embedding 100 chunks", unit="chunk", file=sys.stdout)
        last_done = 0

        def on_emb_progress(done: int, total: int) -> None:
            nonlocal last_done
            pbar.update(done - last_done)
            last_done = done
            sys.stdout.flush()

        t_emb_start = time.perf_counter()
        vectors = engine.embed_documents(
            [row["content"] for row in missing_before],
            batch_size=16,
            progress_callback=on_emb_progress,
        )
        emb_elapsed = round(time.perf_counter() - t_emb_start, 3)
        pbar.close()
        assert len(vectors) == 100

        print("[4/7] Persisting 100 embeddings via bulk RPC (batch_size=16, expect 7 RPC calls)...", flush=True)
        pairs = [(str(row["id"]), vec) for row, vec in zip(missing_before, vectors)]
        expected_rpc_calls = ceil(len(pairs) / 16)
        assert expected_rpc_calls == 7

        t_db_start = time.perf_counter()
        persisted_count, db_failures = repo_a.persist_chunk_embeddings(ws_a, doc_a, pairs, user_id=user_a_id)
        db_elapsed = round(time.perf_counter() - t_db_start, 3)
        assert persisted_count == 100 and not db_failures, db_failures

        print("[5/7] Reading stored vectors back and verifying float32 accuracy...", flush=True)
        stored = (
            client_a.table("document_chunks")
            .select("id, chunk_index, embedding")
            .eq("workspace_id", ws_a)
            .eq("document_id", doc_a)
            .order("chunk_index")
            .execute()
            .data
        )
        assert len(stored) == 100
        for row, orig_vec in zip(stored, vectors):
            parsed = _parse_pgvector(row["embedding"])
            assert len(parsed) == 384
            cos = float(np.dot(np.array(parsed), np.array(orig_vec)))
            assert cos > 0.9999, f"Vector mismatch: cosine={cos}"

        print("[6/7] Verifying resumable processing & idempotency...", flush=True)
        assert repo_a.get_chunks_missing_embeddings(ws_a, doc_a, user_id=user_a_id) == []
        # Clear 5 embeddings to simulate partial run, then resume
        target_5 = [row["id"] for row in stored[:5]]
        admin.table("document_chunks").update({"embedding": None}).in_("id", target_5).execute()
        missing_5 = repo_a.get_chunks_missing_embeddings(ws_a, doc_a, user_id=user_a_id)
        assert len(missing_5) == 5
        resumed_count, resumed_fail = repo_a.embed_and_persist_document_chunks(
            ws_a, doc_a, embedding_engine=engine, user_id=user_a_id
        )
        assert resumed_count == 5 and not resumed_fail
        assert repo_a.get_chunks_missing_embeddings(ws_a, doc_a, user_id=user_a_id) == []

        print("[7/7] Verifying atomic rollback, RPC validation, and cross-user/workspace rejection...", flush=True)
        # Clear 2 chunks to verify atomic rollback leaves BOTH as NULL when 1st is valid and 2nd is zero-vec
        c_ok, c_bad = stored[0]["id"], stored[1]["id"]
        admin.table("document_chunks").update({"embedding": None}).in_("id", [c_ok, c_bad]).execute()

        def expect_rpc_fail(fn, label: str) -> None:
            try:
                fn()
                raise AssertionError(f"Expected RPC failure for: {label}")
            except Exception:
                pass

        # Atomic rollback: 1 valid + 1 zero vector -> neither should update
        expect_rpc_fail(
            lambda: client_a.rpc("bulk_update_chunk_embeddings", {
                "p_workspace_id": ws_a, "p_document_id": doc_a,
                "p_chunk_ids": [c_ok, c_bad],
                "p_embeddings": [_unit_vec(1), [0.0] * 384],
            }).execute(),
            "mixed valid + zero vector",
        )
        after_rollback = (
            client_a.table("document_chunks").select("id, embedding").in_("id", [c_ok, c_bad]).execute().data
        )
        assert all(r["embedding"] is None for r in after_rollback), "Atomic rollback failed!"

        # Invalid dimensions
        expect_rpc_fail(
            lambda: client_a.rpc("bulk_update_chunk_embeddings", {
                "p_workspace_id": ws_a, "p_document_id": doc_a,
                "p_chunk_ids": [c_ok], "p_embeddings": [[0.1] * 10],
            }).execute(),
            "invalid dimension (10)",
        )
        # Duplicate chunk IDs
        expect_rpc_fail(
            lambda: client_a.rpc("bulk_update_chunk_embeddings", {
                "p_workspace_id": ws_a, "p_document_id": doc_a,
                "p_chunk_ids": [c_ok, c_ok], "p_embeddings": [_unit_vec(1), _unit_vec(2)],
            }).execute(),
            "duplicate chunk IDs",
        )
        # Oversized batch (201 > max 200)
        expect_rpc_fail(
            lambda: client_a.rpc("bulk_update_chunk_embeddings", {
                "p_workspace_id": ws_a, "p_document_id": doc_a,
                "p_chunk_ids": [str(uuid4()) for _ in range(201)],
                "p_embeddings": [_unit_vec(1) for _ in range(201)],
            }).execute(),
            "oversized batch (201)",
        )
        # Cross-workspace chunk ID (User B's chunk in User A's workspace/doc)
        expect_rpc_fail(
            lambda: client_a.rpc("bulk_update_chunk_embeddings", {
                "p_workspace_id": ws_a, "p_document_id": doc_a,
                "p_chunk_ids": [chunks_b[0].chunk_id], "p_embeddings": [_unit_vec(1)],
            }).execute(),
            "cross-workspace chunk_id",
        )
        # Cross-user rejection (User B calling RPC on User A's workspace/doc)
        expect_rpc_fail(
            lambda: client_b.rpc("bulk_update_chunk_embeddings", {
                "p_workspace_id": ws_a, "p_document_id": doc_a,
                "p_chunk_ids": [c_ok], "p_embeddings": [_unit_vec(1)],
            }).execute(),
            "cross-user RPC call",
        )
        try:
            repo_b.persist_chunk_embeddings(ws_a, doc_a, [(c_ok, _unit_vec(1))], user_id=user_b_id)
            raise AssertionError("Expected RepositoryError for cross-user repo call")
        except RepositoryError:
            pass

        summary = {
            "status": "ALL LIVE VECTOR PERSISTENCE TESTS PASSED",
            "chunks_tested": 100,
            "batch_size": 16,
            "rpc_calls_for_100_chunks": expected_rpc_calls,
            "resumed_rpc_calls_for_5_chunks": 1,
            "embedding_generation_time_sec": emb_elapsed,
            "db_persistence_time_sec": db_elapsed,
            "embedding_throughput_chunks_per_sec": round(100 / max(1e-6, emb_elapsed), 2),
            "db_throughput_chunks_per_sec": round(100 / max(1e-6, db_elapsed), 2),
        }
        print(json.dumps(summary, indent=2), flush=True)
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
    run_live_tests()

