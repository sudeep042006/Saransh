from __future__ import annotations

import asyncio
import math
import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field

from backend.database.evidence_repository import EvidenceRepository
from backend.schemas.evidence import (
    ContradictionRecord,
    ContradictionReport,
    EvidenceFact,
    deterministic_contradiction_id,
)
from backend.services.providers.llm_router import LLMAuthError, LLMRouter, get_llm_router

_WS_RE = re.compile(r"\s+")
_SCALE_FACTORS: dict[str, float] = {
    "crore": 1e7,
    "crores": 1e7,
    "cr": 1e7,
    "lakh": 1e5,
    "lakhs": 1e5,
    "lac": 1e5,
    "billion": 1e9,
    "bn": 1e9,
    "million": 1e6,
    "m": 1e6,
    "thousand": 1e3,
    "k": 1e3,
}
_CURRENCIES = {"inr", "rs", "usd", "eur", "gbp"}
_ENTITY_SUFFIXES = frozenset(
    {"ltd", "limited", "inc", "incorporated", "corp", "corporation", "llc", "llp", "plc", "pvt", "private", "co"}
)
_GENERIC_ENTITIES = frozenset({"consolidated", "company", "group", "entity", "organization"})
_METRIC_ALIASES: dict[str, str] = {
    "revenue": "revenue",
    "total revenue": "revenue",
    "consolidated revenue": "revenue",
    "audited revenue": "revenue",
    "gross revenue": "revenue",
    "net revenue": "revenue",
    "operating revenue": "revenue",
    "revenue amount": "revenue",
    "sales": "revenue",
    "total sales": "revenue",
    "turnover": "revenue",
    "ebitda": "ebitda",
    "adjusted ebitda": "ebitda",
    "consolidated ebitda": "ebitda",
    "operating ebitda": "ebitda",
    "net profit": "net_profit",
    "net income": "net_profit",
    "profit after tax": "net_profit",
    "pat": "net_profit",
    "net earnings": "net_profit",
    "gross profit": "gross_profit",
    "gross margin": "gross_profit",
    "capex": "capex",
    "capital expenditure": "capital_expenditure",
    "capital expenditures": "capital_expenditure",
    "penalty rate": "penalty_rate",
    "liquidated damages": "penalty_rate",
    "liquidated damages cap": "penalty_rate",
    "force majeure notice": "force_majeure_notice",
    "notice period": "force_majeure_notice",
    "force majeure notice period": "force_majeure_notice",
}


_ID_CODE_RE = re.compile(r"\b[A-Z]{2,8}[-_]\d{2,}[A-Z0-9_-]*\b")
_LABELED_ID_RE = re.compile(
    r"\b(?:sku|product\s*id|item\s*id|contract\s*id|company\s*id|account\s*id|id|code)\s*[:#=-]?\s*([A-Za-z0-9][A-Za-z0-9_-]{2,})\b",
    re.IGNORECASE,
)
_SUPPLIER_RE = re.compile(
    r"\b(?:supplier|vendor|distributor|counterparty|manufacturer)\s*[:=-]\s*([^|;\n,]+)",
    re.IGNORECASE,
)
_SCOPE_CONSOLIDATED_RE = re.compile(r"\bconsolidated\b", re.IGNORECASE)
_SCOPE_STANDALONE_RE = re.compile(r"\b(?:standalone|parent[- ]only|unconsolidated)\b", re.IGNORECASE)


def _extract_identifiers(fact: EvidenceFact) -> set[str]:
    text = f"{fact.entity or ''} {fact.condition_text or ''} {fact.statement} {fact.supporting_excerpt}"
    ids = {m.upper() for m in _ID_CODE_RE.findall(text)}
    for m in _LABELED_ID_RE.findall(text):
        ids.add(m.upper())
    return ids


def _extract_scope(fact: EvidenceFact) -> str:
    text = f"{fact.entity or ''} {fact.metric or ''} {fact.condition_text or ''} {fact.statement}"
    has_con = bool(_SCOPE_CONSOLIDATED_RE.search(text))
    has_sta = bool(_SCOPE_STANDALONE_RE.search(text))
    if has_con and not has_sta:
        return "consolidated"
    if has_sta and not has_con:
        return "standalone"
    return ""


def _extract_supplier_or_row_context(fact: EvidenceFact) -> set[str]:
    """Extract supplier/vendor or non-numeric Markdown row attributes for context checks."""
    text = f"{fact.condition_text or ''} {fact.supporting_excerpt}"
    suppliers = {_norm_key(m) for m in _SUPPLIER_RE.findall(text) if _norm_key(m)}
    if suppliers:
        return suppliers
    if "|" in fact.supporting_excerpt:
        cells = [c.strip().lower() for c in fact.supporting_excerpt.strip("|").split("|")]
        # Keep non-numeric descriptive text cells (e.g., supplier/region) excluding entity/metric/unit
        ek = normalize_entity(fact.entity)
        mk = normalize_metric(fact.metric)
        extra = {
            c for c in cells
            if c and not re.fullmatch(r"[-+]?[\d,.\s%]+", c)
            and c not in {ek, mk, _norm_key(fact.unit), _norm_key(fact.reporting_period)}
            and not _ID_CODE_RE.search(c.upper())
        }
        return extra
    return set()


def _check_entity_and_context_compatibility(
    fa: EvidenceFact,
    fb: EvidenceFact,
) -> tuple[bool, str | None]:
    """Return (is_comparable, non_contradiction_reason_if_any).

    Prevents false positives when facts have different unique IDs (SKU/contract/etc.),
    missing IDs on one side, different scopes (consolidated vs standalone), or
    different suppliers/counterparties.
    """
    ids_a = _extract_identifiers(fa)
    ids_b = _extract_identifiers(fb)
    if ids_a and ids_b:
        if not (ids_a & ids_b):
            return False, "different_identifiers"
    elif ids_a or ids_b:
        # One fact specifies a concrete SKU/ID and the other lacks it -> do not assume equivalence
        return False, "missing_identifier_context"

    scope_a = _extract_scope(fa)
    scope_b = _extract_scope(fb)
    if scope_a and scope_b and scope_a != scope_b:
        return False, f"different_scope ({scope_a} vs {scope_b})"

    sup_a = _extract_supplier_or_row_context(fa)
    sup_b = _extract_supplier_or_row_context(fb)
    if sup_a and sup_b and not (sup_a & sup_b):
        return False, "different_supplier_or_context"

    return True, None


def normalize_entity(entity: str | None) -> str:
    if not entity:
        return ""
    # Strip any embedded SKU/ID prefix like "PRD-1401 | Eye Mask" -> "Eye Mask" for bucketing
    cleaned = _ID_CODE_RE.sub(" ", entity)
    cleaned = re.sub(r"[|,.;:]+", " ", cleaned.lower())
    tokens = [t for t in cleaned.split() if t]
    while tokens and tokens[-1] in _ENTITY_SUFFIXES:
        tokens.pop()
    joined = " ".join(tokens)
    return "" if joined in _GENERIC_ENTITIES else joined


def normalize_metric(metric: str | None) -> str:
    if not metric:
        return ""
    cleaned = re.sub(r"[_-]+", " ", metric.lower())
    cleaned = re.sub(r"[^a-z0-9\s%]", " ", cleaned)
    collapsed = _WS_RE.sub(" ", cleaned).strip()
    return _METRIC_ALIASES.get(collapsed, collapsed)


def _format_fact_loc(f: EvidenceFact) -> str:
    if f.page is not None:
        return f"{f.filename}, p.{f.page}"
    if f.sheet_name:
        rows = f" rows {f.row_range[0]}-{f.row_range[1]}" if f.row_range else ""
        return f"{f.filename}, sheet '{f.sheet_name}'{rows}"
    return f.filename


class ContradictionLLMClassification(BaseModel):
    classification: Literal[
        "potential_contradiction",
        "legitimate_difference",
        "unresolved_conflict",
        "no_conflict",
    ]
    explanation: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)


def _norm_key(text: str | None) -> str:
    if not text:
        return ""
    return _WS_RE.sub(" ", text.strip().lower())


def normalize_period(period: str | None, fact_date: str | None = None) -> str:
    raw = _norm_key(period or fact_date)
    if not raw:
        return ""
    fy_match = re.search(r"fy\s*(?:20)?(\d{2})", raw)
    if fy_match:
        return f"fy20{fy_match.group(1)}"
    for fmt in ("%Y-%m-%d", "%B %d, %Y", "%b %d, %Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return raw


def normalize_numeric_unit(
    numeric_value: float | None,
    unit: str | None,
    raw_value: str | None = None,
) -> tuple[float | None, str | None, str]:
    """Normalize numeric value & unit into (base_value, base_unit, display_unit)."""
    if numeric_value is None or not math.isfinite(numeric_value):
        return None, None, unit or ""

    unit_text = _norm_key(unit) or _norm_key(raw_value)
    tokens = re.findall(r"[a-z%]+", unit_text)

    if "%" in unit_text or "percent" in tokens or "percentage" in tokens:
        return float(numeric_value), "percent", unit or "%"

    currency = next((t for t in tokens if t in _CURRENCIES), None)
    if currency == "rs":
        currency = "inr"
    scale = 1.0
    for t in tokens:
        if t in _SCALE_FACTORS:
            scale = _SCALE_FACTORS[t]
            break

    if currency:
        return float(numeric_value) * scale, currency, unit or currency.upper()
    if scale != 1.0:
        return float(numeric_value) * scale, "count", unit or ""
    if tokens:
        return float(numeric_value), "_".join(tokens), unit or ""
    return float(numeric_value), "scalar", unit or ""


def _qualifiers_differ(fa: EvidenceFact, fb: EvidenceFact) -> bool:
    cond_a, cond_b = _norm_key(fa.condition_text), _norm_key(fb.condition_text)
    exc_a, exc_b = _norm_key(fa.exception_text), _norm_key(fb.exception_text)
    return (cond_a != cond_b and (cond_a or cond_b)) or (exc_a != exc_b and (exc_a or exc_b))


def _canonical_pair(fa: EvidenceFact, fb: EvidenceFact) -> tuple[EvidenceFact, EvidenceFact]:
    return (fa, fb) if fa.id < fb.id else (fb, fa)


def _compare_numeric_pair(
    workspace_id: str,
    fa: EvidenceFact,
    fb: EvidenceFact,
    *,
    rel_tolerance: float = 0.005,
) -> ContradictionRecord | None:
    """Deterministic comparison for two numeric facts in the same entity/metric/period bucket."""
    val_a, base_unit_a, disp_a = normalize_numeric_unit(fa.numeric_value, fa.unit, fa.raw_value)
    val_b, base_unit_b, disp_b = normalize_numeric_unit(fb.numeric_value, fb.unit, fb.raw_value)
    if val_a is None or val_b is None:
        return None

    fa_c, fb_c = _canonical_pair(fa, fb)
    cid = deterministic_contradiction_id(workspace_id, fa_c.id, fb_c.id)

    if base_unit_a != base_unit_b and base_unit_a not in ("scalar", None) and base_unit_b not in ("scalar", None):
        return ContradictionRecord(
            id=cid,
            workspace_id=workspace_id,
            fact_a_id=fa_c.id,
            fact_b_id=fb_c.id,
            classification="unresolved_conflict",
            entity=fa.entity or fb.entity,
            metric=fa.metric or fb.metric,
            reporting_period=normalize_period(fa.reporting_period or fb.reporting_period) or None,
            discrepancy_summary=f"Incompatible units ({disp_a or base_unit_a} vs {disp_b or base_unit_b}) prevent direct numeric comparison.",
            numeric_delta=None,
            unit=f"{disp_a} vs {disp_b}".strip(),
            context_notes="Different units/currencies require manual conversion.",
            confidence=0.7,
            fact_a=fa_c,
            fact_b=fb_c,
        )

    diff = abs(val_a - val_b)
    denom = max(abs(val_a), abs(val_b), 1e-12)
    rel_diff = diff / denom

    # Equivalent after unit/scale normalization
    if diff == 0.0:
        return None

    # Rounding tolerance
    if rel_diff <= rel_tolerance:
        return ContradictionRecord(
            id=cid,
            workspace_id=workspace_id,
            fact_a_id=fa_c.id,
            fact_b_id=fb_c.id,
            classification="legitimate_difference",
            entity=fa.entity or fb.entity,
            metric=fa.metric or fb.metric,
            reporting_period=normalize_period(fa.reporting_period or fb.reporting_period) or None,
            discrepancy_summary=f"Minor rounding difference ({rel_diff * 100:.2f}%): '{fa.raw_value or fa.numeric_value}' vs '{fb.raw_value or fb.numeric_value}'.",
            numeric_delta=round(diff, 4),
            unit=disp_a or disp_b or base_unit_a,
            context_notes="Within 0.5% rounding tolerance.",
            confidence=0.95,
            fact_a=fa_c,
            fact_b=fb_c,
        )

    # Differing conditions/exceptions -> legitimate difference unless proven otherwise
    if _qualifiers_differ(fa, fb):
        return ContradictionRecord(
            id=cid,
            workspace_id=workspace_id,
            fact_a_id=fa_c.id,
            fact_b_id=fb_c.id,
            classification="legitimate_difference",
            entity=fa.entity or fb.entity,
            metric=fa.metric or fb.metric,
            reporting_period=normalize_period(fa.reporting_period or fb.reporting_period) or None,
            discrepancy_summary=f"Values differ ('{fa.raw_value or fa.numeric_value}' vs '{fb.raw_value or fb.numeric_value}') under different conditions/exceptions.",
            numeric_delta=round(diff, 4),
            unit=disp_a or disp_b or base_unit_a,
            context_notes=f"Qualifiers differ: ({fa.condition_text or fa.exception_text}) vs ({fb.condition_text or fb.exception_text}).",
            confidence=0.85,
            fact_a=fa_c,
            fact_b=fb_c,
        )

    # Scale delta back to original display unit if both shared the same display scale
    display_delta = round(abs((fa.numeric_value or 0.0) - (fb.numeric_value or 0.0)), 4) if _norm_key(disp_a) == _norm_key(disp_b) else round(diff, 4)
    return ContradictionRecord(
        id=cid,
        workspace_id=workspace_id,
        fact_a_id=fa_c.id,
        fact_b_id=fb_c.id,
        classification="potential_contradiction",
        entity=fa.entity or fb.entity,
        metric=fa.metric or fb.metric,
        reporting_period=normalize_period(fa.reporting_period or fb.reporting_period) or None,
        discrepancy_summary=(
            f"Conflicting values for {fa.entity or 'entity'} {fa.metric or 'metric'}: "
            f"'{fa.raw_value or fa.numeric_value}' ({_format_fact_loc(fa)}) vs "
            f"'{fb.raw_value or fb.numeric_value}' ({_format_fact_loc(fb)})."
        ),
        numeric_delta=display_delta,
        unit=disp_a if _norm_key(disp_a) == _norm_key(disp_b) else base_unit_a,
        context_notes="Comparable entity, metric, reporting period, and units with >0.5% discrepancy.",
        confidence=0.95,
        fact_a=fa_c,
        fact_b=fb_c,
    )


async def detect_contradictions(
    *,
    workspace_id: str | UUID,
    facts: list[EvidenceFact],
    llm_router: LLMRouter | None = None,
    evidence_repo: EvidenceRepository | None = None,
    user_id: str | None = None,
    max_pairs_per_bucket: int = 50,
    max_llm_pairs: int = 15,
    max_concurrency: int = 2,
) -> ContradictionReport:
    """Detect conflicts across comparable facts with deterministic numeric checks and bounded LLM fallback."""
    ws_str = str(UUID(str(workspace_id)))
    if evidence_repo is not None:
        evidence_repo.verify_workspace_ownership(ws_str, user_id=user_id)

    # Collect known canonical entities so facts missing an explicit entity field
    # can still resolve if the entity name appears in their statement/excerpt.
    known_entities = sorted(
        {normalize_entity(f.entity) for f in facts if normalize_entity(f.entity)},
        key=len,
        reverse=True,
    )

    # Group by normalized (entity, metric) to avoid global O(n^2)
    buckets: dict[tuple[str, str], list[EvidenceFact]] = {}
    for f in facts:
        ek = normalize_entity(f.entity)
        if not ek and known_entities:
            haystack = _norm_key(f"{f.statement} {f.supporting_excerpt}")
            for candidate in known_entities:
                if re.search(rf"\b{re.escape(candidate)}\b", haystack):
                    ek = candidate
                    break
        mk = normalize_metric(f.metric)
        if not ek and not mk:
            continue
        buckets.setdefault((ek, mk), []).append(f)

    records: list[ContradictionRecord] = []
    seen_pairs: set[tuple[str, str]] = set()
    llm_candidates: list[tuple[EvidenceFact, EvidenceFact]] = []

    pairs_evaluated = 0
    det_count = 0
    skipped_pairs = 0

    for _, bucket in buckets.items():
        if len(bucket) < 2:
            continue
        bucket_pairs = 0
        for i in range(len(bucket)):
            for j in range(i + 1, len(bucket)):
                if bucket_pairs >= max_pairs_per_bucket:
                    skipped_pairs += 1
                    continue
                fa, fb = bucket[i], bucket[j]
                if fa.id == fb.id:
                    continue
                pair_key = tuple(sorted((fa.id, fb.id)))
                if pair_key in seen_pairs:
                    continue

                # Different reporting periods are not comparable contradictions
                pa = normalize_period(fa.reporting_period, fa.fact_date)
                pb = normalize_period(fb.reporting_period, fb.fact_date)
                if pa and pb and pa != pb:
                    skipped_pairs += 1
                    continue

                # Context-aware identity/scope/supplier validation
                comparable, ctx_reason = _check_entity_and_context_compatibility(fa, fb)
                if not comparable:
                    skipped_pairs += 1
                    if ctx_reason and ctx_reason.startswith("different_scope"):
                        fa_c, fb_c = _canonical_pair(fa, fb)
                        records.append(
                            ContradictionRecord(
                                id=deterministic_contradiction_id(ws_str, fa_c.id, fb_c.id),
                                workspace_id=ws_str,
                                fact_a_id=fa_c.id,
                                fact_b_id=fb_c.id,
                                classification="legitimate_difference",
                                entity=fa_c.entity or fb_c.entity,
                                metric=fa_c.metric or fb_c.metric,
                                reporting_period=pa or pb or None,
                                discrepancy_summary=(
                                    f"Legitimate scope difference ({ctx_reason}) between "
                                    f"{_format_fact_loc(fa_c)} and {_format_fact_loc(fb_c)}."
                                ),
                                numeric_delta=None,
                                unit=fa_c.unit or fb_c.unit,
                                context_notes=ctx_reason,
                                confidence=0.9,
                                fact_a=fa_c,
                                fact_b=fb_c,
                            )
                        )
                    continue

                seen_pairs.add(pair_key)
                bucket_pairs += 1
                pairs_evaluated += 1

                if fa.numeric_value is not None and fb.numeric_value is not None:
                    det_count += 1
                    rec = _compare_numeric_pair(ws_str, fa, fb)
                    if rec is not None:
                        records.append(rec)
                else:
                    # Non-numeric / legal / policy conflict candidate
                    if _norm_key(fa.statement) != _norm_key(fb.statement):
                        llm_candidates.append((fa, fb))

    # Bounded LLM classification for ambiguous textual/legal/policy pairs
    llm_count = 0
    api_requests = 0
    failed_comparisons = 0
    errors: list[str] = []

    to_classify = llm_candidates[:max_llm_pairs]
    skipped_pairs += max(0, len(llm_candidates) - max_llm_pairs)

    if to_classify:
        router = llm_router or get_llm_router()
        sem = asyncio.Semaphore(max_concurrency)

        async def _classify_pair(fa: EvidenceFact, fb: EvidenceFact) -> None:
            nonlocal llm_count, api_requests, failed_comparisons
            fa_c, fb_c = _canonical_pair(fa, fb)
            prompt = (
                "Compare these two document claims and determine if they conflict:\n"
                f"Claim A ({fa_c.filename}, p.{fa_c.page}): {fa_c.statement}\n"
                f"Conditions A: {fa_c.condition_text} | Exceptions A: {fa_c.exception_text}\n"
                f"Claim B ({fb_c.filename}, p.{fb_c.page}): {fb_c.statement}\n"
                f"Conditions B: {fb_c.condition_text} | Exceptions B: {fb_c.exception_text}\n"
                "Classify as: potential_contradiction (only if both claims refer to the exact same entity, scope, and context), "
                "legitimate_difference, unresolved_conflict, or no_conflict (use no_conflict for unrelated documents or distinct entities)."
            )
            async with sem:
                try:
                    resp = await router.generate_structured(
                        prompt,
                        ContradictionLLMClassification,
                        temperature=0.0,
                        max_tokens=512,
                    )
                    llm_count += 1
                    api_requests += resp.attempts
                    if resp.parsed.classification != "no_conflict":
                        records.append(
                            ContradictionRecord(
                                id=deterministic_contradiction_id(ws_str, fa_c.id, fb_c.id),
                                workspace_id=ws_str,
                                fact_a_id=fa_c.id,
                                fact_b_id=fb_c.id,
                                classification=resp.parsed.classification,
                                entity=fa_c.entity or fb_c.entity,
                                metric=fa_c.metric or fb_c.metric,
                                reporting_period=normalize_period(fa_c.reporting_period or fb_c.reporting_period) or None,
                                discrepancy_summary=resp.parsed.explanation,
                                numeric_delta=None,
                                unit=fa_c.unit or fb_c.unit,
                                context_notes="LLM-assisted textual/legal/policy comparison.",
                                confidence=resp.parsed.confidence,
                                fact_a=fa_c,
                                fact_b=fb_c,
                            )
                        )
                except LLMAuthError:
                    raise
                except Exception as exc:
                    api_requests += 1
                    failed_comparisons += 1
                    errors.append(f"Pair ({fa_c.id}, {fb_c.id}): {exc}")

        await asyncio.gather(*(_classify_pair(a, b) for a, b in to_classify))

    persisted = 0
    if evidence_repo is not None and records:
        persisted, persist_errs = evidence_repo.persist_contradictions(
            ws_str, records, user_id=user_id
        )
        errors.extend(persist_errs)

    complete = failed_comparisons == 0 and skipped_pairs == 0 and not errors
    return ContradictionReport(
        workspace_id=ws_str,
        total_facts_analyzed=len(facts),
        buckets_formed=len(buckets),
        pairs_evaluated=pairs_evaluated,
        deterministic_comparisons=det_count,
        llm_comparisons=llm_count,
        api_requests=api_requests,
        failed_comparisons=failed_comparisons,
        skipped_pairs=skipped_pairs,
        contradictions_found=len(records),
        contradictions_persisted=persisted,
        complete_coverage=complete,
        errors=errors,
        contradictions=records,
    )
