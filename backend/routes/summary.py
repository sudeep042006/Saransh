from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

from backend.auth import AuthenticatedUser, get_current_user
from backend.database.supabase_client import SupabaseClientError, get_user_client
from backend.services.intelligence.summarizer import (
    WorkspaceSummaryResponse,
    summarize_workspace,
)
from backend.services.providers.llm_router import LLMAuthError, LLMError

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["intelligence"])


class SummaryRequest(BaseModel):
    document_ids: list[UUID] | None = None
    max_map_items: int = Field(default=15, ge=1, le=50)
    tree_reduce_fanout: int = Field(default=6, ge=2, le=20)


class EvidenceListResponse(BaseModel):
    workspace_id: UUID
    total: int
    limit: int
    offset: int
    items: list[dict]


class ContradictionListResponse(BaseModel):
    workspace_id: UUID
    total: int
    limit: int
    offset: int
    items: list[dict]


def _verify_workspace(client, workspace_id: UUID, user_id: str) -> None:
    ws = (
        client.table("workspaces")
        .select("id")
        .eq("id", str(workspace_id))
        .eq("user_id", user_id)
        .limit(1)
        .execute()
        .data
        or []
    )
    if not ws:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found.")


@router.post("/summary", response_model=WorkspaceSummaryResponse)
async def generate_workspace_summary(
    workspace_id: UUID,
    payload: SummaryRequest | None = None,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Generate a comprehensive cited summary across the workspace evidence ledger."""
    req = payload or SummaryRequest()
    try:
        return await summarize_workspace(
            workspace_id=workspace_id,
            user=current_user,
            document_ids=req.document_ids,
            max_map_items=req.max_map_items,
            tree_reduce_fanout=req.tree_reduce_fanout,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except LLMAuthError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except SupabaseClientError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


@router.get("/evidence", response_model=EvidenceListResponse)
def get_workspace_evidence(
    workspace_id: UUID,
    document_id: UUID | None = None,
    fact_type: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Retrieve paginated evidence ledger facts for a workspace."""
    try:
        client = get_user_client(current_user)
    except SupabaseClientError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

    _verify_workspace(client, workspace_id, current_user.user_id)

    q = client.table("evidence_facts").select("*", count="exact").eq("workspace_id", str(workspace_id))
    if document_id is not None:
        q = q.eq("document_id", str(document_id))
    if fact_type is not None:
        q = q.eq("fact_type", fact_type)

    res = q.order("created_at").range(offset, offset + limit - 1).execute()
    rows = getattr(res, "data", None) or []
    total = getattr(res, "count", None)
    return EvidenceListResponse(
        workspace_id=workspace_id,
        total=total if total is not None else len(rows),
        limit=limit,
        offset=offset,
        items=rows,
    )


@router.get("/contradictions", response_model=ContradictionListResponse)
def get_workspace_contradictions(
    workspace_id: UUID,
    classification: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Retrieve paginated detected contradictions for a workspace."""
    try:
        client = get_user_client(current_user)
    except SupabaseClientError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

    _verify_workspace(client, workspace_id, current_user.user_id)

    q = client.table("contradictions").select("*", count="exact").eq("workspace_id", str(workspace_id))
    if classification is not None:
        q = q.eq("classification", classification)

    res = q.order("created_at").range(offset, offset + limit - 1).execute()
    rows = getattr(res, "data", None) or []
    total = getattr(res, "count", None)
    return ContradictionListResponse(
        workspace_id=workspace_id,
        total=total if total is not None else len(rows),
        limit=limit,
        offset=offset,
        items=rows,
    )

