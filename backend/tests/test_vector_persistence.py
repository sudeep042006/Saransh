import math
import os
from pathlib import Path
from uuid import uuid4

from backend.config import settings
from backend.database.document_repository import (
    DEFAULT_EMBEDDING_BATCH_SIZE,
    EMBEDDING_DIMENSIONS,
    DocumentRepository,
    RepositoryError,
)
from backend.services.retrieval.embeddings import (
    BGE_QUERY_INSTRUCTION,
    EmbeddingInputError,
    get_embedding_engine,
    resolve_cache_dir,
)


def _unit_vec(seed: int = 1) -> list[float]:
    v = [0.0] * EMBEDDING_DIMENSIONS
    v[seed % EMBEDDING_DIMENSIONS] = 1.0
    return v


class _InMemoryBulkRPCClient:
    """Simulates Supabase PostgREST + bulk_update_chunk_embeddings RPC atomically."""

    def __init__(self, ws_id: str, doc_id: str, chunks: list[dict], *, fail_on_rpc_call: int | None = None):
        self.ws_id = ws_id
        self.doc_id = doc_id
        self.chunks = {c["id"]: dict(c) for c in chunks}
        self.fail_on_rpc_call = fail_on_rpc_call
        self.rpc_calls = 0

    def rpc(self, fn_name: str, params: dict):
        assert fn_name == "bulk_update_chunk_embeddings"
        parent = self

        class RpcCall:
            def execute(self):
                parent.rpc_calls += 1
                if parent.fail_on_rpc_call == parent.rpc_calls:
                    raise ConnectionError("Simulated transient RPC batch failure")

                ws_id = params["p_workspace_id"]
                doc_id = params["p_document_id"]
                chunk_ids = params["p_chunk_ids"]
                embeddings = params["p_embeddings"]
                assert len(chunk_ids) == len(embeddings)
                assert len(set(chunk_ids)) == len(chunk_ids)

                # Atomic check: all chunks must belong to (ws_id, doc_id)
                targets = []
                for cid, vec in zip(chunk_ids, embeddings):
                    row = parent.chunks.get(cid)
                    if not row or row["workspace_id"] != ws_id or row["document_id"] != doc_id:
                        raise RuntimeError("Atomic batch aborted: missing or cross-workspace chunk_id")
                    targets.append((row, vec))

                for row, vec in targets:
                    row["embedding"] = vec

                return type("R", (), {"data": len(targets)})()

        return RpcCall()

    def table(self, name: str):
        parent = self

        class Q:
            def __init__(self):
                self._filters = {}
                self._is_null_col = None

            def select(self, *a):
                return self

            def eq(self, col, val):
                self._filters[col] = val
                return self

            def is_(self, col, val):
                if val == "null":
                    self._is_null_col = col
                return self

            def order(self, *a):
                return self

            def limit(self, n):
                return self

            def execute(self):
                if name == "workspaces":
                    ok = self._filters.get("id") == parent.ws_id
                    return type("R", (), {"data": [{"id": parent.ws_id}] if ok else []})()
                if name == "documents":
                    ok = (
                        self._filters.get("id") == parent.doc_id
                        and self._filters.get("workspace_id") == parent.ws_id
                    )
                    return type("R", (), {"data": [{"id": parent.doc_id}] if ok else []})()
                if name == "document_chunks":
                    rows = [
                        dict(c)
                        for c in parent.chunks.values()
                        if all(c.get(k) == v for k, v in self._filters.items())
                        and (self._is_null_col is None or c.get(self._is_null_col) is None)
                    ]
                    rows.sort(key=lambda r: r["chunk_index"])
                    return type("R", (), {"data": rows})()
                return type("R", (), {"data": []})()

        return Q()


def test_portable_cache_dir_and_query_instruction_limit():
    old_fb = os.environ.get("FASTEMBED_CACHE_PATH")
    old_xdg = os.environ.get("XDG_CACHE_HOME")
    try:
        os.environ["FASTEMBED_CACHE_PATH"] = "/tmp/custom_fb"
        assert resolve_cache_dir() == Path("/tmp/custom_fb")
        os.environ.pop("FASTEMBED_CACHE_PATH", None)
        os.environ["XDG_CACHE_HOME"] = "/tmp/xdg_cache"
        assert resolve_cache_dir() == Path("/tmp/xdg_cache/saransh_fastembed")
    finally:
        if old_fb is not None:
            os.environ["FASTEMBED_CACHE_PATH"] = old_fb
        else:
            os.environ.pop("FASTEMBED_CACHE_PATH", None)
        if old_xdg is not None:
            os.environ["XDG_CACHE_HOME"] = old_xdg
        else:
            os.environ.pop("XDG_CACHE_HOME", None)

    engine = get_embedding_engine()
    instr_tokens = engine.tokenizer.count_tokens(BGE_QUERY_INSTRUCTION)
    near_limit_query = " ".join(["revenue"] * (510 - instr_tokens + 2))
    try:
        engine.embed_query(near_limit_query)
        raise AssertionError("Expected EmbeddingInputError when query + instruction + special tokens > 512")
    except EmbeddingInputError:
        pass


def test_vector_validation_and_cross_workspace_rejection():
    ws_id = str(uuid4())
    doc_id = str(uuid4())
    c1, c2 = str(uuid4()), str(uuid4())
    client = _InMemoryBulkRPCClient(
        ws_id,
        doc_id,
        [
            {"id": c1, "workspace_id": ws_id, "document_id": doc_id, "chunk_index": 0, "content": "A", "embedding": None},
            {"id": c2, "workspace_id": ws_id, "document_id": doc_id, "chunk_index": 1, "content": "B", "embedding": None},
        ],
    )
    repo = DocumentRepository(client)
    assert repo.embedding_batch_size == settings.embedding_batch_size

    for bad_call in (
        lambda: repo.persist_chunk_embeddings(ws_id, doc_id, [(c1, [0.1, 0.2])]),
        lambda: repo.persist_chunk_embeddings(ws_id, doc_id, [(c1, [math.nan] + [0.0] * (EMBEDDING_DIMENSIONS - 1))]),
        lambda: repo.persist_chunk_embeddings(ws_id, doc_id, [(c1, [0.0] * EMBEDDING_DIMENSIONS)]),
        lambda: repo.persist_chunk_embeddings(ws_id, doc_id, [(c1, _unit_vec(1)), (c1, _unit_vec(2))]),
        lambda: repo.persist_chunk_embeddings(ws_id, doc_id, [(str(uuid4()), _unit_vec(1))]),
    ):
        try:
            bad_call()
            raise AssertionError("Expected RepositoryError")
        except RepositoryError:
            pass


def test_bulk_rpc_batching_default_16_and_resumable_retry():
    ws_id = str(uuid4())
    doc_id = str(uuid4())
    chunks = [
        {
            "id": str(uuid4()),
            "workspace_id": ws_id,
            "document_id": doc_id,
            "chunk_index": i,
            "content": f"Financial disclosure item {i}: revenue grew 14%.",
            "embedding": None,
        }
        for i in range(20)
    ]

    # Fail on 1st RPC call (batch 0 of 16); batch 1 (4 chunks) succeeds
    client = _InMemoryBulkRPCClient(ws_id, doc_id, chunks, fail_on_rpc_call=1)
    repo = DocumentRepository(client, vector_write_batch_size=16)
    engine = get_embedding_engine()

    persisted1, failures1 = repo.embed_and_persist_document_chunks(
        ws_id, doc_id, embedding_engine=engine
    )
    assert client.rpc_calls == 2  # 20 chunks -> 2 RPC batches (16 + 4)
    assert persisted1 == 4
    assert len(failures1) == 1
    assert failures1[0].start_index == 0 and failures1[0].end_index == 16

    # Resumable retry fetches only the 16 remaining NULL chunks -> 1 RPC call
    missing = repo.get_chunks_missing_embeddings(ws_id, doc_id)
    assert len(missing) == 16
    persisted2, failures2 = repo.embed_and_persist_document_chunks(
        ws_id, doc_id, embedding_engine=engine
    )
    assert not failures2 and persisted2 == 16
    assert client.rpc_calls == 3
    assert repo.get_chunks_missing_embeddings(ws_id, doc_id) == []


if __name__ == "__main__":
    test_portable_cache_dir_and_query_instruction_limit()
    test_vector_validation_and_cross_workspace_rejection()
    test_bulk_rpc_batching_default_16_and_resumable_retry()
    print("ALL BULK VECTOR PERSISTENCE UNIT TESTS PASSED")
