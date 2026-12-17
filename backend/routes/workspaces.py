from __future__ import annotations

from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator

from backend.auth import AuthenticatedUser, get_current_user
from backend.database.supabase_client import (
    SupabaseClientError,
    get_storage_bucket_name,
    get_supabase_client,
    get_user_client,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


class WorkspaceCreate(BaseModel):
    """Payload to create a new workspace; user_id is derived strictly from auth."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=120)
    description: str | None = Field(default=None, max_length=1000)

    @field_validator("name")
    @classmethod
    def _validate_non_empty_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("Workspace name must not be empty.")
        return value.strip()


class WorkspaceResponse(BaseModel):
    id: UUID
    user_id: UUID
    name: str
    description: str | None = None
    created_at: datetime
    updated_at: datetime


@router.post("", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
def create_workspace(
    payload: WorkspaceCreate,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Create a workspace owned by the authenticated user."""
    try:
        client = get_user_client(current_user)
        res = (
            client.table("workspaces")
            .insert(
                {
                    "user_id": current_user.user_id,
                    "name": payload.name,
                    "description": payload.description,
                }
            )
            .execute()
        )
    except SupabaseClientError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to create workspace.",
        ) from exc

    rows = getattr(res, "data", None) or []
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Workspace creation returned no record.",
        )
    return rows[0]


@router.get("", response_model=list[WorkspaceResponse])
def list_workspaces(current_user: AuthenticatedUser = Depends(get_current_user)):
    """List workspaces owned by the authenticated user."""
    try:
        client = get_user_client(current_user)
        res = (
            client.table("workspaces")
            .select("id, user_id, name, description, created_at, updated_at")
            .eq("user_id", current_user.user_id)
            .order("created_at", desc=True)
            .execute()
        )
    except SupabaseClientError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to list workspaces.",
        ) from exc

    return getattr(res, "data", None) or []


@router.get("/{workspace_id}", response_model=WorkspaceResponse)
def get_workspace(
    workspace_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Retrieve a single workspace if owned by the authenticated user."""
    try:
        client = get_user_client(current_user)
        res = (
            client.table("workspaces")
            .select("id, user_id, name, description, created_at, updated_at")
            .eq("id", str(workspace_id))
            .eq("user_id", current_user.user_id)
            .limit(1)
            .execute()
        )
    except SupabaseClientError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to retrieve workspace.",
        ) from exc

    rows = getattr(res, "data", None) or []
    if not rows:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found.",
        )
    return rows[0]


@router.delete("/{workspace_id}", status_code=status.HTTP_200_OK)
def delete_workspace(
    workspace_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Permanently delete a workspace, its database records, and its uploaded storage files."""
    ws_str = str(workspace_id)
    try:
        client = get_user_client(current_user)
        ws_rows = (
            client.table("workspaces")
            .select("id")
            .eq("id", ws_str)
            .eq("user_id", current_user.user_id)
            .limit(1)
            .execute()
            .data
            or []
        )
        if not ws_rows:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Workspace not found.",
            )

        doc_rows = (
            client.table("documents")
            .select("storage_bucket, storage_path")
            .eq("workspace_id", ws_str)
            .execute()
            .data
            or []
        )

        # Remove uploaded files from Supabase Storage (best-effort per bucket)
        by_bucket: dict[str, list[str]] = {}
        default_bucket = get_storage_bucket_name()
        for doc in doc_rows:
            spath = doc.get("storage_path")
            if spath:
                bname = doc.get("storage_bucket") or default_bucket
                by_bucket.setdefault(bname, []).append(spath)

        if by_bucket:
            admin = get_supabase_client()
            for bname, paths in by_bucket.items():
                try:
                    admin.storage.from_(bname).remove(paths)
                except Exception:
                    pass

        client.table("workspaces").delete().eq("id", ws_str).eq("user_id", current_user.user_id).execute()
    except HTTPException:
        raise
    except SupabaseClientError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to delete workspace.",
        ) from exc

    return {"deleted": True, "workspace_id": ws_str}

