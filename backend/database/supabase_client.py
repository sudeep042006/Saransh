from __future__ import annotations

import os
import re
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

from supabase import Client, ClientOptions, create_client

from backend.config import settings

if TYPE_CHECKING:
    from backend.auth.dependencies import AuthenticatedUser

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


class SupabaseClientError(RuntimeError):
    """Raised when a Supabase configuration, database, or storage operation fails."""


def get_storage_bucket_name() -> str:
    """Return the configured private Supabase Storage bucket name (default: 'saransh')."""
    bucket = os.getenv("SUPABASE_STORAGE_BUCKET", "").strip()
    return bucket or "saransh"


def _require_supabase_url() -> str:
    if not settings.supabase_url:
        raise SupabaseClientError("SUPABASE_URL is not configured.")
    return settings.supabase_url


def _sanitize_error_message(exc: Exception) -> str:
    """Strip any accidental secret/token substrings from exception text."""
    msg = str(exc) or exc.__class__.__name__
    for secret in (settings.supabase_secret_key, settings.supabase_publishable_key):
        if secret and secret in msg:
            msg = msg.replace(secret, "[REDACTED]")
    return msg


def _raise_safe_error(action: str, exc: Exception) -> None:
    raise SupabaseClientError(f"Supabase {action} failed: {_sanitize_error_message(exc)}") from exc


@lru_cache(maxsize=1)
def get_supabase_client() -> Client:
    """Return a singleton server-only privileged Supabase client (service/secret key).

    Bypasses RLS; use strictly for trusted backend-only operations.
    """
    url = _require_supabase_url()
    if not settings.supabase_secret_key:
        raise SupabaseClientError("SUPABASE_SECRET_KEY is not configured.")
    try:
        return create_client(
            url,
            settings.supabase_secret_key,
            options=ClientOptions(auto_refresh_token=False, persist_session=False),
        )
    except Exception as exc:
        _raise_safe_error("admin client initialization", exc)


@lru_cache(maxsize=1)
def get_supabase_auth_client() -> Client:
    """Return a stateless Supabase client using the publishable key for Auth API calls."""
    url = _require_supabase_url()
    if not settings.supabase_publishable_key:
        raise SupabaseClientError("SUPABASE_PUBLISHABLE_KEY is not configured.")
    try:
        return create_client(
            url,
            settings.supabase_publishable_key,
            options=ClientOptions(auto_refresh_token=False, persist_session=False),
        )
    except Exception as exc:
        _raise_safe_error("auth client initialization", exc)


def get_user_scoped_client(access_token: str) -> Client:
    """Create an isolated, per-request Supabase client scoped to a user's JWT.

    Never cached or shared across users; enforces PostgreSQL & Storage RLS.
    """
    if not access_token or not access_token.strip():
        raise SupabaseClientError("User access token is required.")
    url = _require_supabase_url()
    if not settings.supabase_publishable_key:
        raise SupabaseClientError("SUPABASE_PUBLISHABLE_KEY is not configured.")
    try:
        return create_client(
            url,
            settings.supabase_publishable_key,
            options=ClientOptions(
                auto_refresh_token=False,
                persist_session=False,
                headers={"Authorization": f"Bearer {access_token.strip()}"},
            ),
        )
    except Exception as exc:
        _raise_safe_error("user-scoped client initialization", exc)


def get_user_client(user: AuthenticatedUser) -> Client:
    """Convenience wrapper returning an RLS-enforced client for an AuthenticatedUser."""
    return get_user_scoped_client(user.access_token)


def build_storage_path(workspace_id: str, document_id: str, filename: str) -> str:
    """Build a deterministic, traversal-safe object path inside the saransh bucket."""
    clean_ws = workspace_id.strip().strip("/")
    clean_doc = document_id.strip().strip("/")
    base_name = Path(filename).name
    safe_name = _SAFE_FILENAME_RE.sub("_", base_name).strip("._") or "document"
    if not clean_ws or not clean_doc:
        raise SupabaseClientError("workspace_id and document_id are required for storage paths.")
    return f"{clean_ws}/{clean_doc}/{safe_name}"


def upload_to_storage(
    client: Client,
    storage_path: str,
    data: bytes,
    content_type: str = "application/octet-stream",
    bucket: str | None = None,
) -> str:
    """Upload bytes to the private saransh storage bucket and return the storage path."""
    bucket_name = bucket or get_storage_bucket_name()
    try:
        client.storage.from_(bucket_name).upload(
            path=storage_path,
            file=data,
            file_options={"content-type": content_type, "upsert": "false"},
        )
        return storage_path
    except Exception as exc:
        _raise_safe_error(f"storage upload ({bucket_name})", exc)


def download_from_storage(
    client: Client,
    storage_path: str,
    bucket: str | None = None,
) -> bytes:
    """Download file bytes from the private saransh storage bucket."""
    bucket_name = bucket or get_storage_bucket_name()
    try:
        return client.storage.from_(bucket_name).download(storage_path)
    except Exception as exc:
        _raise_safe_error(f"storage download ({bucket_name})", exc)


def create_signed_download_url(
    client: Client,
    storage_path: str,
    expires_in: int = 300,
    bucket: str | None = None,
) -> str:
    """Generate a short-lived signed URL for a private object in the saransh bucket."""
    bucket_name = bucket or get_storage_bucket_name()
    try:
        res = client.storage.from_(bucket_name).create_signed_url(storage_path, expires_in)
        signed_url = res.get("signedURL") or res.get("signedUrl")
        if not signed_url:
            raise SupabaseClientError("Signed URL missing from storage response.")
        return signed_url
    except SupabaseClientError:
        raise
    except Exception as exc:
        _raise_safe_error(f"signed URL creation ({bucket_name})", exc)


def delete_from_storage(
    client: Client,
    storage_paths: list[str],
    bucket: str | None = None,
) -> None:
    """Delete one or more objects from the private saransh storage bucket."""
    if not storage_paths:
        return
    bucket_name = bucket or get_storage_bucket_name()
    try:
        client.storage.from_(bucket_name).remove(storage_paths)
    except Exception as exc:
        _raise_safe_error(f"storage delete ({bucket_name})", exc)


def check_database_connectivity(client: Client | None = None) -> dict[str, str | bool]:
    """Verify PostgreSQL connectivity via PostgREST without exposing credentials."""
    target = client or get_supabase_client()
    try:
        target.table("workspaces").select("id").limit(1).execute()
        return {"ok": True, "detail": "Database reachable and workspaces table accessible."}
    except Exception as exc:
        return {"ok": False, "detail": _sanitize_error_message(exc)}


def check_storage_connectivity(
    client: Client | None = None,
    bucket: str | None = None,
) -> dict[str, str | bool]:
    """Verify Supabase Storage connectivity and private bucket availability."""
    target = client or get_supabase_client()
    bucket_name = bucket or get_storage_bucket_name()
    try:
        info = target.storage.get_bucket(bucket_name)
        is_public = getattr(info, "public", None)
        return {
            "ok": True,
            "bucket": bucket_name,
            "public": bool(is_public) if is_public is not None else False,
        }
    except Exception as exc:
        return {"ok": False, "bucket": bucket_name, "detail": _sanitize_error_message(exc)}
