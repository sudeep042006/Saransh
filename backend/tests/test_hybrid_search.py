import asyncio
import time
from uuid import uuid4

from backend.services.retrieval.hybrid_search import (
    HybridSearchAuthError,
    fuse_rrf,
    hybrid_search,
)


def _row(cid: str, doc_id: str, idx: int, *, sim: float | None = None, kw: float | None = None) -> dict:
    return {
        "chunk_id": cid,
        "workspace_id": "00000000-0000-0000-0000-000000000001",
        "document_id": doc_id,
        "chunk_index": idx,
        "section_title": "Sec 1",
        "content": f"Content {cid}",
        "filename": "doc.pdf",
        "page": idx + 1,
        "primary_block_id": f"b_{cid}",
        "block_ids": [f"b_{cid}"],
        "bbox": [10.0, 10.0, 100.0, 30.0],
        "sheet_name": None,
        "row_range": None,
        "similarity_score": sim,
        "keyword_score": kw,
    }


def test_rrf_fusion_dedup_and_tie_breaking():
    d1 = "11111111-1111-1111-1111-111111111111"
    c1, c2, c3 = "c1", "c2", "c3"

    # c2 appears in both (rank 2 semantic + rank 1 keyword) -> highest fused score
    sem = [_row(c1, d1, 0, sim=0.90), _row(c2, d1, 1, sim=0.80)]
    kw = [_row(c2, d1, 1, kw=0.70), _row(c3, d1, 2, kw=0.60)]

    hits = fuse_rrf(sem, kw, top_k=10, rrf_k=60)
    assert [h.chunk_id for h in hits] == [c2, c1, c3]
    assert abs(hits[0].rrf_score - (1 / 62 + 1 / 61)) < 1e-12
    assert hits[0].semantic_rank == 2 and hits[0].keyword_rank == 1
    assert hits[0].similarity_score == 0.80 and hits[0].keyword_score == 0.70


def test_empty_results_and_deterministic_ties():
    assert fuse_rrf([], []) == []
    d1 = "11111111-1111-1111-1111-111111111111"
    # Equal RRF & equal max score -> deterministic tie-break by (document_id, chunk_index)
    sem = [_row("cb", d1, 2, sim=0.5)]
    kw = [_row("ca", d1, 1, kw=0.5)]
    hits = fuse_rrf(sem, kw)
    assert [h.chunk_id for h in hits] == ["ca", "cb"]


def test_partial_failure_timeout_and_auth_propagation():
    ws_id = str(uuid4())
    doc_id = str(uuid4())

    class FakeEngine:
        def embed_query(self, q):
            return [0.1] * 384

    class PartialFailClient:
        def rpc(self, fn, params):
            class R:
                def execute(self):
                    if fn == "search_chunks_semantic":
                        raise ConnectionError("Semantic RPC unavailable")
                    return type("Res", (), {"data": [_row(str(uuid4()), doc_id, 0, kw=0.9)]})()
            return R()

    resp = asyncio.run(
        hybrid_search(
            workspace_id=ws_id,
            query="revenue",
            client=PartialFailClient(),
            embedding_engine=FakeEngine(),
        )
    )
    assert resp.partial is True
    assert resp.semantic_error is not None and resp.keyword_error is None
    assert len(resp.results) == 1

    # Timeout handling
    class SlowClient:
        def rpc(self, fn, params):
            class R:
                def execute(self):
                    if fn == "search_chunks_keyword":
                        time.sleep(0.4)
                    return type("Res", (), {"data": [_row(str(uuid4()), doc_id, 0, sim=0.8)]})()
            return R()

    resp_to = asyncio.run(
        hybrid_search(
            workspace_id=ws_id,
            query="revenue",
            client=SlowClient(),
            embedding_engine=FakeEngine(),
            timeout_seconds=0.1,
        )
    )
    assert resp_to.partial is True
    assert "Timed out" in (resp_to.keyword_error or "")
    assert len(resp_to.results) == 1

    # Auth failure must NEVER be silently suppressed
    class AuthFailClient:
        def rpc(self, fn, params):
            class R:
                def execute(self):
                    raise RuntimeError("42501: Workspace not found or access denied.")
            return R()

    try:
        asyncio.run(
            hybrid_search(
                workspace_id=ws_id,
                query="revenue",
                client=AuthFailClient(),
                embedding_engine=FakeEngine(),
            )
        )
        raise AssertionError("Expected HybridSearchAuthError")
    except HybridSearchAuthError:
        pass


if __name__ == "__main__":
    test_rrf_fusion_dedup_and_tie_breaking()
    test_empty_results_and_deterministic_ties()
    test_partial_failure_timeout_and_auth_propagation()
    print("ALL HYBRID SEARCH UNIT TESTS PASSED")
