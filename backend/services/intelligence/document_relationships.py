from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any, Callable, Literal

import numpy as np
from pydantic import BaseModel, Field

from backend.services.retrieval.embeddings import EmbeddingEngine, get_embedding_engine

DocumentDomain = Literal[
    "financial",
    "legal",
    "environmental_regulatory",
    "retail_inventory",
    "academic",
    "government",
    "general",
]

RelationshipType = Literal[
    "single_document",
    "related_collection",
    "complementary_financial",
    "contract_amendment",
]

_WORD_RE = re.compile(r"[a-z0-9]{2,}")
_ID_RE = re.compile(r"\b(?:[A-Z]{2,6}[-_/]?\d{2,}|\d{3,}-[A-Z0-9]+)\b")

_GENERIC_ENTITIES = frozenset(
    {
        "company",
        "corporation",
        "corp",
        "vendor",
        "supplier",
        "customer",
        "client",
        "party",
        "parties",
        "facility",
        "consolidated",
        "standalone",
        "total",
        "document",
        "report",
    }
)

_DOMAIN_KEYWORDS: dict[DocumentDomain, tuple[str, ...]] = {
    "financial": (
        "revenue",
        "ebitda",
        "net profit",
        "gross profit",
        "operating income",
        "balance sheet",
        "cash flow",
        "assets",
        "liabilities",
        "equity",
        "fiscal",
        "fy20",
        "audited",
        "inr",
        "crore",
        "dividend",
        "margin",
        "quarterly",
        "annual report",
        "financial",
    ),
    "legal": (
        "agreement",
        "contract",
        "clause",
        "indemnity",
        "force majeure",
        "termination",
        "governing law",
        "arbitration",
        "amendment",
        "addendum",
        "whereas",
        "hereby",
        "covenant",
        "obligation",
        "breach",
        "liability",
        "written notice",
        "supersedes",
    ),
    "environmental_regulatory": (
        "epa",
        "environmental",
        "effluent",
        "emissions",
        "discharge",
        "pollutant",
        "permit",
        "turbidity",
        "water quality",
        "air quality",
        "hazardous",
        "remediation",
        "inspection",
        "violation",
        "clean water act",
        "superfund",
    ),
    "retail_inventory": (
        "sku",
        "unit cost",
        "unit price",
        "inventory",
        "warehouse",
        "stock",
        "reorder",
        "wholesale",
        "retail",
        "catalog",
        "product id",
        "supplier",
        "merchandise",
        "sleepwear",
        "apparel",
        "quantity on hand",
    ),
    "academic": (
        "abstract",
        "methodology",
        "hypothesis",
        "experiment",
        "dataset",
        "journal",
        "participants",
        "p-value",
        "regression",
        "literature review",
    ),
    "government": (
        "ministry",
        "department",
        "statute",
        "regulation",
        "gazette",
        "public notice",
        "circular",
        "ordinance",
        "directive",
        "municipality",
    ),
    "general": (),
}

_AMENDMENT_SIGNALS = (
    "amendment",
    "amends",
    "amended",
    "addendum",
    "supersedes",
    "superseded",
    "restated",
    "first amendment",
    "second amendment",
    "modification agreement",
)


class DocumentProfile(BaseModel):
    """Structured semantic & contextual profile of a single document."""

    document_id: str
    filename: str
    domain: DocumentDomain = "general"
    primary_subject: str = ""
    entities: list[str] = Field(default_factory=list)
    identifiers: list[str] = Field(default_factory=list)
    reporting_periods: list[str] = Field(default_factory=list)
    key_topics: list[str] = Field(default_factory=list)
    purpose: str = ""
    semantic_text: str = ""
    has_spreadsheet_blocks: bool = False
    has_amendment_signals: bool = False


class DocumentGroup(BaseModel):
    """A group of related documents (or a single independent document)."""

    group_id: str
    group_label: str
    relationship_type: RelationshipType
    relationship_reason: str
    domain: DocumentDomain = "general"
    document_ids: list[str] = Field(default_factory=list)
    filenames: list[str] = Field(default_factory=list)
    profiles: list[DocumentProfile] = Field(default_factory=list)


class RelationshipAnalysisResult(BaseModel):
    """Full document relationship analysis for a workspace."""

    profiles: list[DocumentProfile] = Field(default_factory=list)
    groups: list[DocumentGroup] = Field(default_factory=list)
    pair_similarities: dict[str, float] = Field(default_factory=dict)


def _normalize_entity_token(entity: str | None) -> str:
    if not entity:
        return ""
    s = entity.lower().strip()
    s = re.sub(r"^(?:[a-z]{2,6}[-_/]?\d{2,})\s*\|\s*", "", s)
    s = re.sub(r"\b(ltd|limited|inc|incorporated|llc|corp|corporation|pvt|private|plc)\b\.?", "", s)
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _classify_domain(text_lower: str) -> tuple[DocumentDomain, dict[DocumentDomain, int]]:
    scores: dict[DocumentDomain, int] = {}
    for domain, kws in _DOMAIN_KEYWORDS.items():
        if not kws:
            continue
        score = 0
        for kw in kws:
            if kw in text_lower:
                score += 1
        scores[domain] = score
    best_domain: DocumentDomain = "general"
    best_score = 0
    for domain, sc in scores.items():
        if sc > best_score:
            best_score = sc
            best_domain = domain
    return (best_domain if best_score >= 2 else "general"), scores


def _infer_purpose(domain: DocumentDomain, has_sheet: bool, has_amendment: bool) -> str:
    if domain == "legal":
        return "contract amendment or addendum" if has_amendment else "legal agreement or policy"
    if domain == "financial":
        return "financial spreadsheet or ledger" if has_sheet else "financial report or statement"
    if domain == "environmental_regulatory":
        return "environmental regulatory notice or compliance report"
    if domain == "retail_inventory":
        return "retail inventory or supplier pricing catalog"
    if domain == "academic":
        return "academic or technical research document"
    if domain == "government":
        return "government directive or public notice"
    return "spreadsheet data" if has_sheet else "general document"


def build_document_profiles(
    facts_data: list[dict[str, Any]],
    blocks_data: list[dict[str, Any]],
) -> list[DocumentProfile]:
    """Build per-document profiles strictly from extracted content and evidence (not filenames)."""
    by_doc_facts: dict[str, list[dict[str, Any]]] = {}
    by_doc_blocks: dict[str, list[dict[str, Any]]] = {}
    filenames: dict[str, str] = {}

    for f in facts_data:
        did = str(f["document_id"])
        by_doc_facts.setdefault(did, []).append(f)
        if f.get("filename"):
            filenames[did] = str(f["filename"])

    for b in blocks_data:
        if b.get("type") == "failed":
            continue
        did = str(b["document_id"])
        by_doc_blocks.setdefault(did, []).append(b)
        if b.get("filename"):
            filenames[did] = str(b["filename"])

    doc_ids = sorted(set(by_doc_facts.keys()) | set(by_doc_blocks.keys()))
    profiles: list[DocumentProfile] = []

    for did in doc_ids:
        dfacts = by_doc_facts.get(did, [])
        dblocks = by_doc_blocks.get(did, [])
        fname = filenames.get(did, did)

        entities_raw: list[str] = []
        periods_raw: list[str] = []
        topics_raw: list[str] = []
        text_snippets: list[str] = []
        identifiers_set: set[str] = set()
        has_sheet = any(bool(b.get("sheet_name")) for b in dblocks) or any(
            bool(f.get("sheet_name")) for f in dfacts
        )

        for f in dfacts:
            ent = _normalize_entity_token(f.get("entity"))
            if ent and ent not in _GENERIC_ENTITIES:
                entities_raw.append(ent)
            if f.get("reporting_period"):
                periods_raw.append(str(f["reporting_period"]).strip().upper())
            if f.get("metric"):
                topics_raw.append(str(f["metric"]).strip().lower())
            stmt = str(f.get("statement") or "").strip()
            if stmt:
                text_snippets.append(stmt)
                for m in _ID_RE.findall(stmt):
                    identifiers_set.add(m.upper())
            if f.get("entity"):
                for m in _ID_RE.findall(str(f["entity"])):
                    identifiers_set.add(m.upper())

        for b in dblocks[:15]:
            content = str(b.get("content") or "").strip()
            if content:
                text_snippets.append(content[:350])
                for m in _ID_RE.findall(content[:350]):
                    identifiers_set.add(m.upper())

        combined_content = " ".join(text_snippets)
        combined_lower = combined_content.lower()
        domain, _ = _classify_domain(combined_lower)
        has_amendment = any(sig in combined_lower for sig in _AMENDMENT_SIGNALS)
        purpose = _infer_purpose(domain, has_sheet, has_amendment)

        top_entities = [e for e, _ in Counter(entities_raw).most_common(6)]
        top_topics = [t for t, _ in Counter(topics_raw).most_common(6)]
        top_periods = sorted(set(periods_raw))

        subject_parts = []
        if top_entities:
            subject_parts.append(", ".join(top_entities[:3]))
        if top_topics:
            subject_parts.append(", ".join(top_topics[:3]))
        if not subject_parts and text_snippets:
            subject_parts.append(text_snippets[0][:120])
        primary_subject = " — ".join(subject_parts) if subject_parts else purpose

        # Build bounded semantic text (strictly content/evidence, no filename)
        sem_parts = [
            f"Domain: {domain}. Purpose: {purpose}.",
            f"Entities: {', '.join(top_entities)}." if top_entities else "",
            f"Topics: {', '.join(top_topics)}." if top_topics else "",
            f"Periods: {', '.join(top_periods)}." if top_periods else "",
            " ".join(text_snippets)[:900],
        ]
        semantic_text = " ".join(p for p in sem_parts if p).strip()[:1200]

        profiles.append(
            DocumentProfile(
                document_id=did,
                filename=fname,
                domain=domain,
                primary_subject=primary_subject,
                entities=top_entities,
                identifiers=sorted(identifiers_set)[:10],
                reporting_periods=top_periods,
                key_topics=top_topics,
                purpose=purpose,
                semantic_text=semantic_text or purpose,
                has_spreadsheet_blocks=has_sheet,
                has_amendment_signals=has_amendment,
            )
        )

    return profiles


def _lexical_cosine(a: str, b: str) -> float:
    ta = Counter(_WORD_RE.findall(a.lower()))
    tb = Counter(_WORD_RE.findall(b.lower()))
    if not ta or not tb:
        return 0.0
    common = set(ta.keys()) & set(tb.keys())
    dot = sum(ta[k] * tb[k] for k in common)
    na = math.sqrt(sum(v * v for v in ta.values()))
    nb = math.sqrt(sum(v * v for v in tb.values()))
    return dot / (na * nb) if na > 0 and nb > 0 else 0.0


def _compute_pairwise_similarities(
    profiles: list[DocumentProfile],
    *,
    embedding_engine: EmbeddingEngine | None = None,
    embed_fn: Callable[[list[str]], list[list[float]]] | None = None,
) -> dict[tuple[str, str], float]:
    if len(profiles) < 2:
        return {}

    texts = [p.semantic_text for p in profiles]
    vectors: list[list[float]] | None = None

    if embed_fn is not None:
        vectors = embed_fn(texts)
    else:
        try:
            eng = embedding_engine or get_embedding_engine()
            # Ensure we stay well under the 510-token BGE limit
            safe_texts = []
            for t in texts:
                words = t.split()
                safe_texts.append(" ".join(words[:250]) if len(words) > 250 else t)
            vectors = eng.embed_documents(safe_texts)
        except Exception:
            vectors = None

    sims: dict[tuple[str, str], float] = {}
    for i in range(len(profiles)):
        for j in range(i + 1, len(profiles)):
            da, db = profiles[i].document_id, profiles[j].document_id
            key = (da, db) if da < db else (db, da)
            if vectors is not None:
                va = np.asarray(vectors[i], dtype=np.float32)
                vb = np.asarray(vectors[j], dtype=np.float32)
                denom = float(np.linalg.norm(va) * np.linalg.norm(vb))
                sims[key] = float(np.dot(va, vb) / denom) if denom > 0 else 0.0
            else:
                sims[key] = _lexical_cosine(profiles[i].semantic_text, profiles[j].semantic_text)
    return sims


def _domains_compatible(da: DocumentDomain, db: DocumentDomain) -> bool:
    if da == db:
        return True
    if da == "general" or db == "general":
        return True
    return False


def _are_documents_related(
    pa: DocumentProfile,
    pb: DocumentProfile,
    semantic_sim: float,
    contradiction_pairs: set[tuple[str, str]],
) -> tuple[bool, str]:
    key = (pa.document_id, pb.document_id) if pa.document_id < pb.document_id else (pb.document_id, pa.document_id)
    shared_entities = set(pa.entities) & set(pb.entities)
    shared_ids = set(pa.identifiers) & set(pb.identifiers)
    shared_periods = set(pa.reporting_periods) & set(pb.reporting_periods)
    has_contradiction = key in contradiction_pairs
    compatible_domain = _domains_compatible(pa.domain, pb.domain)

    # Different incompatible domains (e.g., environmental_regulatory vs retail_inventory)
    # should not be grouped unless there is an explicit shared ID/contradiction AND high similarity.
    if not compatible_domain:
        if (shared_ids or has_contradiction) and semantic_sim >= 0.72:
            return True, f"Shared identifier/contradiction across {pa.domain} and {pb.domain} (sim={semantic_sim:.2f})."
        return False, f"Incompatible domains ({pa.domain} vs {pb.domain})."

    # Strong contextual evidence + moderate/high semantic similarity
    if has_contradiction and semantic_sim >= 0.55:
        return True, f"Cross-document evidence comparison / contradiction detected (sim={semantic_sim:.2f})."

    if shared_ids and semantic_sim >= 0.55:
        return True, f"Shared document/contract/entity identifiers {sorted(shared_ids)[:2]} (sim={semantic_sim:.2f})."

    if shared_entities and (shared_periods or pa.has_amendment_signals or pb.has_amendment_signals) and semantic_sim >= 0.58:
        return True, (
            f"Shared entities {sorted(shared_entities)[:2]} with matching context/period "
            f"in {pa.domain} (sim={semantic_sim:.2f})."
        )

    if shared_entities and semantic_sim >= 0.65:
        return True, f"Shared entities {sorted(shared_entities)[:2]} and high semantic similarity ({semantic_sim:.2f})."

    # Very high semantic similarity in the same specific domain (e.g., contract + amendment)
    if pa.domain != "general" and pa.domain == pb.domain and semantic_sim >= 0.76:
        return True, f"Same domain ({pa.domain}) with high semantic similarity ({semantic_sim:.2f})."

    # Conservative fallback: uncertain relationships remain independent
    return False, f"Insufficient contextual/semantic link (sim={semantic_sim:.2f})."


def analyze_document_relationships(
    facts_data: list[dict[str, Any]],
    blocks_data: list[dict[str, Any]],
    contradictions_data: list[dict[str, Any]] | None = None,
    *,
    embedding_engine: EmbeddingEngine | None = None,
    embed_fn: Callable[[list[str]], list[list[float]]] | None = None,
) -> RelationshipAnalysisResult:
    """Identify document profiles and conservatively group meaningfully related documents."""
    profiles = build_document_profiles(facts_data, blocks_data)
    if not profiles:
        return RelationshipAnalysisResult()

    if len(profiles) == 1:
        p = profiles[0]
        return RelationshipAnalysisResult(
            profiles=profiles,
            groups=[
                DocumentGroup(
                    group_id="group_1",
                    group_label=f"{p.domain.replace('_', ' ').title()} ({p.filename})",
                    relationship_type="single_document",
                    relationship_reason="Single document in scope.",
                    domain=p.domain,
                    document_ids=[p.document_id],
                    filenames=[p.filename],
                    profiles=[p],
                )
            ],
        )

    # Map fact_id -> document_id to detect cross-document contradictions
    fact_doc_map = {str(f["id"]): str(f["document_id"]) for f in facts_data if f.get("id") and f.get("document_id")}
    contradiction_pairs: set[tuple[str, str]] = set()
    for c in contradictions_data or []:
        da = fact_doc_map.get(str(c.get("fact_a_id")))
        db = fact_doc_map.get(str(c.get("fact_b_id")))
        if da and db and da != db:
            contradiction_pairs.add((da, db) if da < db else (db, da))

    sims = _compute_pairwise_similarities(
        profiles,
        embedding_engine=embedding_engine,
        embed_fn=embed_fn,
    )

    # Build adjacency graph for connected components
    adj: dict[str, list[tuple[str, str]]] = {p.document_id: [] for p in profiles}
    profile_map = {p.document_id: p for p in profiles}

    for i in range(len(profiles)):
        for j in range(i + 1, len(profiles)):
            pa, pb = profiles[i], profiles[j]
            key = (pa.document_id, pb.document_id) if pa.document_id < pb.document_id else (pb.document_id, pa.document_id)
            sim = sims.get(key, 0.0)
            related, reason = _are_documents_related(pa, pb, sim, contradiction_pairs)
            if related:
                adj[pa.document_id].append((pb.document_id, reason))
                adj[pb.document_id].append((pa.document_id, reason))

    visited: set[str] = set()
    groups: list[DocumentGroup] = []
    g_idx = 1

    for p in profiles:
        if p.document_id in visited:
            continue
        comp_ids: list[str] = []
        reasons: list[str] = []
        stack = [p.document_id]
        visited.add(p.document_id)
        while stack:
            cur = stack.pop()
            comp_ids.append(cur)
            for nxt, rsn in adj[cur]:
                if nxt not in visited:
                    visited.add(nxt)
                    stack.append(nxt)
                    reasons.append(rsn)

        comp_ids.sort()
        comp_profiles = [profile_map[did] for did in comp_ids]
        comp_filenames = [cp.filename for cp in comp_profiles]
        domains = [cp.domain for cp in comp_profiles if cp.domain != "general"]
        dom: DocumentDomain = Counter(domains).most_common(1)[0][0] if domains else "general"

        if len(comp_profiles) == 1:
            rel_type: RelationshipType = "single_document"
            rel_reason = "Independent document with no strong contextual link to other documents."
            label = f"{dom.replace('_', ' ').title()} — {comp_filenames[0]}"
        else:
            has_amend = any(cp.has_amendment_signals for cp in comp_profiles)
            has_sheet = any(cp.has_spreadsheet_blocks for cp in comp_profiles)
            if dom == "legal" and has_amend:
                rel_type = "contract_amendment"
            elif dom == "financial" and has_sheet:
                rel_type = "complementary_financial"
            else:
                rel_type = "related_collection"
            rel_reason = reasons[0] if reasons else "Contextually and semantically related documents."
            label = f"{dom.replace('_', ' ').title()} ({len(comp_profiles)} related documents)"

        groups.append(
            DocumentGroup(
                group_id=f"group_{g_idx}",
                group_label=label,
                relationship_type=rel_type,
                relationship_reason=rel_reason,
                domain=dom,
                document_ids=comp_ids,
                filenames=comp_filenames,
                profiles=comp_profiles,
            )
        )
        g_idx += 1

    pair_sim_str = {f"{a}::{b}": round(v, 4) for (a, b), v in sims.items()}
    return RelationshipAnalysisResult(
        profiles=profiles,
        groups=groups,
        pair_similarities=pair_sim_str,
    )

