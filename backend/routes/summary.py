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


class ExtractedTableItem(BaseModel):
    id: str
    document_id: UUID
    filename: str
    title: str
    page: int | None = None
    bbox: list[float] | None = None
    sheet_name: str | None = None
    row_range: list[int] | None = None
    extraction_method: str | None = None
    columns: list[str]
    rows: list[list[str]]
    raw_content: str


class TableListResponse(BaseModel):
    workspace_id: UUID
    total: int
    limit: int
    offset: int
    items: list[ExtractedTableItem]


class BlockListResponse(BaseModel):
    workspace_id: UUID
    total: int
    limit: int
    offset: int
    items: list[dict]


def _parse_table_block_content(content: str) -> tuple[list[str], list[list[str]]]:
    """Parse pipe-delimited or tab-delimited table block text into columns and rows."""
    lines = [line.strip() for line in (content or "").splitlines() if line.strip()]
    parsed_rows: list[list[str]] = []

    for line in lines:
        if line.startswith("Sheet:") or line.startswith("Columns:") or line.startswith("Rows:"):
            continue
        if "|" in line:
            cells = [cell.strip() for cell in line.strip("|").split("|")]
            if all(not c or set(c) <= {"-", ":"} for c in cells):
                continue
            parsed_rows.append(cells)
        elif "\t" in line:
            parsed_rows.append([cell.strip() for cell in line.split("\t")])

    if not parsed_rows:
        fallback = [[line] for line in lines[:50]]
        return (["Value"], fallback) if fallback else (["Value"], [])

    width = max(len(r) for r in parsed_rows)
    if width == 0:
        return (["Value"], [])

    normalized = [r + [""] * (width - len(r)) for r in parsed_rows]
    if len(normalized) == 1:
        return ([f"Column {i + 1}" for i in range(width)], normalized)
    return (normalized[0], normalized[1:])


def _format_table_title(row: dict) -> str:
    filename = row.get("filename") or "Document"
    sheet_name = row.get("sheet_name")
    row_range = row.get("row_range")
    page = row.get("page")
    if sheet_name:
        suffix = f" (Rows {row_range[0]}–{row_range[1]})" if isinstance(row_range, list) and len(row_range) == 2 else ""
        return f"{filename} · {sheet_name}{suffix}"
    if isinstance(row_range, list) and len(row_range) == 2:
        return f"{filename} (Rows {row_range[0]}–{row_range[1]})"
    if page is not None:
        return f"{filename} (Page {page})"
    return filename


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


@router.get("/tables", response_model=TableListResponse)
def get_workspace_tables(
    workspace_id: UUID,
    document_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Retrieve paginated extracted table blocks with bounding-box or sheet-row citations."""
    try:
        client = get_user_client(current_user)
    except SupabaseClientError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

    _verify_workspace(client, workspace_id, current_user.user_id)

    q = (
        client.table("extracted_blocks")
        .select(
            "block_id, document_id, filename, page, content, bbox, sheet_name, row_range, extraction_method, reading_order",
            count="exact",
        )
        .eq("workspace_id", str(workspace_id))
        .eq("type", "table")
    )
    if document_id is not None:
        q = q.eq("document_id", str(document_id))

    res = (
        q.order("document_id")
        .order("page")
        .order("reading_order")
        .order("block_id")
        .range(offset, offset + limit - 1)
        .execute()
    )
    rows = getattr(res, "data", None) or []
    total = getattr(res, "count", None)

    items: list[ExtractedTableItem] = []
    for row in rows:
        raw_content = row.get("content") or ""
        columns, table_rows = _parse_table_block_content(raw_content)
        items.append(
            ExtractedTableItem(
                id=str(row["block_id"]),
                document_id=row["document_id"],
                filename=row.get("filename") or "Document",
                title=_format_table_title(row),
                page=row.get("page"),
                bbox=row.get("bbox"),
                sheet_name=row.get("sheet_name"),
                row_range=row.get("row_range"),
                extraction_method=row.get("extraction_method"),
                columns=columns,
                rows=table_rows,
                raw_content=raw_content,
            )
        )

    return TableListResponse(
        workspace_id=workspace_id,
        total=total if total is not None else len(items),
        limit=limit,
        offset=offset,
        items=items,
    )


@router.get("/blocks", response_model=BlockListResponse)
def get_workspace_blocks(
    workspace_id: UUID,
    document_id: UUID | None = None,
    page: int | None = Query(default=None, ge=1),
    block_type: str | None = Query(default=None, alias="type"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Retrieve paginated extracted blocks with bounding-box and citation metadata."""
    try:
        client = get_user_client(current_user)
    except SupabaseClientError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

    _verify_workspace(client, workspace_id, current_user.user_id)

    q = (
        client.table("extracted_blocks")
        .select(
            "block_id, document_id, filename, page, type, content, bbox, reading_order, extraction_method, confidence, sheet_name, row_range",
            count="exact",
        )
        .eq("workspace_id", str(workspace_id))
    )
    if document_id is not None:
        q = q.eq("document_id", str(document_id))
    if page is not None:
        q = q.eq("page", page)
    if block_type is not None:
        q = q.eq("type", block_type)

    res = (
        q.order("document_id")
        .order("page")
        .order("reading_order")
        .order("block_id")
        .range(offset, offset + limit - 1)
        .execute()
    )
    rows = getattr(res, "data", None) or []
    total = getattr(res, "count", None)
    return BlockListResponse(
        workspace_id=workspace_id,
        total=total if total is not None else len(rows),
        limit=limit,
        offset=offset,
        items=rows,
    )

