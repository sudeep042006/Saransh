from __future__ import annotations

import math
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

FactType = Literal[
    "entity",
    "metric",
    "date",
    "obligation",
    "condition",
    "exception",
    "statement",
]

_SARANSH_FACT_NAMESPACE = uuid5(NAMESPACE_URL, "https://saransh.ai/evidence_facts/v1")
_SARANSH_CONTRADICTION_NAMESPACE = uuid5(NAMESPACE_URL, "https://saransh.ai/contradictions/v1")

ContradictionClassification = Literal[
    "potential_contradiction",
    "legitimate_difference",
    "unresolved_conflict",
]


def deterministic_fact_id(
    document_id: str,
    block_id: str,
    fact_type: str,
    statement: str,
) -> str:
    """Generate a deterministic UUIDv5 for idempotent evidence_facts upserts."""
    seed = f"{document_id}:{block_id}:{fact_type}:{statement.strip().lower()}"
    return str(uuid5(_SARANSH_FACT_NAMESPACE, seed))


def deterministic_contradiction_id(
    workspace_id: str,
    fact_a_id: str,
    fact_b_id: str,
) -> str:
    """Generate a deterministic UUIDv5 for an unordered (fact_a_id, fact_b_id) pair."""
    a, b = sorted((str(fact_a_id), str(fact_b_id)))
    return str(uuid5(_SARANSH_CONTRADICTION_NAMESPACE, f"{workspace_id}:{a}:{b}"))


class ExtractedFactDraft(BaseModel):
    """Structured fact produced by the LLM before source-grounding."""

    model_config = ConfigDict(extra="ignore", str_strip_whitespace=True)

    block_id: str = Field(min_length=1)
    fact_type: FactType
    entity: str | None = None
    metric: str | None = None
    numeric_value: float | None = None
    raw_value: str | None = None
    unit: str | None = None
    fact_date: str | None = None
    reporting_period: str | None = None
    condition_text: str | None = None
    exception_text: str | None = None
    statement: str = Field(min_length=1)
    supporting_excerpt: str = Field(min_length=1)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    @field_validator("numeric_value", "confidence")
    @classmethod
    def _validate_finite(cls, value: float | None) -> float | None:
        if value is not None and not math.isfinite(value):
            return None
        return value


class BatchFactExtractionLLMResponse(BaseModel):
    """LLM batch output schema."""

    facts: list[ExtractedFactDraft] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _coerce_top_level_list(cls, data):
        if isinstance(data, list):
            return {"facts": data}
        return data


class EvidenceFact(BaseModel):
    """Source-grounded fact matching public.evidence_facts."""

    id: str
    workspace_id: str
    document_id: str
    block_id: str
    filename: str
    page: int | None = Field(default=None, ge=1)
    bbox: list[float] | None = None
    sheet_name: str | None = None
    row_range: list[int] | None = None
    fact_type: FactType
    entity: str | None = None
    metric: str | None = None
    numeric_value: float | None = None
    raw_value: str | None = None
    unit: str | None = None
    fact_date: str | None = None
    reporting_period: str | None = None
    condition_text: str | None = None
    exception_text: str | None = None
    statement: str = Field(min_length=1)
    supporting_excerpt: str = Field(min_length=1)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)

    def to_db_row(self) -> dict:
        """Serialize into exact public.evidence_facts columns."""
        UUID(self.id)
        UUID(self.workspace_id)
        UUID(self.document_id)
        return {
            "id": self.id,
            "workspace_id": self.workspace_id,
            "document_id": self.document_id,
            "block_id": self.block_id,
            "filename": self.filename,
            "page": self.page,
            "bbox": self.bbox,
            "sheet_name": self.sheet_name,
            "row_range": self.row_range,
            "fact_type": self.fact_type,
            "entity": self.entity,
            "metric": self.metric,
            "numeric_value": self.numeric_value,
            "raw_value": self.raw_value,
            "unit": self.unit,
            "fact_date": self.fact_date,
            "reporting_period": self.reporting_period,
            "condition_text": self.condition_text,
            "exception_text": self.exception_text,
            "statement": self.statement,
            "supporting_excerpt": self.supporting_excerpt,
            "confidence": self.confidence,
        }


class FactExtractionReport(BaseModel):
    workspace_id: str
    document_id: str
    total_blocks: int = 0
    eligible_blocks: int = 0
    processed_blocks: int = 0
    skipped_blocks: int = 0
    failed_blocks: int = 0
    rejected_llm_facts: int = 0
    facts_extracted: int = 0
    facts_persisted: int = 0
    api_requests: int = 0
    complete_coverage: bool = False
    batch_errors: list[str] = Field(default_factory=list)
    facts: list[EvidenceFact] = Field(default_factory=list)


class ContradictionRecord(BaseModel):
    """Cross-document or intra-document contradiction record preserving both source facts."""

    id: str
    workspace_id: str
    fact_a_id: str
    fact_b_id: str
    classification: ContradictionClassification
    entity: str | None = None
    metric: str | None = None
    reporting_period: str | None = None
    discrepancy_summary: str = Field(min_length=1)
    numeric_delta: float | None = None
    unit: str | None = None
    context_notes: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    fact_a: EvidenceFact
    fact_b: EvidenceFact

    def to_db_row(self) -> dict:
        """Serialize into exact public.contradictions columns."""
        UUID(self.id)
        UUID(self.workspace_id)
        UUID(self.fact_a_id)
        UUID(self.fact_b_id)
        notes = self.context_notes or ""
        if self.confidence is not None:
            conf_tag = f"[confidence={self.confidence:.2f}]"
            notes = f"{conf_tag} {notes}".strip()
        return {
            "id": self.id,
            "workspace_id": self.workspace_id,
            "fact_a_id": self.fact_a_id,
            "fact_b_id": self.fact_b_id,
            "classification": self.classification,
            "entity": self.entity,
            "metric": self.metric,
            "reporting_period": self.reporting_period,
            "discrepancy_summary": self.discrepancy_summary,
            "numeric_delta": self.numeric_delta,
            "unit": self.unit,
            "context_notes": notes or None,
        }


class ContradictionReport(BaseModel):
    workspace_id: str
    total_facts_analyzed: int = 0
    buckets_formed: int = 0
    pairs_evaluated: int = 0
    deterministic_comparisons: int = 0
    llm_comparisons: int = 0
    api_requests: int = 0
    failed_comparisons: int = 0
    skipped_pairs: int = 0
    contradictions_found: int = 0
    contradictions_persisted: int = 0
    complete_coverage: bool = True
    errors: list[str] = Field(default_factory=list)
    contradictions: list[ContradictionRecord] = Field(default_factory=list)

