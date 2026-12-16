from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from backend.auth import AuthenticatedUser, get_current_user
from backend.database.supabase_client import SupabaseClientError
from backend.services.intelligence.summarizer import (
    QuestionAnswerResponse,
    answer_question,
)
from backend.services.providers.llm_router import LLMAuthError, LLMError
from backend.services.retrieval.hybrid_search import (
    HybridSearchAuthError,
    HybridSearchResponse,
    hybrid_search,
)

router = APIRouter(prefix="/workspaces/{workspace_id}", tags=["search"])


class SearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    document_ids: list[UUID] | None = None
    candidate_limit: int = Field(default=20, ge=1, le=100)
    top_k: int = Field(default=10, ge=1, le=100)


@router.post("/search", response_model=HybridSearchResponse)
async def search_workspace(
    workspace_id: UUID,
    payload: SearchRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Run hybrid semantic + keyword RRF search across workspace chunks."""
    try:
        return await hybrid_search(
            workspace_id=workspace_id,
            query=payload.query,
            user=current_user,
            document_ids=payload.document_ids,
            candidate_limit=payload.candidate_limit,
            top_k=payload.top_k,
        )
    except HybridSearchAuthError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except SupabaseClientError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc


@router.post("/qa", response_model=QuestionAnswerResponse)
async def ask_workspace_question(
    workspace_id: UUID,
    payload: SearchRequest,
    current_user: AuthenticatedUser = Depends(get_current_user),
):
    """Answer a question using hybrid retrieval and return verified citations."""
    try:
        return await answer_question(
            workspace_id=workspace_id,
            query=payload.query,
            user=current_user,
            document_ids=payload.document_ids,
            candidate_limit=payload.candidate_limit,
            top_k=payload.top_k,
        )
    except HybridSearchAuthError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except LLMAuthError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc
    except SupabaseClientError as exc:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)) from exc

