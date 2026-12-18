from __future__ import annotations

import asyncio
from collections import OrderedDict
import threading
import time
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pydantic import BaseModel, Field
from supabase import Client

from backend.database.supabase_client import get_user_client
from backend.services.retrieval.embeddings import EmbeddingEngine, get_embedding_engine

if TYPE_CHECKING:
    from backend.auth.dependencies import AuthenticatedUser

DEFAULT_CANDIDATE_LIMIT = 20
DEFAULT_TOP_K = 10
DEFAULT_RRF_K = 60
DEFAULT_TIMEOUT_SECONDS = 5.0
_QUERY_VEC_CACHE_MAX = 512
_SEARCH_CACHE_MAX = 256
_SEARCH_CACHE_TTL_SECONDS = 45.0

_CACHE_LOCK = threading.Lock()
_QUERY_VEC_CACHE: OrderedDict[str, list[float]] = OrderedDict()
_SEARCH_RESULT_CACHE: OrderedDict[tuple[Any, ...], tuple[float, HybridSearchResponse]] = OrderedDict()


def invalidate_workspace_search_cache(workspace_id: str | UUID) -> None:
    """Evict cached hybrid search responses for a workspace after document updates."""
    ws_str = str(UUID(str(workspace_id)))
    with _CACHE_LOCK:
        stale_keys = [key for key in _SEARCH_RESULT_CACHE if len(key) > 1 and key[1] == ws_str]
        for key in stale_keys:
            _SEARCH_RESULT_CACHE.pop(key, None)


def _get_cached_query_embedding(engine: EmbeddingEngine, clean_query: str) -> list[float]:
    with _CACHE_LOCK:
        cached = _QUERY_VEC_CACHE.get(clean_query)
        if cached is not None:
            _QUERY_VEC_CACHE.move_to_end(clean_query)
            return cached
    vec = engine.embed_query(clean_query)
    with _CACHE_LOCK:
        _QUERY_VEC_CACHE[clean_query] = vec
        _QUERY_VEC_CACHE.move_to_end(clean_query)
        while len(_QUERY_VEC_CACHE) > _QUERY_VEC_CACHE_MAX:
            _QUERY_VEC_CACHE.popitem(last=False)
    return vec


class HybridSearchAuthError(PermissionError):
    """Raised when authentication or workspace authorization fails."""


class HybridSearchHit(BaseModel):
    chunk_id: str
    workspace_id: str
    document_id: str
    chunk_index: int
    section_title: str | None = None
    content: str
    filename: str
    page: int | None = None
    primary_block_id: str
    block_ids: list[str] = Field(default_factory=list)
    bbox: list[float] | None = None
    sheet_name: str | None = None
    row_range: list[int] | None = None

    similarity_score: float | None = None
    keyword_score: float | None = None
    semantic_rank: int | None = None
    keyword_rank: int | None = None
    rrf_score: float


class HybridSearchResponse(BaseModel):
    workspace_id: str
    query: str
    results: list[HybridSearchHit] = Field(default_factory=list)
    semantic_count: int = 0
    keyword_count: int = 0
    partial: bool = False
    semantic_error: str | None = None
    keyword_error: str | None = None
    semantic_latency_ms: float | None = None
    keyword_latency_ms: float | None = None
    total_latency_ms: float


def _is_auth_or_permission_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    markers = (
        "42501",
        "authentication required",
        "access denied",
        "unauthorized",
        "jwt",
        "401",
        "403",
        "permission denied",
    )
    return any(m in msg for m in markers)


def fuse_rrf(
    semantic_rows: list[dict[str, Any]],
    keyword_rows: list[dict[str, Any]],
    *,
    top_k: int = DEFAULT_TOP_K,
    rrf_k: int = DEFAULT_RRF_K,
) -> list[HybridSearchHit]:
    """Fuse semantic and keyword candidate lists via Reciprocal Rank Fusion."""
    if top_k < 1:
        raise ValueError("top_k must be >= 1.")
    if rrf_k < 1:
        raise ValueError("rrf_k must be >= 1.")

    merged: dict[str, dict[str, Any]] = {}

    for rank, row in enumerate(semantic_rows, start=1):
        cid = str(row["chunk_id"])
        entry = merged.get(cid)
        if entry is None:
            entry = {
                "chunk_id": cid,
                "workspace_id": str(row["workspace_id"]),
                "document_id": str(row["document_id"]),
                "chunk_index": int(row["chunk_index"]),
                "section_title": row.get("section_title"),
                "content": row["content"],
                "filename": row["filename"],
                "page": row.get("page"),
                "primary_block_id": row["primary_block_id"],
                "block_ids": list(row.get("block_ids") or []),
                "bbox": row.get("bbox"),
                "sheet_name": row.get("sheet_name"),
                "row_range": row.get("row_range"),
                "similarity_score": row.get("similarity_score"),
                "keyword_score": None,
                "semantic_rank": rank,
                "keyword_rank": None,
                "rrf_score": 0.0,
            }
            merged[cid] = entry
        else:
            if entry["semantic_rank"] is None:
                entry["semantic_rank"] = rank
                entry["similarity_score"] = row.get("similarity_score")
        entry["rrf_score"] += 1.0 / (rrf_k + rank)

    for rank, row in enumerate(keyword_rows, start=1):
        cid = str(row["chunk_id"])
        entry = merged.get(cid)
        if entry is None:
            entry = {
                "chunk_id": cid,
                "workspace_id": str(row["workspace_id"]),
                "document_id": str(row["document_id"]),
                "chunk_index": int(row["chunk_index"]),
                "section_title": row.get("section_title"),
                "content": row["content"],
                "filename": row["filename"],
                "page": row.get("page"),
                "primary_block_id": row["primary_block_id"],
                "block_ids": list(row.get("block_ids") or []),
                "bbox": row.get("bbox"),
                "sheet_name": row.get("sheet_name"),
                "row_range": row.get("row_range"),
                "similarity_score": None,
                "keyword_score": row.get("keyword_score"),
                "semantic_rank": None,
                "keyword_rank": rank,
                "rrf_score": 0.0,
            }
            merged[cid] = entry
        else:
            if entry["keyword_rank"] is None:
                entry["keyword_rank"] = rank
                entry["keyword_score"] = row.get("keyword_score")
        entry["rrf_score"] += 1.0 / (rrf_k + rank)

    ranked_entries = sorted(
        merged.values(),
        key=lambda e: (
            -e["rrf_score"],
            -max(
                e["similarity_score"] if e["similarity_score"] is not None else -1.0,
                e["keyword_score"] if e["keyword_score"] is not None else -1.0,
            ),
            e["document_id"],
            e["chunk_index"],
            e["chunk_id"],
        ),
    )

    return [HybridSearchHit(**item) for item in ranked_entries[:top_k]]


async def hybrid_search(
    *,
    workspace_id: str | UUID,
    query: str,
    user: AuthenticatedUser | None = None,
    client: Client | None = None,
    embedding_engine: EmbeddingEngine | None = None,
    document_ids: list[str | UUID] | None = None,
    candidate_limit: int = DEFAULT_CANDIDATE_LIMIT,
    top_k: int = DEFAULT_TOP_K,
    rrf_k: int = DEFAULT_RRF_K,
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
) -> HybridSearchResponse:
    """Execute concurrent semantic + keyword retrieval and fuse via RRF."""
    if user is None and client is None:
        raise HybridSearchAuthError("Authentication or user-scoped client is required.")
    if not query or not query.strip():
        raise ValueError("Query must not be empty.")
    if candidate_limit < 1 or candidate_limit > 100:
        raise ValueError("candidate_limit must be between 1 and 100.")
    if top_k < 1 or top_k > 100:
        raise ValueError("top_k must be between 1 and 100.")
    if timeout_seconds <= 0:
        raise ValueError("timeout_seconds must be > 0.")

    ws_str = str(UUID(str(workspace_id)))
    doc_strs = [str(UUID(str(d))) for d in document_ids] if document_ids else None
    clean_query = query.strip()

    cache_key: tuple[Any, ...] | None = None
    if user is not None and client is None:
        cache_key = (
            str(user.user_id),
            ws_str,
            tuple(sorted(doc_strs)) if doc_strs else None,
            clean_query,
            candidate_limit,
            top_k,
            rrf_k,
        )
        now = time.monotonic()
        with _CACHE_LOCK:
            hit = _SEARCH_RESULT_CACHE.get(cache_key)
            if hit is not None:
                expires_at, cached_resp = hit
                if now < expires_at:
                    _SEARCH_RESULT_CACHE.move_to_end(cache_key)
                    return cached_resp.model_copy(
                        update={"total_latency_ms": 0.1, "semantic_latency_ms": 0.0, "keyword_latency_ms": 0.0}
                    )
                _SEARCH_RESULT_CACHE.pop(cache_key, None)

    engine = embedding_engine or get_embedding_engine()

    total_start = time.perf_counter()

    def _get_branch_client() -> Client:
        return client if client is not None else get_user_client(user)  # type: ignore[arg-type]

    def _run_semantic_sync() -> tuple[list[dict[str, Any]], float]:
        t0 = time.perf_counter()
        q_vec = _get_cached_query_embedding(engine, clean_query)
        c = _get_branch_client()
        res = c.rpc(
            "search_chunks_semantic",
            {
                "p_workspace_id": ws_str,
                "p_query_embedding": q_vec,
                "p_limit": candidate_limit,
                "p_document_ids": doc_strs,
            },
        ).execute()
        return (getattr(res, "data", None) or []), round((time.perf_counter() - t0) * 1000, 2)

    def _run_keyword_sync() -> tuple[list[dict[str, Any]], float]:
        t0 = time.perf_counter()
        c = _get_branch_client()
        res = c.rpc(
            "search_chunks_keyword",
            {
                "p_workspace_id": ws_str,
                "p_query_text": clean_query,
                "p_limit": candidate_limit,
                "p_document_ids": doc_strs,
            },
        ).execute()
        return (getattr(res, "data", None) or []), round((time.perf_counter() - t0) * 1000, 2)

    async def _guarded(coro_fn) -> tuple[list[dict[str, Any]], float | None, str | None]:
        try:
            rows, lat = await asyncio.wait_for(
                asyncio.to_thread(coro_fn),
                timeout=timeout_seconds,
            )
            return rows, lat, None
        except asyncio.TimeoutError:
            return [], None, f"Timed out after {timeout_seconds}s"
        except Exception as exc:
            if _is_auth_or_permission_error(exc):
                raise HybridSearchAuthError(str(exc)) from exc
            return [], None, str(exc) or exc.__class__.__name__

    (sem_rows, sem_lat, sem_err), (kw_rows, kw_lat, kw_err) = await asyncio.gather(
        _guarded(_run_semantic_sync),
        _guarded(_run_keyword_sync),
    )

    fused = fuse_rrf(sem_rows, kw_rows, top_k=top_k, rrf_k=rrf_k)
    total_lat = round((time.perf_counter() - total_start) * 1000, 2)

    resp = HybridSearchResponse(
        workspace_id=ws_str,
        query=clean_query,
        results=fused,
        semantic_count=len(sem_rows),
        keyword_count=len(kw_rows),
        partial=bool(sem_err or kw_err),
        semantic_error=sem_err,
        keyword_error=kw_err,
        semantic_latency_ms=sem_lat,
        keyword_latency_ms=kw_lat,
        total_latency_ms=total_lat,
    )
    if cache_key is not None and not resp.partial:
        with _CACHE_LOCK:
            _SEARCH_RESULT_CACHE[cache_key] = (time.monotonic() + _SEARCH_CACHE_TTL_SECONDS, resp)
            _SEARCH_RESULT_CACHE.move_to_end(cache_key)
            while len(_SEARCH_RESULT_CACHE) > _SEARCH_CACHE_MAX:
                _SEARCH_RESULT_CACHE.popitem(last=False)
    return resp
