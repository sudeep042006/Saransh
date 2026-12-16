from functools import lru_cache

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from pydantic import BaseModel

from backend.config import settings
from backend.database.supabase_client import get_supabase_auth_client

_bearer_scheme = HTTPBearer(auto_error=False)
_ASYMMETRIC_ALGS = ("ES256", "RS256", "EdDSA")


class AuthenticatedUser(BaseModel):
    """Verified Supabase user extracted from the request Bearer JWT."""

    user_id: str
    email: str | None = None
    role: str | None = None
    access_token: str


@lru_cache(maxsize=1)
def _get_jwk_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_keys=True)


def _verify_jwt_locally(token: str) -> dict | None:
    """Verify a Supabase JWT locally via JWKS or HS256 secret.

    Returns decoded claims if local verification is configured for the token's
    algorithm, or None if we should fall back to Supabase Auth API verification.
    """
    try:
        header = jwt.get_unverified_header(token)
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed authentication token.",
        ) from exc

    alg = header.get("alg")

    if alg in _ASYMMETRIC_ALGS and settings.resolved_jwks_url:
        jwk_client = _get_jwk_client(settings.resolved_jwks_url)
        signing_key = jwk_client.get_signing_key_from_jwt(token)
        return jwt.decode(
            token,
            signing_key.key,
            algorithms=[alg],
            audience="authenticated",
        )

    if alg == "HS256" and settings.supabase_jwt_secret:
        return jwt.decode(
            token,
            settings.supabase_jwt_secret,
            algorithms=["HS256"],
            audience="authenticated",
        )

    return None


def _verify_via_supabase_api(token: str) -> AuthenticatedUser:
    """Fallback verification using Supabase Auth API get_user(token)."""
    try:
        client = get_supabase_auth_client()
        response = client.auth.get_user(token)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
        ) from exc

    user = getattr(response, "user", None)
    if user is None or not getattr(user, "id", None):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired authentication token.",
        )

    return AuthenticatedUser(
        user_id=str(user.id),
        email=getattr(user, "email", None),
        role=getattr(user, "role", None),
        access_token=token,
    )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
) -> AuthenticatedUser:
    """FastAPI dependency that validates the Supabase Bearer JWT and returns the user."""
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication token.",
        )

    token = credentials.credentials

    try:
        claims = _verify_jwt_locally(token)
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication token has expired.",
        ) from exc
    except jwt.PyJWKClientError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unable to verify token signing key.",
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        ) from exc

    if claims is None:
        return _verify_via_supabase_api(token)

    user_id = claims.get("sub")
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token missing subject claim.",
        )

    return AuthenticatedUser(
        user_id=str(user_id),
        email=claims.get("email"),
        role=claims.get("role"),
        access_token=token,
    )

