from __future__ import annotations

import re
from typing import Any

from pydantic import BaseModel, Field

from backend.schemas.document import StructuredBlock
from backend.schemas.evidence import EvidenceFact
from backend.services.retrieval.hybrid_search import HybridSearchHit

_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_WORD_RE = re.compile(r"[a-z0-9]{3,}")
_STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "were", "was",
        "are", "has", "have", "had", "into", "under", "only", "total", "per",
    }
)


class SourceReference(BaseModel):
    """Authoritative source record used to ground and validate LLM citations."""

    source_id: str
    document_id: str
    filename: str
    page: int | None = None
    block_id: str
    bbox: list[float] | None = None
    sheet_name: str | None = None
    row_range: list[int] | None = None
    supporting_excerpt: str
    content: str


class Citation(BaseModel):
    """Validated, 1-based user-facing citation with full source pointer metadata."""

    citation_id: int = Field(ge=1)
    source_id: str
    document_id: str
    filename: str
    page: int | None = None
    block_id: str
    bbox: list[float] | None = None
    sheet_name: str | None = None
    row_range: list[int] | None = None
    supporting_excerpt: str


class CitedClaim(BaseModel):
    claim: str
    citation_ids: list[int] = Field(default_factory=list)
    verified: bool = False


class ValidatedCitationsResult(BaseModel):
    claims: list[CitedClaim] = Field(default_factory=list)
    citations: list[Citation] = Field(default_factory=list)
    rejected_citations: int = 0
    unsupported_claims: int = 0


def build_source_map_from_facts_and_blocks(
    facts: list[EvidenceFact | dict[str, Any]],
    blocks: list[StructuredBlock | dict[str, Any]] | None = None,
) -> dict[str, SourceReference]:
    """Build deterministic S1..Sn source map from facts and optional blocks."""
    source_map: dict[str, SourceReference] = {}
    idx = 1

    for f in facts:
        d = f.model_dump() if isinstance(f, BaseModel) else f
        sid = f"S{idx}"
        idx += 1
        source_map[sid] = SourceReference(
            source_id=sid,
            document_id=str(d["document_id"]),
            filename=d["filename"],
            page=d.get("page"),
            block_id=d["block_id"],
            bbox=d.get("bbox"),
            sheet_name=d.get("sheet_name"),
            row_range=d.get("row_range"),
            supporting_excerpt=d["supporting_excerpt"],
            content=f"{d.get('statement', '')} {d['supporting_excerpt']}".strip(),
        )

    for b in blocks or []:
        d = b.model_dump() if isinstance(b, BaseModel) else b
        content = (d.get("content") or "").strip()
        if not content or d.get("type") == "failed":
            continue
        sid = f"S{idx}"
        idx += 1
        source_map[sid] = SourceReference(
            source_id=sid,
            document_id=str(d["document_id"]),
            filename=d["filename"],
            page=d.get("page"),
            block_id=d["block_id"],
            bbox=d.get("bbox"),
            sheet_name=d.get("sheet_name"),
            row_range=d.get("row_range"),
            supporting_excerpt=content[:240],
            content=content,
        )

    return source_map


def build_source_map_from_hits(hits: list[HybridSearchHit]) -> dict[str, SourceReference]:
    """Build deterministic S1..Sn source map from HybridSearchHit objects."""
    source_map: dict[str, SourceReference] = {}
    for idx, hit in enumerate(hits, start=1):
        sid = f"S{idx}"
        source_map[sid] = SourceReference(
            source_id=sid,
            document_id=hit.document_id,
            filename=hit.filename,
            page=hit.page,
            block_id=hit.primary_block_id,
            bbox=hit.bbox,
            sheet_name=hit.sheet_name,
            row_range=hit.row_range,
            supporting_excerpt=hit.content[:240],
            content=hit.content,
        )
    return source_map


def _normalize_num(token: str) -> str:
    return token.replace(",", "")


def is_claim_supported_by_source(claim: str, source: SourceReference) -> bool:
    """Verify a claim shares key numbers or domain tokens with the cited source."""
    claim_lower = claim.lower()
    src_lower = f"{source.content} {source.supporting_excerpt}".lower()

    claim_nums = {_normalize_num(n) for n in _NUMBER_RE.findall(claim_lower)}
    src_nums = {_normalize_num(n) for n in _NUMBER_RE.findall(src_lower)}
    if claim_nums and not (claim_nums & src_nums):
        return False

    claim_words = {w for w in _WORD_RE.findall(claim_lower) if w not in _STOPWORDS}
    src_words = {w for w in _WORD_RE.findall(src_lower) if w not in _STOPWORDS}
    if not claim_words:
        return bool(claim_nums & src_nums)
    overlap = len(claim_words & src_words) / len(claim_words)
    return overlap >= 0.25 or bool(claim_nums & src_nums)


def validate_and_resolve_citations(
    raw_claims: list[tuple[str, list[str]]],
    source_map: dict[str, SourceReference],
) -> ValidatedCitationsResult:
    """Validate source_ids and claim support, deduplicating citations into 1-based IDs."""
    citation_index: dict[tuple[str, str, str], Citation] = {}
    ordered_citations: list[Citation] = []
    validated_claims: list[CitedClaim] = []
    rejected = 0
    unsupported = 0

    for claim_text, source_ids in raw_claims:
        clean_claim = claim_text.strip()
        if not clean_claim:
            continue

        claim_cids: list[int] = []
        for sid in source_ids:
            src = source_map.get(sid)
            if src is None or not is_claim_supported_by_source(clean_claim, src):
                rejected += 1
                continue

            dedup_key = (src.document_id, src.block_id, src.supporting_excerpt)
            cit = citation_index.get(dedup_key)
            if cit is None:
                cit = Citation(
                    citation_id=len(ordered_citations) + 1,
                    source_id=src.source_id,
                    document_id=src.document_id,
                    filename=src.filename,
                    page=src.page,
                    block_id=src.block_id,
                    bbox=src.bbox,
                    sheet_name=src.sheet_name,
                    row_range=src.row_range,
                    supporting_excerpt=src.supporting_excerpt,
                )
                citation_index[dedup_key] = cit
                ordered_citations.append(cit)
            if cit.citation_id not in claim_cids:
                claim_cids.append(cit.citation_id)

        is_verified = len(claim_cids) > 0
        if not is_verified:
            unsupported += 1
        validated_claims.append(
            CitedClaim(claim=clean_claim, citation_ids=claim_cids, verified=is_verified)
        )

    return ValidatedCitationsResult(
        claims=validated_claims,
        citations=ordered_citations,
        rejected_citations=rejected,
        unsupported_claims=unsupported,
    )

