from functools import lru_cache

from supabase import Client, ClientOptions, create_client

from backend.config import settings


def _require_supabase_url() -> str:
    if not settings.supabase_url:
        raise RuntimeError("SUPABASE_URL is not configured.")
    return settings.supabase_url


@lru_cache(maxsize=1)
def get_supabase_client() -> Client:
    """Return a singleton Supabase admin client using the backend secret key."""
    url = _require_supabase_url()
    if not settings.supabase_secret_key:
        raise RuntimeError("SUPABASE_SECRET_KEY is not configured.")
    return create_client(
        url,
        settings.supabase_secret_key,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )


@lru_cache(maxsize=1)
def get_supabase_auth_client() -> Client:
    """Return a singleton Supabase client using the publishable/anon key."""
    url = _require_supabase_url()
    key = settings.supabase_publishable_key or settings.supabase_secret_key
    if not key:
        raise RuntimeError("SUPABASE_PUBLISHABLE_KEY is not configured.")
    return create_client(
        url,
        key,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )


def get_user_scoped_client(access_token: str) -> Client:
    """Return a Supabase client scoped to the user's JWT so RLS policies apply."""
    url = _require_supabase_url()
    if not settings.supabase_publishable_key:
        raise RuntimeError("SUPABASE_PUBLISHABLE_KEY is not configured.")
    return create_client(
        url,
        settings.supabase_publishable_key,
        options=ClientOptions(
            auto_refresh_token=False,
            persist_session=False,
            headers={"Authorization": f"Bearer {access_token}"},
        ),
    )

