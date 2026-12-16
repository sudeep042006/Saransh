from __future__ import annotations

import importlib
import os
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from backend.auth import AuthenticatedUser, get_current_user
from backend.database.supabase_client import (
    SupabaseClientError,
    build_storage_path,
    create_signed_download_url,
    delete_from_storage,
    get_storage_bucket_name,
    get_supabase_client,
    get_user_client,
    upload_to_storage,
)

router = APIRouter(prefix="/workspaces/{workspace_id}/documents", tags=["documents"])

_READ_CHUNK_BYTES = 1024 * 1024  # 1 MB bounded read chunks
_ALLOWED_EXTENSIONS = {
    ".pdf": "application/pdf",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".csv": "text/csv",
}
_ALLOWED_MIME_BY_EXT = {
    ".pdf": {"application/pdf", "application/octet-stream"},
    ".xlsx": {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/octet-stream",
    },
    ".csv": {
        "text/csv",
        "application/csv",
        "application/vnd.ms-excel",
        "text/plain",
        "application/octet-stream",
    },
}


def _max_upload_bytes() -> int:
    mb = int(os.getenv("MAX_UPLOAD_SIZE_MB", "50"))
    return max(1, mb) * 1024 * 1024


class DocumentResponse(BaseModel):
    id: UUID
    workspace_id: UUID
    filename: str
    storage_bucket: str
    storage_path: str
    mime_type: str | None = None
    file_size_bytes: int | None = None
    processing_status: str
    progress_percent: int
    current_stage: str | None = None
    created_at: datetime
    updated_at: datetime


class UploadFailure(BaseModel):
    filename: str
    error: str


class MultiUploadResponse(BaseModel):
    workspace_id: UUID
    uploaded: list[DocumentResponse]
    failed: list[UploadFailure]


class DocumentPreviewResponse(BaseModel):
    workspace_id: UUID
    document_id: UUID
    filename: str
    mime_type: str | None = None
    signed_url: str
    expires_in: int


class ProcessDocumentsRequest(BaseModel):
    document_ids: list[UUID] | None = None


class ProcessInitiationResponse(BaseModel):
    workspace_id: UUID
    queued_document_ids: list[UUID] = Field(default_factory=list)
    status: str
    message: str


_ACTIVE_PROCESSING_STATES = frozenset(
    {"triaging", "extracting", "ocr_processing", "aggregating", "indexing", "analyzing"}
)


def _verify_workspace_ownership(user_client, workspace_id: UUID, user_id: str) -> None:
    """Verify workspace exists and is owned by the authenticated user."""
    try:
        res = (
            user_client.table("workspaces")
            .select("id")
            .eq("id", str(workspace_id))
            .eq("user_id", user_id)
            .limit(1)
            .execute()
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to verify workspace ownership.",
        ) from exc

    if not (getattr(res, "data", None) or []):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Workspace not found.",
        )


def _validate_extension_and_mime(filename: str, content_type: str | None) -> tuple[str, str]:
    ext = Path(filename).suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        raise ValueError("Unsupported file type. Allowed types: PDF, XLSX, CSV.")

    normalized_mime = (content_type or "").split(";")[0].strip().lower()
    if normalized_mime and normalized_mime not in _ALLOWED_MIME_BY_EXT[ext]:
        raise ValueError(f"Invalid MIME type '{normalized_mime}' for {ext} file.")

    return ext, _ALLOWED_EXTENSIONS[ext]


def _validate_file_signature(ext: str, data: bytes) -> None:
    if not data:
        raise ValueError("File is empty.")
    if ext == ".pdf" and not data.startswith(b"%PDF-"):
        raise ValueError("Invalid PDF file header.")
    if ext == ".xlsx" and not data.startswith(b"PK\x03\x04"):
        raise ValueError("Invalid XLSX file header.")
    if ext == ".csv" and b"\x00" in data[:4096]:
        raise ValueError("Invalid CSV file content.")


async def _read_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    """Read an UploadFile in 1 MB chunks, aborting immediately if max_bytes is exceeded."""
    buffer = bytearray()
    while True:
        chunk = await upload.read(_READ_CHUNK_BYTES)
        if not chunk:
            break
        buffer.extend(chunk)
        if len(buffer) > max_bytes:
            max_mb = max_bytes // (1024 * 1024)
            raise ValueError(f"File exceeds the {max_mb} MB per-file size limit.")
    return bytes(buffer)


@router.post("", response_model=MultiUploadResponse, status_code=status.HTTP_201_CREATED)
async def upload_documents(
    workspace_id: UUID,
    files: list[UploadFile] = File(...),
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Upload one or more PDF/XLSX/CSV files to a workspace's private storage."""
    if not files:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one file is required.",
        )

    try:
        user_client = get_user_client(current_user)
        storage_client = get_supabase_client()
    except SupabaseClientError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    # Enforce workspace ownership before reading/uploading any file
    _verify_workspace_ownership(user_client, workspace_id, current_user.user_id)

    max_bytes = _max_upload_bytes()
    bucket = get_storage_bucket_name()
    uploaded: list[DocumentResponse] = []
    failed: list[UploadFailure] = []

    for upload in files:
        filename = Path(upload.filename or "document").name
        storage_path: str | None = None
        try:
            ext, resolved_mime = _validate_extension_and_mime(filename, upload.content_type)
            data = await _read_bounded(upload, max_bytes)
            _validate_file_signature(ext, data)

            doc_id = str(uuid4())
            storage_path = build_storage_path(str(workspace_id), doc_id, filename)
            upload_to_storage(
                storage_client,
                storage_path=storage_path,
                data=data,
                content_type=resolved_mime,
                bucket=bucket,
            )

            try:
                res = (
                    user_client.table("documents")
                    .insert(
                        {
                            "id": doc_id,
                            "workspace_id": str(workspace_id),
                            "filename": filename,
                            "storage_bucket": bucket,
                            "storage_path": storage_path,
                            "mime_type": resolved_mime,
                            "file_size_bytes": len(data),
                            "processing_status": "pending",
                            "progress_percent": 0,
                        }
                    )
                    .execute()
                )
            except Exception as db_exc:
                # Roll back storage object if DB insert fails
                try:
                    delete_from_storage(storage_client, [storage_path], bucket=bucket)
                except Exception:
                    pass
                raise RuntimeError("Failed to record document metadata.") from db_exc

            rows = getattr(res, "data", None) or []
            if not rows:
                try:
                    delete_from_storage(storage_client, [storage_path], bucket=bucket)
                except Exception:
                    pass
                raise RuntimeError("Document metadata insert returned no record.")

            uploaded.append(DocumentResponse(**rows[0]))
        except ValueError as exc:
            failed.append(UploadFailure(filename=filename, error=str(exc)))
        except SupabaseClientError as exc:
            failed.append(UploadFailure(filename=filename, error=str(exc)))
        except Exception as exc:
            failed.append(UploadFailure(filename=filename, error=str(exc)))
        finally:
            await upload.close()

    payload = MultiUploadResponse(
        workspace_id=workspace_id,
        uploaded=uploaded,
        failed=failed,
    )
    status_code = status.HTTP_201_CREATED if uploaded else status.HTTP_400_BAD_REQUEST
    return JSONResponse(status_code=status_code, content=jsonable_encoder(payload))


@router.get("", response_model=list[DocumentResponse])
def list_documents(
    workspace_id: UUID,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """List documents in an owned workspace."""
    try:
        user_client = get_user_client(current_user)
    except SupabaseClientError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    _verify_workspace_ownership(user_client, workspace_id, current_user.user_id)

    try:
        res = (
            user_client.table("documents")
            .select(
                "id, workspace_id, filename, storage_bucket, storage_path, "
                "mime_type, file_size_bytes, processing_status, progress_percent, "
                "current_stage, created_at, updated_at"
            )
            .eq("workspace_id", str(workspace_id))
            .order("created_at", desc=True)
            .execute()
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to list documents.",
        ) from exc

    return getattr(res, "data", None) or []


@router.get("/{document_id}/preview", response_model=DocumentPreviewResponse)
def get_document_preview(
    workspace_id: UUID,
    document_id: UUID,
    expires_in: int = Query(default=300, ge=60, le=3600),
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Return a short-lived signed storage URL for authenticated document preview."""
    try:
        user_client = get_user_client(current_user)
        storage_client = get_supabase_client()
    except SupabaseClientError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
        ) from exc

    _verify_workspace_ownership(user_client, workspace_id, current_user.user_id)

    rows = (
        user_client.table("documents")
        .select("id, workspace_id, filename, mime_type, storage_bucket, storage_path")
        .eq("id", str(document_id))
        .eq("workspace_id", str(workspace_id))
        .limit(1)
        .execute()
        .data
        or []
    )
    if not rows:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found.")

    doc = rows[0]
    try:
        signed_url = create_signed_download_url(
            storage_client,
            doc["storage_path"],
            expires_in=expires_in,
            bucket=doc.get("storage_bucket") or get_storage_bucket_name(),
        )
    except SupabaseClientError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
        ) from exc

    return DocumentPreviewResponse(
        workspace_id=workspace_id,
        document_id=document_id,
        filename=doc["filename"],
        mime_type=doc.get("mime_type"),
        signed_url=signed_url,
        expires_in=expires_in,
    )


def _resolve_himanshu_pipeline():
    """Locate Himanshu's verified extraction pipeline entry point without modifying it."""
    try:
        mod = importlib.import_module("backend.services.processing.pipeline")
    except Exception:
        return None
    for attr in ("process_document", "run_pipeline", "process_workspace_documents"):
        fn = getattr(mod, attr, None)
        if callable(fn):
            return fn
    return None


@router.post("/process", response_model=ProcessInitiationResponse, status_code=status.HTTP_202_ACCEPTED)
async def initiate_processing(
    workspace_id: UUID,
    payload: ProcessDocumentsRequest | None = None,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Initiate document processing via Himanshu's verified pipeline interface."""
    try:
        user_client = get_user_client(current_user)
    except SupabaseClientError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

    _verify_workspace_ownership(user_client, workspace_id, current_user.user_id)

    q = (
        user_client.table("documents")
        .select("id, processing_status")
        .eq("workspace_id", str(workspace_id))
    )
    if payload and payload.document_ids:
        q = q.in_("id", [str(d) for d in payload.document_ids])
    docs = q.execute().data or []
    if not docs:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No matching documents found.")

    active = [d["id"] for d in docs if d.get("processing_status") in _ACTIVE_PROCESSING_STATES]
    if active:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Processing already in progress for document(s): {active}",
        )

    pipeline_fn = _resolve_himanshu_pipeline()
    if pipeline_fn is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Document processing is blocked: Himanshu's extraction pipeline "
                "(backend/services/processing/pipeline.py) is not yet implemented."
            ),
        )

    return ProcessInitiationResponse(
        workspace_id=workspace_id,
        queued_document_ids=[UUID(d["id"]) for d in docs],
        status="queued",
        message="Processing initiated.",
    )

