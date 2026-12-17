"""Task 16.2 — Relationship-Aware Document Summarization regression and live tests."""

from __future__ import annotations

import asyncio
import json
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
from backend.services.intelligence.document_relationships import analyze_document_relationships
from backend.services.intelligence.summarizer import (
    MapSummaryLLMOutput,
    ReduceSummaryLLMOutput,
    summarize_workspace,
)
from backend.services.providers.llm_router import LLMStructuredResponse, get_llm_router


def _make_fact(
    ws: str,
    doc_id: str,
    block_id: str,
    filename: str,
    page: int | None,
    *,
    fact_type: str = "metric",
    entity: str | None = None,
    metric: str | None = None,
    numeric_value: float | None = None,
    raw_value: str | None = None,
    unit: str | None = None,
    period: str | None = None,
    statement: str = "",
    sheet_name: str | None = None,
    row_range: list[int] | None = None,
) -> dict:
    return EvidenceFact(
        id=deterministic_fact_id(doc_id, block_id, fact_type, statement),
        workspace_id=ws,
        document_id=doc_id,
        block_id=block_id,
        filename=filename,
        page=page,
        bbox=[50.0, 50.0, 400.0, 90.0] if page else None,
        sheet_name=sheet_name,
        row_range=row_range,
        fact_type=fact_type,
        entity=entity,
        metric=metric,
        numeric_value=numeric_value,
        raw_value=raw_value,
        unit=unit,
        reporting_period=period,
        statement=statement,
        supporting_excerpt=statement[:80],
    ).model_dump()


class _DeterministicMockRouter:
    """Mock LLM router that echoes grounded source text and source_ids present in the prompt."""

    def __init__(self) -> None:
        self.calls: list[dict] = []
        self._sid_text: dict[str, str] = {}

    async def generate_structured(self, prompt: str, schema, **kwargs):
        import re

        self.calls.append({"schema": schema.__name__, "prompt": prompt})
        if schema is MapSummaryLLMOutput:
            matches = re.findall(r"\[(S\d+)\]\s+\([^)]+\):\s+([^\n]+)", prompt)
            findings = []
            for sid, txt in matches[:3]:
                self._sid_text[sid] = txt
                findings.append({"text": txt[:140], "source_ids": [sid]})
            return LLMStructuredResponse(
                parsed=MapSummaryLLMOutput(key_findings=findings),
                raw_text="{}",
                provider="gemini",
                model="mock",
                latency_ms=1.0,
            )
        # Handle both Map->Reduce and single-pass Reduce prompts
        direct_matches = re.findall(r"\[(S\d+)\]\s+\([^)]+\):?\s+([^\n\"]+)", prompt)
        for sid, txt in direct_matches:
            self._sid_text.setdefault(sid, txt)
        json_sids = re.findall(r'"(S\d+)"', prompt) or [m[0] for m in direct_matches]
        first_sid = json_sids[0] if json_sids else None
        is_amend = "contract_amendment" in prompt
        overview = (
            "Comparative summary of original contract and amendment highlighting modified clauses."
            if is_amend
            else f"Synthesized summary covering {', '.join(json_sids) or 'available evidence'}."
        )
        claim_txt = self._sid_text.get(first_sid or "", "Available evidence summary.")
        return LLMStructuredResponse(
            parsed=ReduceSummaryLLMOutput(
                executive_overview=overview,
                key_findings=[{"text": claim_txt[:140], "source_ids": [first_sid]}]
                if first_sid
                else [],
            ),
            raw_text="{}",
            provider="gemini",
            model="mock",
            latency_ms=1.0,
        )


def test_task_16_2_unit_grouping_and_summarization() -> None:
    ws = str(uuid4())

    # --- Fixtures ---
    d_epa = str(uuid4())
    f_epa = [
        _make_fact(
            ws, d_epa, "b1", "epa_notice.pdf", 1,
            fact_type="obligation", entity="Municipal Water Plant", metric="effluent turbidity",
            numeric_value=1.0, raw_value="1.0 NTU", unit="NTU", period="2025",
            statement="EPA Clean Water Act permit requires effluent turbidity below 1.0 NTU and weekly discharge monitoring.",
        )
    ]
    b_epa = [
        StructuredBlock(
            document_id=d_epa, filename="epa_notice.pdf", page=1, block_id="b1",
            type="text", content="Environmental Protection Agency compliance notice: effluent discharge pollutant limits under Clean Water Act permit.",
            bbox=[50.0, 50.0, 400.0, 90.0], reading_order=0, extraction_method="pymupdf",
        ).model_dump()
    ]

    d_inv = str(uuid4())
    f_inv = [
        _make_fact(
            ws, d_inv, "b1", "catalog.xlsx", None, sheet_name="Stock", row_range=[1, 20],
            entity="PRD-1401 | Eye Mask", metric="unit cost",
            numeric_value=10.95, raw_value="10.95", unit="USD",
            statement="SKU PRD-1401 Eye Mask wholesale retail inventory unit cost 10.95 USD from warehouse stock.",
        )
    ]
    b_inv = [
        StructuredBlock(
            document_id=d_inv, filename="catalog.xlsx", page=None, sheet_name="Stock", row_range=[1, 20],
            block_id="b1", type="table",
            content="| SKU | Product | Unit Cost | Warehouse |\n| --- | --- | --- | --- |\n| PRD-1401 | Eye Mask | 10.95 | East |",
            reading_order=0, extraction_method="openpyxl",
        ).model_dump()
    ]

    d_rep = str(uuid4())
    f_rep = [
        _make_fact(
            ws, d_rep, "b1", "annual_report.pdf", 12,
            entity="Acme Corp", metric="revenue",
            numeric_value=1250.0, raw_value="INR 1,250 crore", unit="INR crore", period="FY2024",
            statement="Acme Corp consolidated audited revenue for FY2024 reached INR 1,250 crore with strong EBITDA margin.",
        )
    ]
    b_rep = [
        StructuredBlock(
            document_id=d_rep, filename="annual_report.pdf", page=12, block_id="b1",
            type="text", content="Acme Corp Annual Financial Report FY2024: consolidated revenue INR 1,250 crore, audited balance sheet and EBITDA.",
            bbox=[50.0, 50.0, 400.0, 90.0], reading_order=0, extraction_method="pymupdf",
        ).model_dump()
    ]

    d_xls = str(uuid4())
    f_xls = [
        _make_fact(
            ws, d_xls, "b1", "ledger_fy24.xlsx", None, sheet_name="Summary", row_range=[1, 10],
            entity="Acme Corp", metric="revenue",
            numeric_value=1250.0, raw_value="1250", unit="INR crore", period="FY2024",
            statement="Acme Corp FY2024 financial statement revenue 1250 INR crore and EBITDA 250 INR crore.",
        )
    ]
    b_xls = [
        StructuredBlock(
            document_id=d_xls, filename="ledger_fy24.xlsx", page=None, sheet_name="Summary", row_range=[1, 10],
            block_id="b1", type="table",
            content="| Entity | Metric | FY2024 | Unit |\n| --- | --- | --- | --- |\n| Acme Corp | Revenue | 1250 | INR crore |\n| Acme Corp | EBITDA | 250 | INR crore |",
            reading_order=0, extraction_method="openpyxl",
        ).model_dump()
    ]

    d_con = str(uuid4())
    f_con = [
        _make_fact(
            ws, d_con, "b1", "msa.pdf", 4,
            fact_type="obligation", entity="Northstar Systems", metric="termination notice", period="2024",
            statement="Master Services Agreement Contract #MSA-2024-01: Northstar Systems must provide 30 days written notice for termination under governing law.",
        )
    ]
    b_con = [
        StructuredBlock(
            document_id=d_con, filename="msa.pdf", page=4, block_id="b1",
            type="text", content="Master Services Agreement MSA-2024-01 clause 8: termination, indemnity, and governing law obligations.",
            bbox=[50.0, 50.0, 400.0, 90.0], reading_order=0, extraction_method="pymupdf",
        ).model_dump()
    ]

    d_amd = str(uuid4())
    f_amd = [
        _make_fact(
            ws, d_amd, "b1", "first_amendment.pdf", 1,
            fact_type="obligation", entity="Northstar Systems", metric="termination notice", period="2024",
            statement="First Amendment to Contract #MSA-2024-01 amends and supersedes clause 8: Northstar Systems termination notice is extended to 60 days.",
        )
    ]
    b_amd = [
        StructuredBlock(
            document_id=d_amd, filename="first_amendment.pdf", page=1, block_id="b1",
            type="text", content="First Amendment to Master Services Agreement MSA-2024-01: amends and supersedes termination notice clause 8.",
            bbox=[50.0, 50.0, 400.0, 90.0], reading_order=0, extraction_method="pymupdf",
        ).model_dump()
    ]

    # 1. EPA letter + retail inventory -> two independent summaries
    res_unrel = asyncio.run(
        summarize_workspace(
            workspace_id=ws,
            facts=f_epa + f_inv,
            blocks=b_epa + b_inv,
            llm_router=_DeterministicMockRouter(),
        )
    )
    assert res_unrel.relationship_mode == "independent_groups"
    assert len(res_unrel.document_groups) == 2
    assert {len(g.document_ids) for g in res_unrel.document_groups} == {1}
    assert len(res_unrel.citations) == 2
    assert [c.citation_id for c in res_unrel.citations] == [1, 2]

    # 2. Annual report + corresponding financial spreadsheet -> combined summary
    res_fin = asyncio.run(
        summarize_workspace(
            workspace_id=ws,
            facts=f_rep + f_xls,
            blocks=b_rep + b_xls,
            llm_router=_DeterministicMockRouter(),
        )
    )
    assert res_fin.relationship_mode == "combined"
    assert len(res_fin.document_groups) == 1
    assert res_fin.document_groups[0].relationship_type == "complementary_financial"
    assert set(res_fin.document_groups[0].document_ids) == {d_rep, d_xls}

    # 3. Original contract + amendment -> comparative summary
    res_con = asyncio.run(
        summarize_workspace(
            workspace_id=ws,
            facts=f_con + f_amd,
            blocks=b_con + b_amd,
            llm_router=_DeterministicMockRouter(),
        )
    )
    assert res_con.relationship_mode == "combined"
    assert len(res_con.document_groups) == 1
    assert res_con.document_groups[0].relationship_type == "contract_amendment"
    assert "Comparative summary" in res_con.executive_overview

    # 4. Mixed related + unrelated collection -> 3 separate thematic groups
    res_mixed = asyncio.run(
        summarize_workspace(
            workspace_id=ws,
            facts=f_rep + f_xls + f_epa + f_inv,
            blocks=b_rep + b_xls + b_epa + b_inv,
            llm_router=_DeterministicMockRouter(),
        )
    )
    assert res_mixed.relationship_mode == "independent_groups"
    assert len(res_mixed.document_groups) == 3
    group_sets = [set(g.document_ids) for g in res_mixed.document_groups]
    assert {d_rep, d_xls} in group_sets
    assert {d_epa} in group_sets
    assert {d_inv} in group_sets
    assert "3 distinct document groups" in res_mixed.executive_overview

    # 5. Single document -> existing single_document behaviour unchanged
    res_single = asyncio.run(
        summarize_workspace(
            workspace_id=ws,
            facts=f_rep,
            blocks=b_rep,
            llm_router=_DeterministicMockRouter(),
        )
    )
    assert res_single.relationship_mode == "single_document"
    assert len(res_single.document_groups) == 1
    assert res_single.document_groups[0].relationship_type == "single_document"


def run_live_task_16_2_tests() -> None:
    """Live Supabase + BGE-small + LLM test with mixed related & unrelated documents."""
    admin = get_supabase_client()
    auth_client = get_supabase_auth_client()
    tag = uuid4().hex[:8]
    email = f"saransh_rel_{tag}@example.com"
    password = f"TestPass!_{tag}"
    user_id = None
    ws_id = None

    try:
        user_id = admin.auth.admin.create_user(
            {"email": email, "password": password, "email_confirm": True}
        ).user.id
        session = auth_client.auth.sign_in_with_password({"email": email, "password": password})
        client = get_user_scoped_client(session.session.access_token)

        ws_id = client.table("workspaces").insert({"user_id": user_id, "name": f"RelTest_{tag}"}).execute().data[0]["id"]
        d_epa, d_inv, d_rep, d_xls = str(uuid4()), str(uuid4()), str(uuid4()), str(uuid4())

        for did, fname, mime in [
            (d_epa, "epa_letter.pdf", "application/pdf"),
            (d_inv, "retail_inventory.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            (d_rep, "acme_annual_report.pdf", "application/pdf"),
            (d_xls, "acme_financials.xlsx", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
        ]:
            client.table("documents").insert(
                {
                    "id": did,
                    "workspace_id": ws_id,
                    "filename": fname,
                    "storage_bucket": "saransh",
                    "storage_path": f"{ws_id}/{did}/{fname}",
                    "mime_type": mime,
                    "file_size_bytes": 512,
                    "processing_status": "completed",
                }
            ).execute()

        b_epa = [StructuredBlock(document_id=d_epa, filename="epa_letter.pdf", page=1, block_id=f"{d_epa}_p1_b0", type="text", content="EPA Clean Water Act compliance notice: municipal effluent discharge turbidity must remain below 1.0 NTU.", bbox=[50.0, 50.0, 400.0, 90.0], reading_order=0, extraction_method="pymupdf")]
        b_inv = [StructuredBlock(document_id=d_inv, filename="retail_inventory.xlsx", page=None, sheet_name="Inventory", row_range=[1, 10], block_id=f"{d_inv}_s0_b0", type="table", content="| SKU | Product | Supplier | Unit Cost |\n| --- | --- | --- | --- |\n| PRD-1401 | Eye Mask | Global Source Direct | 10.95 |", reading_order=0, extraction_method="openpyxl")]
        b_rep = [StructuredBlock(document_id=d_rep, filename="acme_annual_report.pdf", page=12, block_id=f"{d_rep}_p12_b0", type="text", content="Acme Corp FY2024 Annual Report: Consolidated audited revenue was INR 1,250 crore.", bbox=[50.0, 50.0, 400.0, 90.0], reading_order=0, extraction_method="pymupdf")]
        b_xls = [StructuredBlock(document_id=d_xls, filename="acme_financials.xlsx", page=None, sheet_name="Revenue", row_range=[1, 5], block_id=f"{d_xls}_s0_b0", type="table", content="| Entity | Metric | Period | Value | Unit |\n| --- | --- | --- | --- | --- |\n| Acme Corp | Revenue | FY2024 | 1250 | INR crore |", reading_order=0, extraction_method="openpyxl")]

        doc_repo = DocumentRepository(client)
        for did, blks in [(d_epa, b_epa), (d_inv, b_inv), (d_rep, b_rep), (d_xls, b_xls)]:
            assert doc_repo.persist_document_extraction(ws_id, did, blks, [], user_id=user_id).ok

        ev_repo = EvidenceRepository(client)
        for did, fact_dict in [
            (d_epa, _make_fact(ws_id, d_epa, b_epa[0].block_id, "epa_letter.pdf", 1, fact_type="obligation", entity="Municipal Plant", metric="effluent turbidity", numeric_value=1.0, raw_value="1.0 NTU", unit="NTU", period="2025", statement="EPA Clean Water Act permit requires effluent turbidity below 1.0 NTU.")),
            (d_inv, _make_fact(ws_id, d_inv, b_inv[0].block_id, "retail_inventory.xlsx", None, sheet_name="Inventory", row_range=[1, 10], entity="PRD-1401 | Eye Mask", metric="unit cost", numeric_value=10.95, raw_value="10.95", unit="USD", statement="SKU PRD-1401 Eye Mask retail inventory unit cost 10.95 USD from Global Source Direct.")),
            (d_rep, _make_fact(ws_id, d_rep, b_rep[0].block_id, "acme_annual_report.pdf", 12, entity="Acme Corp", metric="revenue", numeric_value=1250.0, raw_value="INR 1,250 crore", unit="INR crore", period="FY2024", statement="Acme Corp consolidated audited revenue for FY2024 was INR 1,250 crore.")),
            (d_xls, _make_fact(ws_id, d_xls, b_xls[0].block_id, "acme_financials.xlsx", None, sheet_name="Revenue", row_range=[1, 5], entity="Acme Corp", metric="revenue", numeric_value=1250.0, raw_value="1250", unit="INR crore", period="FY2024", statement="Acme Corp financial statement revenue for FY2024 was 1250 INR crore.")),
        ]:
            n, errs = ev_repo.persist_facts(ws_id, did, [EvidenceFact(**fact_dict)], user_id=user_id)
            assert n == 1 and not errs

        summary = asyncio.run(
            summarize_workspace(
                workspace_id=ws_id,
                client=client,
                llm_router=get_llm_router(),
            )
        )
        assert summary.relationship_mode == "independent_groups"
        assert len(summary.document_groups) == 3
        group_sets = [set(g.document_ids) for g in summary.document_groups]
        assert {d_rep, d_xls} in group_sets
        assert {d_epa} in group_sets
        assert {d_inv} in group_sets
        assert summary.rejected_citations == 0

        print(
            json.dumps(
                {
                    "status": "ALL LIVE TASK 16.2 TESTS PASSED",
                    "relationship_mode": summary.relationship_mode,
                    "groups_count": len(summary.document_groups),
                    "groups": [
                        {
                            "label": g.group_label,
                            "type": g.relationship_type,
                            "filenames": g.filenames,
                        }
                        for g in summary.document_groups
                    ],
                    "citations": len(summary.citations),
                    "rejected_citations": summary.rejected_citations,
                    "api_requests": summary.api_requests,
                    "latency_ms": summary.latency_ms,
                },
                indent=2,
            ),
            flush=True,
        )
    finally:
        if ws_id:
            admin.table("workspaces").delete().eq("id", ws_id).execute()
        if user_id:
            admin.auth.admin.delete_user(user_id)
        print("CLEANUP COMPLETED", flush=True)


if __name__ == "__main__":
    test_task_16_2_unit_grouping_and_summarization()
    print("ALL TASK 16.2 UNIT TESTS PASSED", flush=True)
    run_live_task_16_2_tests()
