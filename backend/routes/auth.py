from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from backend.auth import AuthenticatedUser, get_current_user
from backend.database.supabase_client import get_supabase_auth_client

router = APIRouter(prefix="/auth", tags=["auth"])


class AuthCredentials(BaseModel):
    email: str = Field(min_length=3, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=6)


class AuthResponse(BaseModel):
    user_id: str
    email: str | None = None
    access_token: str | None = None
    refresh_token: str | None = None
    token_type: str = "bearer"
    expires_in: int | None = None
    email_confirmation_required: bool = False


def _format_auth_response(result) -> AuthResponse:
    user = getattr(result, "user", None)
    session = getattr(result, "session", None)
    if user is None or not getattr(user, "id", None):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed.",
        )

    return AuthResponse(
        user_id=str(user.id),
        email=getattr(user, "email", None),
        access_token=getattr(session, "access_token", None) if session else None,
        refresh_token=getattr(session, "refresh_token", None) if session else None,
        token_type=getattr(session, "token_type", "bearer") if session else "bearer",
        expires_in=getattr(session, "expires_in", None) if session else None,
        email_confirmation_required=session is None,
    )


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register(payload: AuthCredentials):
    """Register a new user in Supabase Auth."""
    try:
        client = get_supabase_auth_client()
        result = client.auth.sign_up({"email": payload.email, "password": payload.password})
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=getattr(exc, "message", str(exc)),
        ) from exc

    return _format_auth_response(result)


@router.post("/login", response_model=AuthResponse)
def login(payload: AuthCredentials):
    """Sign in an existing user with email and password via Supabase Auth."""
    try:
        client = get_supabase_auth_client()
        result = client.auth.sign_in_with_password(
            {"email": payload.email, "password": payload.password}
        )
    except RuntimeError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=getattr(exc, "message", str(exc)),
        ) from exc

    return _format_auth_response(result)


@router.get("/me", response_model=AuthenticatedUser)
def auth_me(current_user: AuthenticatedUser = Depends(get_current_user)):
    """Return the currently authenticated user's claims."""
    return current_user
