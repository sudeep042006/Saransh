from __future__ import annotations

import asyncio
import tempfile
import time
import weakref
from pathlib import Path
from uuid import UUID

from backend.config import settings

from backend.database.document_repository import DocumentRepository
from backend.database.evidence_repository import EvidenceRepository
from backend.database.supabase_client import (
    download_from_storage,
    get_storage_bucket_name,
    get_supabase_client,
    get_user_scoped_client,
)
from backend.schemas.document import StructuredBlock
from backend.services.intelligence.contradiction import detect_contradictions
from backend.services.intelligence.fact_extractor import extract_facts_from_blocks
from backend.services.processing.pipeline import (
    UnsupportedDocumentFormatError,
    process_document,
)
from backend.services.retrieval.chunking import chunk_blocks
from backend.services.retrieval.embeddings import get_embedding_engine
from backend.services.retrieval.hybrid_search import invalidate_workspace_search_cache

_ACTIVE_TASKS: set[str] = set()
_ACTIVE_LOCK = asyncio.Lock()
_LIVE_DOC_PROGRESS: dict[str, dict] = {}
_WS_CON_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = weakref.WeakKeyDictionary()


def get_live_document_progress(document_id: str) -> dict | None:
    """Return latest in-memory per-page progress for an actively extracting document."""
    entry = _LIVE_DOC_PROGRESS.get(str(document_id))
    return dict(entry) if entry is not None else None


def _get_ws_lock(workspace_id: str) -> asyncio.Lock:
    loop = asyncio.get_running_loop()
    per_loop = _WS_CON_LOCKS.get(loop)
    if per_loop is None:
        per_loop = {}
        _WS_CON_LOCKS[loop] = per_loop
    lock = per_loop.get(workspace_id)
    if lock is None:
        lock = asyncio.Lock()
        per_loop[workspace_id] = lock
    return lock


def _update_doc_progress(
    client,
    workspace_id: str,
    document_id: str,
    *,
    status: str,
    progress: int,
    stage: str,
    processed_pages: int | None = None,
    page_count: int | None = None,
    failed_regions_count: int | None = None,
    error_message: str | None = None,
    clear_error: bool = False,
    ingestion_duration_ms: int | None = None,
) -> None:
    payload: dict = {
        "processing_status": status,
        "progress_percent": max(0, min(100, progress)),
        "current_stage": stage,
    }
    if processed_pages is not None:
        payload["processed_pages"] = processed_pages
    if page_count is not None:
        payload["page_count"] = page_count
    if failed_regions_count is not None:
        payload["failed_regions_count"] = failed_regions_count
    if clear_error:
        payload["error_message"] = None
    elif error_message is not None:
        cleaned_err = error_message.replace("\x00", "").encode("utf-8", errors="replace").decode("utf-8")
        payload["error_message"] = cleaned_err[:500]
    if ingestion_duration_ms is not None:
        payload["ingestion_duration_ms"] = ingestion_duration_ms

    (
        client.table("documents")
        .update(payload)
        .eq("id", document_id)
        .eq("workspace_id", workspace_id)
        .execute()
    )


def _update_doc_progress_safe(
    user_client,
    fallback_client,
    workspace_id: str,
    document_id: str,
    **kwargs,
) -> None:
    try:
        _update_doc_progress(user_client, workspace_id, document_id, **kwargs)
    except Exception:
        _update_doc_progress(fallback_client, workspace_id, document_id, **kwargs)


async def run_document_pipeline(
    *,
    workspace_id: str,
    document_id: str,
    user_id: str,
    access_token: str,
    run_intelligence: bool = True,
    run_contradictions: bool = True,
) -> dict:
    """Execute full end-to-end ingestion + intelligence pipeline for one document."""
    async with _ACTIVE_LOCK:
        if document_id in _ACTIVE_TASKS:
            raise RuntimeError(f"Document '{document_id}' is already processing.")
        _ACTIVE_TASKS.add(document_id)

    t0 = time.perf_counter()
    user_client = get_user_scoped_client(access_token)
    storage_client = get_supabase_client()

    try:
        rows = (
            user_client.table("documents")
            .select("id, filename, storage_bucket, storage_path")
            .eq("id", document_id)
            .eq("workspace_id", workspace_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not rows:
            raise PermissionError("Document not found or access denied.")

        doc = rows[0]
        filename: str = doc["filename"]
        ext = Path(filename).suffix.lower()
        if ext not in {".pdf", ".xlsx", ".csv"}:
            raise UnsupportedDocumentFormatError(
                f"Unsupported document format '{ext or 'unknown'}'. Supported: .pdf, .xlsx, .csv."
            )

        doc_repo = DocumentRepository(storage_client)
        existing_block_rows = await asyncio.to_thread(doc_repo.list_blocks, workspace_id, document_id)
        existing_chunk_rows = await asyncio.to_thread(doc_repo.list_chunks, workspace_id, document_id) if existing_block_rows else []

        engine = await asyncio.to_thread(get_embedding_engine)

        if existing_block_rows and existing_chunk_rows:
            blocks = [
                StructuredBlock(
                    document_id=r["document_id"],
                    filename=r["filename"],
                    page=r.get("page"),
                    block_id=r["block_id"],
                    type=r["type"],
                    content=r["content"],
                    bbox=r.get("bbox"),
                    reading_order=r["reading_order"],
                    extraction_method=r["extraction_method"],
                    confidence=r.get("confidence"),
                    sheet_name=r.get("sheet_name"),
                    row_range=r.get("row_range"),
                )
                for r in existing_block_rows
            ]
            pages_seen = {b.page for b in blocks if b.page is not None}
            processed_pages_val = len(pages_seen)
            page_count_val = max(pages_seen) if pages_seen else None
            failed_regions = sum(1 for b in blocks if b.type == "failed")
            blocks_persisted_count = len(existing_block_rows)
            chunks_persisted_count = len(existing_chunk_rows)
        else:
            await asyncio.to_thread(
                _update_doc_progress_safe,
                user_client,
                storage_client,
                workspace_id,
                document_id,
                status="triaging",
                progress=10,
                stage="stage_a_triage",
                clear_error=True,
            )

            raw_bytes = await asyncio.to_thread(
                download_from_storage,
                storage_client,
                doc["storage_path"],
                doc.get("storage_bucket") or get_storage_bucket_name(),
            )

            await asyncio.to_thread(
                _update_doc_progress_safe,
                user_client,
                storage_client,
                workspace_id,
                document_id,
                status="extracting",
                progress=25,
                stage="stage_b_unified_extraction",
            )

            last_progress_emit = 0.0
            last_emitted_pages = -1

            async def _on_page_progress(done_pages: int, total_pages: int) -> None:
                nonlocal last_progress_emit, last_emitted_pages
                pct = 25 + int(20 * (done_pages / max(1, total_pages)))
                _LIVE_DOC_PROGRESS[document_id] = {
                    "processing_status": "extracting",
                    "current_stage": "stage_b_unified_extraction",
                    "progress_percent": pct,
                    "processed_pages": done_pages,
                    "page_count": total_pages if total_pages > 0 else None,
                }
                now = time.monotonic()
                is_first = last_emitted_pages < 0
                is_last = total_pages > 0 and done_pages >= total_pages
                if not is_first and not is_last and (now - last_progress_emit) < 1.5:
                    return
                if done_pages == last_emitted_pages and not is_first:
                    return
                last_progress_emit = now
                last_emitted_pages = done_pages
                await asyncio.to_thread(
                    _update_doc_progress_safe,
                    user_client,
                    storage_client,
                    workspace_id,
                    document_id,
                    status="extracting",
                    progress=pct,
                    stage="stage_b_unified_extraction",
                    processed_pages=done_pages,
                    page_count=total_pages if total_pages > 0 else None,
                )

            with tempfile.TemporaryDirectory(prefix="saransh_proc_") as tmp_dir:
                doc_path = Path(tmp_dir) / Path(filename).name
                doc_path.write_bytes(raw_bytes)
                try:
                    agg = await process_document(
                        file_path=doc_path,
                        document_id=UUID(document_id),
                        filename=filename,
                        on_page_progress=_on_page_progress,
                    )
                finally:
                    _LIVE_DOC_PROGRESS.pop(document_id, None)

            blocks = agg.blocks
            failed_regions = agg.failed_blocks
            processed_pages_val = agg.processed_pages if agg.processed_pages is not None else 0
            page_count_val = agg.page_count

            await asyncio.to_thread(
                _update_doc_progress_safe,
                user_client,
                storage_client,
                workspace_id,
                document_id,
                status="aggregating",
                progress=45,
                stage="stage_e_chunking_and_persistence",
                processed_pages=processed_pages_val,
                page_count=page_count_val,
                failed_regions_count=failed_regions,
            )

            if agg.is_empty:
                duration_ms = round((time.perf_counter() - t0) * 1000)
                await asyncio.to_thread(
                    _update_doc_progress_safe,
                    user_client,
                    storage_client,
                    workspace_id,
                    document_id,
                    status="completed",
                    progress=100,
                    stage="completed_empty",
                    processed_pages=0,
                    page_count=page_count_val,
                    failed_regions_count=0,
                    ingestion_duration_ms=duration_ms,
                )
                return {
                    "document_id": document_id,
                    "blocks_persisted": 0,
                    "chunks_persisted": 0,
                    "embeddings_persisted": 0,
                    "facts_persisted": 0,
                    "contradictions_found": 0,
                    "duration_ms": duration_ms,
                    "is_empty": True,
                }

            chunks = await asyncio.to_thread(
                chunk_blocks,
                blocks,
                target_tokens=400,
                overlap_tokens=50,
                tokenizer=engine.tokenizer,
            )

            persist_res = await asyncio.to_thread(
                doc_repo.persist_document_extraction,
                workspace_id,
                document_id,
                blocks,
                chunks,
                user_id=user_id,
            )
            if not persist_res.ok:
                first_err = (
                    persist_res.failed_block_batches[0].error
                    if persist_res.failed_block_batches
                    else (
                        persist_res.failed_chunk_batches[0].error
                        if persist_res.failed_chunk_batches
                        else "unknown persistence error"
                    )
                )
                stage_name = "blocks" if persist_res.failed_block_batches else "chunks"
                raise RuntimeError(f"Failed to persist extracted {stage_name}: {first_err}")
            blocks_persisted_count = persist_res.blocks_persisted
            chunks_persisted_count = persist_res.chunks_persisted

        await asyncio.to_thread(
            _update_doc_progress_safe,
            user_client,
            storage_client,
            workspace_id,
            document_id,
            status="indexing",
            progress=65,
            stage="path_a_vector_indexing",
            processed_pages=processed_pages_val,
            page_count=page_count_val,
            failed_regions_count=failed_regions,
            clear_error=True,
        )

        emb_count, emb_failures = await asyncio.to_thread(
            doc_repo.embed_and_persist_document_chunks,
            workspace_id,
            document_id,
            embedding_engine=engine,
            user_id=user_id,
        )
        if emb_failures:
            raise RuntimeError(f"Vector indexing failed: {emb_failures[0].error}")

        remaining_unindexed = await asyncio.to_thread(
            doc_repo.get_chunks_missing_embeddings,
            workspace_id,
            document_id,
            user_id=user_id,
            limit=1,
        )
        if remaining_unindexed:
            raise RuntimeError("Vector indexing incomplete: unindexed chunks remain.")
        invalidate_workspace_search_cache(workspace_id)

        facts_count = 0
        contradictions_count = 0
        if run_intelligence:
            await asyncio.to_thread(
                _update_doc_progress_safe,
                user_client,
                storage_client,
                workspace_id,
                document_id,
                status="analyzing",
                progress=80,
                stage="path_b_facts_and_contradictions",
            )
            ev_repo = EvidenceRepository(storage_client)
            last_fact_db_emit = 0.0
            last_fact_batch_seen = -1

            async def _on_fact_progress(done_batches: int, total_batches: int, facts_found: int) -> None:
                nonlocal last_fact_db_emit, last_fact_batch_seen
                pct = 80 + int(15 * (done_batches / max(1, total_batches)))
                _LIVE_DOC_PROGRESS[document_id] = {
                    "processing_status": "analyzing",
                    "current_stage": "path_b_facts_and_contradictions",
                    "progress_percent": pct,
                    "processed_pages": processed_pages_val,
                    "page_count": page_count_val,
                    "analysis_completed_batches": done_batches,
                    "analysis_total_batches": total_batches,
                    "facts_extracted": facts_found,
                }
                now = time.monotonic()
                is_first = last_fact_batch_seen < 0
                is_last = total_batches > 0 and done_batches >= total_batches
                if not is_first and not is_last and (now - last_fact_db_emit) < 3.0:
                    return
                last_fact_db_emit = now
                last_fact_batch_seen = done_batches
                await asyncio.to_thread(
                    _update_doc_progress_safe,
                    user_client,
                    storage_client,
                    workspace_id,
                    document_id,
                    status="analyzing",
                    progress=pct,
                    stage="path_b_facts_and_contradictions",
                )

            try:
                fact_rep = await extract_facts_from_blocks(
                    workspace_id=workspace_id,
                    document_id=document_id,
                    blocks=blocks,
                    evidence_repo=ev_repo,
                    user_id=user_id,
                    max_concurrency=settings.llm_max_concurrency,
                    on_batch_progress=_on_fact_progress,
                )
            finally:
                _LIVE_DOC_PROGRESS.pop(document_id, None)
            facts_count = fact_rep.facts_persisted

            # Run contradiction detection across all workspace facts
            if run_contradictions:
                await asyncio.to_thread(
                    _update_doc_progress_safe,
                    user_client,
                    storage_client,
                    workspace_id,
                    document_id,
                    status="analyzing",
                    progress=96,
                    stage="path_b_contradiction_detection",
                )
                async with _get_ws_lock(workspace_id):
                    ws_fact_rows = await asyncio.to_thread(ev_repo.list_facts, workspace_id)
                    if len(ws_fact_rows) >= 2:
                        from backend.schemas.evidence import EvidenceFact

                        ws_facts = [EvidenceFact(**r) for r in ws_fact_rows]
                        con_rep = await detect_contradictions(
                            workspace_id=workspace_id,
                            facts=ws_facts,
                            evidence_repo=ev_repo,
                            user_id=user_id,
                        )
                        contradictions_count = con_rep.contradictions_found

        duration_ms = round((time.perf_counter() - t0) * 1000)
        await asyncio.to_thread(
            _update_doc_progress_safe,
            user_client,
            storage_client,
            workspace_id,
            document_id,
            status="completed",
            progress=100,
            stage="completed",
            processed_pages=processed_pages_val,
            page_count=page_count_val,
            failed_regions_count=failed_regions,
            ingestion_duration_ms=duration_ms,
        )

        return {
            "document_id": document_id,
            "blocks_persisted": blocks_persisted_count,
            "chunks_persisted": chunks_persisted_count,
            "embeddings_persisted": emb_count,
            "facts_persisted": facts_count,
            "contradictions_found": contradictions_count,
            "duration_ms": duration_ms,
        }
    except Exception as exc:
        try:
            await asyncio.to_thread(
                _update_doc_progress_safe,
                user_client,
                storage_client,
                workspace_id,
                document_id,
                status="failed",
                progress=0,
                stage="failed",
                error_message=str(exc) or exc.__class__.__name__,
            )
        except Exception:
            pass
        raise
    finally:
        async with _ACTIVE_LOCK:
            _ACTIVE_TASKS.discard(document_id)


async def run_workspace_batch(
    *,
    workspace_id: str,
    document_ids: list[str],
    user_id: str,
    access_token: str,
    max_concurrency: int | None = None,
    run_intelligence: bool = True,
) -> list[dict | BaseException]:
    """Process multiple documents with bounded concurrency and one consistent contradiction pass."""
    limit = max(1, settings.document_concurrency if max_concurrency is None else max_concurrency)
    sem = asyncio.Semaphore(limit)

    async def _run_one(doc_id: str):
        async with sem:
            return await run_document_pipeline(
                workspace_id=workspace_id,
                document_id=doc_id,
                user_id=user_id,
                access_token=access_token,
                run_intelligence=run_intelligence,
                run_contradictions=False,
            )

    results = await asyncio.gather(*(_run_one(did) for did in document_ids), return_exceptions=True)

    if run_intelligence and any(not isinstance(r, BaseException) for r in results):
        user_client = get_user_scoped_client(access_token)
        ev_repo = EvidenceRepository(user_client)
        async with _get_ws_lock(workspace_id):
            ws_fact_rows = await asyncio.to_thread(ev_repo.list_facts, workspace_id)
            if len(ws_fact_rows) >= 2:
                from backend.schemas.evidence import EvidenceFact

                ws_facts = [EvidenceFact(**r) for r in ws_fact_rows]
                await detect_contradictions(
                    workspace_id=workspace_id,
                    facts=ws_facts,
                    evidence_repo=ev_repo,
                    user_id=user_id,
                )

    return list(results)

