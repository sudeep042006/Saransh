from __future__ import annotations

import asyncio
import json
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from backend.auth import AuthenticatedUser, get_current_user
from backend.database.supabase_client import SupabaseClientError, get_user_client
from backend.services.processing.orchestrator import get_live_document_progress

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["progress"])


class DocumentProgressItem(BaseModel):
    document_id: UUID
    filename: str
    processing_status: str
    progress_percent: int
    current_stage: str | None = None
    processed_pages: int = 0
    page_count: int | None = None
    failed_regions_count: int = 0
    error_message: str | None = None
    ingestion_duration_ms: int | None = None
    analysis_completed_batches: int | None = None
    analysis_total_batches: int | None = None
    facts_extracted: int | None = None
    updated_at: datetime


class WorkspaceProgressResponse(BaseModel):
    workspace_id: UUID
    total_documents: int
    completed: int
    processing: int
    pending: int
    failed: int
    overall_progress_percent: int
    documents: list[DocumentProgressItem]


_ACTIVE_STATES = frozenset(
    {"triaging", "extracting", "ocr_processing", "aggregating", "indexing", "analyzing"}
)


def _fetch_workspace_progress(user: AuthenticatedUser, workspace_id: UUID) -> WorkspaceProgressResponse:
    try:
        client = get_user_client(user)
    except SupabaseClientError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

    ws = (
        client.table("workspaces")
        .select("id")
        .eq("id", str(workspace_id))
        .eq("user_id", user.user_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")

    rows = (
        client.table("documents")
        .select(
            "id, filename, processing_status, progress_percent, current_stage, "
            "processed_pages, page_count, failed_regions_count, error_message, "
            "ingestion_duration_ms, updated_at"
        )
        .eq("workspace_id", str(workspace_id))
        .order("created_at")
        .execute()
        .data
        or []
    )

    items: list[DocumentProgressItem] = []
    for r in rows:
        doc_status = r["processing_status"]
        pct = int(r.get("progress_percent") or 0)
        stage = r.get("current_stage")
        done_pages = int(r.get("processed_pages") or 0)
        page_count = r.get("page_count")
        analysis_done = None
        analysis_total = None
        facts_extracted = None
        if doc_status in _ACTIVE_STATES:
            live = get_live_document_progress(str(r["id"]))
            if live is not None:
                done_pages = max(done_pages, int(live.get("processed_pages") or 0))
                if live.get("page_count") is not None:
                    page_count = live["page_count"]
                pct = max(pct, int(live.get("progress_percent") or 0))
                if live.get("current_stage"):
                    stage = live["current_stage"]
                analysis_done = live.get("analysis_completed_batches")
                analysis_total = live.get("analysis_total_batches")
                facts_extracted = live.get("facts_extracted")
        items.append(
            DocumentProgressItem(
                document_id=r["id"],
                filename=r["filename"],
                processing_status=doc_status,
                progress_percent=pct,
                current_stage=stage,
                processed_pages=done_pages,
                page_count=page_count,
                failed_regions_count=int(r.get("failed_regions_count") or 0),
                error_message=r.get("error_message"),
                ingestion_duration_ms=r.get("ingestion_duration_ms"),
                analysis_completed_batches=analysis_done,
                analysis_total_batches=analysis_total,
                facts_extracted=facts_extracted,
                updated_at=r["updated_at"],
            )
        )

    total = len(items)
    completed = sum(1 for i in items if i.processing_status == "completed")
    failed = sum(1 for i in items if i.processing_status == "failed")
    processing = sum(1 for i in items if i.processing_status in _ACTIVE_STATES)
    pending = sum(1 for i in items if i.processing_status == "pending")
    overall = round(sum(i.progress_percent for i in items) / total) if total else 0

    return WorkspaceProgressResponse(
        workspace_id=workspace_id,
        total_documents=total,
        completed=completed,
        processing=processing,
        pending=pending,
        failed=failed,
        overall_progress_percent=overall,
        documents=items,
    )


@router.get("/progress", response_model=WorkspaceProgressResponse)
def get_workspace_progress(
    workspace_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Get processing progress across all documents in a workspace."""
    return _fetch_workspace_progress(current_user, workspace_id)


@router.get("/documents/{document_id}/progress", response_model=DocumentProgressItem)
def get_document_progress(
    workspace_id: UUID,
    document_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Get processing progress for a single document."""
    ws_progress = _fetch_workspace_progress(current_user, workspace_id)
    for item in ws_progress.documents:
        if item.document_id == document_id:
            return item
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")


@router.get("/progress/stream")
async def stream_workspace_progress(
    workspace_id: UUID,
    request: Request,
    poll_interval: float = Query(default=1.5, ge=0.5, le=10.0),
    max_events: int = Query(default=40, ge=1, le=200),
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Stream workspace processing progress updates via Server-Sent Events (SSE)."""
    # Verify ownership before opening stream
    await asyncio.to_thread(_fetch_workspace_progress, current_user, workspace_id)

    async def event_generator():
        for _ in range(max_events):
            if await request.is_disconnected():
                break
            snapshot = await asyncio.to_thread(_fetch_workspace_progress, current_user, workspace_id)
            yield f"event: progress\ndata: {json.dumps(snapshot.model_dump(mode='json'))}\n\n"
            if snapshot.total_documents > 0 and snapshot.processing == 0 and snapshot.pending == 0:
                break
            await asyncio.sleep(poll_interval)

    return StreamingResponse(event_generator(), media_type="text/event-stream")

