"""Unit and live Supabase/LLM integration tests for Task 10 (contradiction detection)."""

from __future__ import annotations

import asyncio
import json
import time
from uuid import uuid4

from backend.database.document_repository import DocumentRepository
from backend.database.evidence_repository import EvidenceRepository
from backend.database.supabase_client import (
    get_supabase_auth_client,
    get_supabase_client,
    get_user_scoped_client,
)
from backend.schemas.document import StructuredBlock
from backend.schemas.evidence import EvidenceFact, deterministic_fact_id
from backend.services.intelligence.contradiction import (
    detect_contradictions,
    normalize_entity,
    normalize_metric,
    normalize_numeric_unit,
    normalize_period,
)
from backend.services.providers.llm_router import get_llm_router


def _fact(
    ws_id: str,
    doc_id: str,
    block_id: str,
    filename: str,
    page: int,
    *,
    fact_type: str = "metric",
    entity: str = "Acme",
    metric: str = "revenue",
    numeric_value: float | None = None,
    raw_value: str | None = None,
    unit: str | None = None,
    period: str | None = "FY2024",
    condition: str | None = None,
    exception: str | None = None,
    statement: str = "Claim",
) -> EvidenceFact:
    return EvidenceFact(
        id=deterministic_fact_id(doc_id, block_id, fact_type, statement),
        workspace_id=ws_id,
        document_id=doc_id,
        block_id=block_id,
        filename=filename,
        page=page,
        bbox=[50.0, 50.0, 400.0, 90.0],
        fact_type=fact_type,
        entity=entity,
        metric=metric,
        numeric_value=numeric_value,
        raw_value=raw_value,
        unit=unit,
        reporting_period=period,
        condition_text=condition,
        exception_text=exception,
        statement=statement,
        supporting_excerpt=statement[:40],
    )


def test_unit_normalization_and_false_positive_prevention():
    # Unit conversions
    v1, u1, _ = normalize_numeric_unit(1250.0, "INR crore")
    v2, u2, _ = normalize_numeric_unit(12.5, "INR billion")
    assert v1 == v2 and u1 == u2 == "inr"
    assert normalize_period("FY 24") == "fy2024"
    assert normalize_period("October 15, 2023") == "2023-10-15"

    ws = str(uuid4())
    d1, d2 = str(uuid4()), str(uuid4())

    facts = [
        # 1. Genuine financial contradiction (1250 vs 1180 INR crore -> delta 70)
        _fact(ws, d1, "b1", "a.pdf", 12, numeric_value=1250.0, raw_value="INR 1,250 crore", unit="INR crore", statement="Revenue FY2024 is 1250 INR crore"),
        _fact(ws, d2, "b2", "b.pdf", 48, numeric_value=1180.0, raw_value="INR 1,180 crore", unit="INR crore", statement="Revenue FY2024 is 1180 INR crore"),
        # 2. Equivalent scale (250 INR crore == 2.5 INR billion -> no contradiction)
        _fact(ws, d1, "b3", "a.pdf", 13, metric="ebitda", numeric_value=250.0, raw_value="250 INR crore", unit="INR crore", statement="EBITDA is 250 INR crore"),
        _fact(ws, d2, "b4", "b.pdf", 49, metric="ebitda", numeric_value=2.5, raw_value="2.5 INR billion", unit="INR billion", statement="EBITDA is 2.5 INR billion"),
        # 3. Different reporting periods (FY2023 vs FY2024 -> skipped, no contradiction)
        _fact(ws, d1, "b5", "a.pdf", 14, metric="capex", period="FY2023", numeric_value=100.0, unit="INR crore", statement="Capex FY2023 was 100"),
        _fact(ws, d2, "b6", "b.pdf", 50, metric="capex", period="FY2024", numeric_value=200.0, unit="INR crore", statement="Capex FY2024 was 200"),
        # 4. Rounding difference (14.0% vs 14.02% -> legitimate_difference)
        _fact(ws, d1, "b7", "a.pdf", 15, metric="margin", numeric_value=14.0, unit="%", statement="Margin 14.0%"),
        _fact(ws, d2, "b8", "b.pdf", 51, metric="margin", numeric_value=14.02, unit="%", statement="Margin 14.02%"),
        # 5. Differing exception qualifier -> legitimate_difference
        _fact(ws, d1, "b9", "a.pdf", 16, metric="segment_rev", numeric_value=500.0, unit="INR crore", statement="Segment rev 500"),
        _fact(ws, d2, "b10", "b.pdf", 52, metric="segment_rev", numeric_value=420.0, unit="INR crore", exception="Excludes subsidiary B", statement="Segment rev 420 excl sub B"),
        # 6. Incompatible units -> unresolved_conflict
        _fact(ws, d1, "b11", "a.pdf", 17, metric="fee", numeric_value=100.0, unit="USD", statement="Fee 100 USD"),
        _fact(ws, d2, "b12", "b.pdf", 53, metric="fee", numeric_value=100.0, unit="INR", statement="Fee 100 INR"),
    ]

    rep = asyncio.run(detect_contradictions(workspace_id=ws, facts=facts))
    by_metric = {c.metric: c for c in rep.contradictions}
    assert by_metric["revenue"].classification == "potential_contradiction"
    assert by_metric["revenue"].numeric_delta == 70.0
    assert "ebitda" not in by_metric
    assert "capex" not in by_metric
    assert by_metric["margin"].classification == "legitimate_difference"
    assert by_metric["segment_rev"].classification == "legitimate_difference"
    assert by_metric["fee"].classification == "unresolved_conflict"

    # Failed LLM comparison tracks incomplete coverage explicitly
    class FailingRouter:
        async def generate_structured(self, *a, **kw):
            raise RuntimeError("Simulated LLM outage")

    policy_facts = [
        _fact(ws, d1, "p1", "a.pdf", 1, fact_type="obligation", entity="Vendor", metric="notice_period", statement="Notice must be given 15 business days in advance."),
        _fact(ws, d2, "p2", "b.pdf", 2, fact_type="obligation", entity="Vendor", metric="notice_period", statement="Notice must be given 5 calendar days in advance."),
    ]
    rep_fail = asyncio.run(detect_contradictions(workspace_id=ws, facts=policy_facts, llm_router=FailingRouter()))
    assert rep_fail.complete_coverage is False and rep_fail.failed_comparisons == 1


def test_cross_format_entity_and_metric_canonicalization():
    assert normalize_entity("Acme Ltd.") == "acme"
    assert normalize_entity("Acme Limited") == "acme"
    assert normalize_metric("Consolidated Revenue") == "revenue"
    assert normalize_metric("audited_revenue") == "revenue"
    assert normalize_metric("Net Profit") == "net_profit"

    ws = str(uuid4())
    d_pdf, d_xlsx = str(uuid4()), str(uuid4())
    facts = [
        # PDF prose vs XLSX table with entity & metric aliases -> potential_contradiction
        _fact(
            ws, d_pdf, "pdf_b1", "contract.pdf", 1,
            entity="Acme Ltd.", metric="consolidated revenue",
            numeric_value=1250.0, raw_value="INR 1,250 crore", unit="INR crore",
            statement="Acme Ltd. consolidated revenue for FY2024 was INR 1,250 crore.",
        ),
        EvidenceFact(
            id=deterministic_fact_id(d_xlsx, "xlsx_s0_b0", "metric", "Acme revenue FY2024 1180 INR crore"),
            workspace_id=ws, document_id=d_xlsx, block_id="xlsx_s0_b0",
            filename="financials.xlsx", page=None, bbox=None,
            sheet_name="Revenue_Summary", row_range=[1, 2],
            fact_type="metric", entity="Acme", metric="audited revenue",
            numeric_value=1180.0, raw_value="1180", unit="INR crore",
            reporting_period="FY2024",
            statement="Acme revenue FY2024 1180 INR crore",
            supporting_excerpt="| Acme | revenue | FY2024 | 1180 | INR crore |",
        ),
        # Revenue vs Net Profit for same entity & period -> MUST NOT be compared as contradiction
        _fact(
            ws, d_xlsx, "xlsx_s0_b1", "financials.xlsx", 1,
            entity="Acme Ltd", metric="net profit",
            numeric_value=180.0, raw_value="180", unit="INR crore",
            statement="Acme Ltd net profit for FY2024 was 180 INR crore.",
        ),
    ]
    rep = asyncio.run(detect_contradictions(workspace_id=ws, facts=facts))
    assert rep.contradictions_found == 1
    c = rep.contradictions[0]
    assert c.classification == "potential_contradiction"
    assert c.numeric_delta == 70.0
    assert {c.fact_a.filename, c.fact_b.filename} == {"contract.pdf", "financials.xlsx"}
    assert "sheet 'Revenue_Summary'" in c.discrepancy_summary


def test_task_16_1_context_aware_contradiction_regression() -> None:
    """Task 16.1 regression tests for context-aware contradiction validation."""
    ws = str(uuid4())

    # 1. Same product name ("Eye Mask") but different SKUs -> 0 contradictions
    f_sku_a = _fact(
        ws, "doc-inv-1", "b1", "inventory.xlsx", 1,
        entity="PRD-1401 | Eye Mask", metric="unit cost",
        numeric_value=10.95, raw_value="10.95", unit="USD",
        period=None, condition="Supplier: Global Source Direct",
        statement="PRD-1401 | Eye Mask | Global Source Direct | Unit Cost 10.95",
    )
    f_sku_b = _fact(
        ws, "doc-inv-2", "b2", "inventory.xlsx", 1,
        entity="PRD-1002 | Eye Mask", metric="unit cost",
        numeric_value=15.67, raw_value="15.67", unit="USD",
        period=None, condition="Supplier: Coastal Trading",
        statement="PRD-1002 | Eye Mask | Coastal Trading | Unit Cost 15.67",
    )
    rep_diff_sku = asyncio.run(detect_contradictions(workspace_id=ws, facts=[f_sku_a, f_sku_b]))
    assert rep_diff_sku.contradictions_found == 0, (
        f"Expected 0 for different SKUs, got {rep_diff_sku.contradictions_found}"
    )

    # 2. Different suppliers and prices (even without SKUs) -> 0 contradictions
    f_sup_a = _fact(
        ws, "doc-sup-1", "b1", "quotes_a.pdf", 1,
        entity="Eye Mask", metric="unit cost",
        numeric_value=10.95, raw_value="10.95", unit="USD",
        period=None, condition="Supplier: Global Source Direct",
        statement="Eye Mask from Global Source Direct unit cost 10.95",
    )
    f_sup_b = _fact(
        ws, "doc-sup-2", "b2", "quotes_b.pdf", 1,
        entity="Eye Mask", metric="unit cost",
        numeric_value=15.67, raw_value="15.67", unit="USD",
        period=None, condition="Supplier: Coastal Trading",
        statement="Eye Mask from Coastal Trading unit cost 15.67",
    )
    rep_diff_sup = asyncio.run(detect_contradictions(workspace_id=ws, facts=[f_sup_a, f_sup_b]))
    assert rep_diff_sup.contradictions_found == 0, (
        f"Expected 0 for different suppliers, got {rep_diff_sup.contradictions_found}"
    )

    # 3. Same SKU and comparable context with conflicting prices -> potential_contradiction
    f_same_sku_a = _fact(
        ws, "doc-inv-a", "b1", "catalog_v1.xlsx", 1,
        entity="PRD-1401 | Eye Mask", metric="unit cost",
        numeric_value=10.95, raw_value="10.95", unit="USD",
        period="Q1 2025", condition="Supplier: Global Source Direct",
        statement="PRD-1401 Eye Mask Global Source Direct Unit Cost 10.95",
    )
    f_same_sku_b = _fact(
        ws, "doc-inv-b", "b2", "invoice_q1.pdf", 2,
        entity="PRD-1401 | Eye Mask", metric="unit cost",
        numeric_value=15.67, raw_value="15.67", unit="USD",
        period="Q1 2025", condition="Supplier: Global Source Direct",
        statement="PRD-1401 Eye Mask Global Source Direct Unit Cost 15.67",
    )
    rep_same_sku = asyncio.run(detect_contradictions(workspace_id=ws, facts=[f_same_sku_a, f_same_sku_b]))
    assert rep_same_sku.contradictions_found == 1
    assert rep_same_sku.contradictions[0].classification == "potential_contradiction"

    # 4. Consolidated vs. standalone revenue -> legitimate_difference (not potential_contradiction)
    f_cons = _fact(
        ws, "doc-fin-1", "b1", "annual_report.pdf", 10,
        entity="Acme Corp", metric="revenue",
        numeric_value=1250.0, raw_value="1,250", unit="INR crore",
        period="FY2024", condition="Consolidated revenue",
        statement="Acme Corp consolidated revenue FY2024 was INR 1,250 crore",
    )
    f_stand = _fact(
        ws, "doc-fin-2", "b2", "standalone_fs.pdf", 4,
        entity="Acme Corp", metric="revenue",
        numeric_value=820.0, raw_value="820", unit="INR crore",
        period="FY2024", condition="Standalone revenue",
        statement="Acme Corp standalone revenue FY2024 was INR 820 crore",
    )
    rep_scope = asyncio.run(detect_contradictions(workspace_id=ws, facts=[f_cons, f_stand]))
    assert all(c.classification != "potential_contradiction" for c in rep_scope.contradictions)
    assert any(c.classification == "legitimate_difference" for c in rep_scope.contradictions)

    # 5. Different reporting periods -> 0 contradictions
    f_fy23 = _fact(
        ws, "doc-p-1", "b1", "report_2023.pdf", 5,
        entity="Beta Corp", metric="revenue",
        numeric_value=500.0, raw_value="500", unit="INR crore",
        period="FY2023", statement="Beta Corp revenue FY2023 was INR 500 crore",
    )
    f_fy24 = _fact(
        ws, "doc-p-2", "b2", "report_2024.pdf", 5,
        entity="Beta Corp", metric="revenue",
        numeric_value=650.0, raw_value="650", unit="INR crore",
        period="FY2024", statement="Beta Corp revenue FY2024 was INR 650 crore",
    )
    rep_period = asyncio.run(detect_contradictions(workspace_id=ws, facts=[f_fy23, f_fy24]))
    assert rep_period.contradictions_found == 0

    # 6. Completely unrelated documents -> 0 contradictions (mocked LLM returns no_conflict)
    class _UnrelatedRouter:
        async def generate_structured(self, prompt, schema, **kwargs):
            return type("Resp", (), {
                "attempts": 1,
                "parsed": schema(
                    classification="no_conflict",
                    confidence=0.98,
                    explanation="Unrelated documents covering different subjects.",
                ),
            })()

    f_epa = _fact(
        ws, "doc-epa", "b1", "epa_water_report.pdf", 3,
        fact_type="obligation", entity="Municipal Facility", metric="discharge limit",
        period="2024", statement="Facility must test effluent turbidity weekly.",
    )
    f_retail = _fact(
        ws, "doc-ret", "b2", "retail_policy.pdf", 1,
        fact_type="obligation", entity="Municipal Facility", metric="discharge limit",
        period="2024", statement="Customers may return unopened sleepwear within 30 days.",
    )
    rep_unrelated = asyncio.run(
        detect_contradictions(workspace_id=ws, facts=[f_epa, f_retail], llm_router=_UnrelatedRouter())
    )
    assert rep_unrelated.contradictions_found == 0

    # 7. Genuine semantic contradiction (same-document legal obligation conflict) -> potential_contradiction
    class _ConflictRouter:
        async def generate_structured(self, prompt, schema, **kwargs):
            return type("Resp", (), {
                "attempts": 1,
                "parsed": schema(
                    classification="potential_contradiction",
                    confidence=0.92,
                    explanation="Clause 4.1 requires 15 business days notice while Clause 9.2 requires 30 calendar days for the same termination event.",
                ),
            })()

    f_sem_a = _fact(
        ws, "doc-contract", "b1", "master_agreement.pdf", 4,
        fact_type="obligation", entity="Vendor", metric="termination notice",
        period="2024", condition="termination for convenience",
        statement="Vendor must provide 15 business days written notice for termination for convenience.",
    )
    f_sem_b = _fact(
        ws, "doc-contract", "b9", "master_agreement.pdf", 9,
        fact_type="obligation", entity="Vendor", metric="termination notice",
        period="2024", condition="termination for convenience",
        statement="Vendor must provide 30 calendar days written notice for termination for convenience.",
    )
    rep_semantic = asyncio.run(
        detect_contradictions(workspace_id=ws, facts=[f_sem_a, f_sem_b], llm_router=_ConflictRouter())
    )
    assert rep_semantic.contradictions_found == 1
    assert rep_semantic.contradictions[0].classification == "potential_contradiction"
    assert rep_semantic.contradictions[0].fact_a.document_id == rep_semantic.contradictions[0].fact_b.document_id


def run_live_contradiction_tests():
    admin = get_supabase_client()
    auth_client = get_supabase_auth_client()
    tag = uuid4().hex[:8]
    email = f"saransh_con_{tag}@example.com"
    password = f"TestPass!_{tag}"
    user_id = None
    ws_id = None

    try:
        u = admin.auth.admin.create_user({"email": email, "password": password, "email_confirm": True})
        user_id = str(u.user.id)
        tok = auth_client.auth.sign_in_with_password({"email": email, "password": password}).session.access_token
        client = get_user_scoped_client(tok)

        ws_id = client.table("workspaces").insert({"user_id": user_id, "name": f"Con WS {tag}"}).execute().data[0]["id"]
        doc_a = str(uuid4())
        doc_b = str(uuid4())
        for d, fn in ((doc_a, "report_a.pdf"), (doc_b, "report_b.pdf")):
            client.table("documents").insert({
                "id": d, "workspace_id": ws_id, "filename": fn,
                "storage_bucket": "saransh", "storage_path": f"{ws_id}/{d}/{fn}",
                "processing_status": "pending",
            }).execute()

        blocks_a = [
            StructuredBlock(document_id=doc_a, filename="report_a.pdf", page=12, block_id=f"{doc_a}_p12_b0", type="text", content="Revenue for FY2024 is INR 1,250 crore.", bbox=[50.0, 50.0, 400.0, 80.0], reading_order=0, extraction_method="pymupdf"),
            StructuredBlock(document_id=doc_a, filename="report_a.pdf", page=13, block_id=f"{doc_a}_p13_b0", type="text", content="EBITDA for FY2024 is INR 250 crore.", bbox=[50.0, 90.0, 400.0, 120.0], reading_order=0, extraction_method="pymupdf"),
            StructuredBlock(document_id=doc_a, filename="report_a.pdf", page=14, block_id=f"{doc_a}_p14_b0", type="text", content="Force majeure notice must be delivered within 15 business days.", bbox=[50.0, 130.0, 450.0, 160.0], reading_order=0, extraction_method="pymupdf"),
        ]
        blocks_b = [
            StructuredBlock(document_id=doc_b, filename="report_b.pdf", page=48, block_id=f"{doc_b}_p48_b0", type="text", content="Revenue for FY2024 is INR 1,180 crore.", bbox=[50.0, 50.0, 400.0, 80.0], reading_order=0, extraction_method="pymupdf"),
            StructuredBlock(document_id=doc_b, filename="report_b.pdf", page=49, block_id=f"{doc_b}_p49_b0", type="text", content="EBITDA for FY2024 is INR 2.5 billion.", bbox=[50.0, 90.0, 400.0, 120.0], reading_order=0, extraction_method="pymupdf"),
            StructuredBlock(document_id=doc_b, filename="report_b.pdf", page=50, block_id=f"{doc_b}_p50_b0", type="text", content="Force majeure notice is waived entirely and never required.", bbox=[50.0, 130.0, 450.0, 160.0], reading_order=0, extraction_method="pymupdf"),
        ]

        doc_repo = DocumentRepository(client)
        assert doc_repo.persist_document_extraction(ws_id, doc_a, blocks_a, [], user_id=user_id).ok
        assert doc_repo.persist_document_extraction(ws_id, doc_b, blocks_b, [], user_id=user_id).ok

        facts = [
            _fact(ws_id, doc_a, blocks_a[0].block_id, "report_a.pdf", 12, metric="revenue", numeric_value=1250.0, raw_value="INR 1,250 crore", unit="INR crore", statement="Revenue for FY2024 is INR 1,250 crore."),
            _fact(ws_id, doc_b, blocks_b[0].block_id, "report_b.pdf", 48, metric="revenue", numeric_value=1180.0, raw_value="INR 1,180 crore", unit="INR crore", statement="Revenue for FY2024 is INR 1,180 crore."),
            _fact(ws_id, doc_a, blocks_a[1].block_id, "report_a.pdf", 13, metric="ebitda", numeric_value=250.0, raw_value="INR 250 crore", unit="INR crore", statement="EBITDA for FY2024 is INR 250 crore."),
            _fact(ws_id, doc_b, blocks_b[1].block_id, "report_b.pdf", 49, metric="ebitda", numeric_value=2.5, raw_value="INR 2.5 billion", unit="INR billion", statement="EBITDA for FY2024 is INR 2.5 billion."),
            _fact(ws_id, doc_a, blocks_a[2].block_id, "report_a.pdf", 14, fact_type="obligation", entity="Counterparty", metric="force_majeure_notice", statement="Force majeure notice must be delivered within 15 business days."),
            _fact(ws_id, doc_b, blocks_b[2].block_id, "report_b.pdf", 50, fact_type="obligation", entity="Counterparty", metric="force_majeure_notice", statement="Force majeure notice is waived entirely and never required."),
        ]

        ev_repo = EvidenceRepository(client)
        persisted_facts, f_errs = ev_repo.persist_facts(ws_id, doc_a, [f for f in facts if f.document_id == doc_a], user_id=user_id)
        assert persisted_facts == 3 and not f_errs
        persisted_facts_b, f_errs_b = ev_repo.persist_facts(ws_id, doc_b, [f for f in facts if f.document_id == doc_b], user_id=user_id)
        assert persisted_facts_b == 3 and not f_errs_b

        t0 = time.perf_counter()
        rep = asyncio.run(
            detect_contradictions(
                workspace_id=ws_id,
                facts=facts,
                llm_router=get_llm_router(),
                evidence_repo=ev_repo,
                user_id=user_id,
            )
        )
        elapsed = round(time.perf_counter() - t0, 2)

        assert rep.complete_coverage is True, rep.errors
        assert rep.contradictions_found == 2  # revenue (numeric) + force_majeure_notice (LLM); ebitda (250cr == 2.5bn) skipped!
        assert rep.contradictions_persisted == 2

        # Idempotent retry
        rep2 = asyncio.run(
            detect_contradictions(
                workspace_id=ws_id,
                facts=facts,
                llm_router=get_llm_router(),
                evidence_repo=ev_repo,
                user_id=user_id,
            )
        )
        assert rep2.contradictions_persisted == 2
        assert len(ev_repo.list_contradictions(ws_id)) == 2

        print(json.dumps({
            "status": "ALL LIVE CONTRADICTION TESTS PASSED",
            "facts_analyzed": rep.total_facts_analyzed,
            "buckets_formed": rep.buckets_formed,
            "pairs_evaluated": rep.pairs_evaluated,
            "deterministic_comparisons": rep.deterministic_comparisons,
            "llm_comparisons": rep.llm_comparisons,
            "api_requests": rep.api_requests,
            "contradictions_found": rep.contradictions_found,
            "false_positives_on_equivalent_units": 0,
            "processing_time_sec": elapsed,
        }, indent=2), flush=True)
    finally:
        if ws_id:
            admin.table("workspaces").delete().eq("id", ws_id).execute()
        if user_id:
            admin.auth.admin.delete_user(user_id)
        print("CLEANUP COMPLETED", flush=True)


if __name__ == "__main__":
    test_unit_normalization_and_false_positive_prevention()
    test_cross_format_entity_and_metric_canonicalization()
    test_task_16_1_context_aware_contradiction_regression()
    print("ALL CONTRADICTION UNIT TESTS PASSED")
    run_live_contradiction_tests()

