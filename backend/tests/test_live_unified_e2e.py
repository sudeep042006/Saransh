"""Live Supabase + LLM Task 15 E2E test with PDF + XLSX + CSV in one workspace."""

from __future__ import annotations

import datetime as dt
import json
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import openpyxl
import pymupdf
from fastapi.testclient import TestClient

from backend.database.supabase_client import (
    delete_from_storage,
    get_supabase_auth_client,
    get_supabase_client,
)
from backend.main import app


def _build_test_files(tmp_dir: Path) -> tuple[bytes, bytes, bytes]:
    # 1. PDF (Revenue FY2024 = 1250 INR crore)
    pdf = pymupdf.open()
    p1 = pdf.new_page()
    p1.insert_text(
        (50, 72),
        "1. Contract Financial Terms\nAcme Ltd consolidated revenue for FY2024 was INR 1,250 crore.",
        fontsize=12,
    )
    pdf_bytes = pdf.tobytes()
    pdf.close()

    # 2. Multi-sheet XLSX (Revenue FY2024 = 1180 INR crore -> deliberate contradiction with PDF!)
    xlsx_path = tmp_dir / "financials.xlsx"
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Revenue_Summary"
    ws1.append(["Entity", "Metric", "Period", "Amount", "Unit"])
    ws1.append(["Acme Ltd", "revenue", "FY2024", 1180, "INR crore"])
    ws2 = wb.create_sheet("Compliance")
    ws2.append(["Compliance_Code", "Deadline", "Penalty_Rate"])
    ws2.append(["00421", dt.date(2025, 3, 31), 0.145])
    ws2["C2"].number_format = "0.0%"
    wb.save(str(xlsx_path))
    wb.close()
    xlsx_bytes = xlsx_path.read_bytes()

    # 3. CSV with quoted multiline + leading zero
    csv_bytes = (
        'Code,Entity,Metric,Period,Amount,Unit,Note\n'
        '00789,Acme Ltd,ebitda,FY2024,250,INR crore,"Verified EBITDA\nExcludes one-off gain"\n'
    ).encode("utf-8")

    return pdf_bytes, xlsx_bytes, csv_bytes


def run_live_unified_e2e() -> None:
    admin = get_supabase_client()
    auth_client = get_supabase_auth_client()
    tc = TestClient(app)

    tag = uuid4().hex[:8]
    email = f"saransh_u15_{tag}@example.com"
    password = f"TestPass!_{tag}"
    user_id = None
    ws_id = None
    storage_paths: list[str] = []

    try:
        u = admin.auth.admin.create_user({"email": email, "password": password, "email_confirm": True})
        user_id = str(u.user.id)
        tok = auth_client.auth.sign_in_with_password({"email": email, "password": password}).session.access_token
        headers = {"Authorization": f"Bearer {tok}"}

        ws_id = tc.post("/workspaces", json={"name": f"Unified E2E {tag}"}, headers=headers).json()["id"]

        with tempfile.TemporaryDirectory() as tmp:
            pdf_b, xlsx_b, csv_b = _build_test_files(Path(tmp))
            up = tc.post(
                f"/workspaces/{ws_id}/documents",
                files=[
                    ("files", ("contract.pdf", pdf_b, "application/pdf")),
                    ("files", ("financials.xlsx", xlsx_b, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                    ("files", ("audit_notes.csv", csv_b, "text/csv")),
                ],
                headers=headers,
            )
            assert up.status_code == 201, up.text
            uploaded = up.json()["uploaded"]
            assert len(uploaded) == 3, up.json()
            storage_paths = [d["storage_path"] for d in uploaded]
            doc_ids_by_name = {d["filename"]: d["id"] for d in uploaded}

        t0 = time.perf_counter()
        proc = tc.post(f"/workspaces/{ws_id}/documents/process", headers=headers)
        assert proc.status_code == 202, proc.text

        ws_prog = None
        for _ in range(90):
            r = tc.get(f"/workspaces/{ws_id}/progress", headers=headers)
            assert r.status_code == 200
            ws_prog = r.json()
            if ws_prog["completed"] + ws_prog["failed"] == 3:
                break
            time.sleep(1.0)
        total_proc_sec = round(time.perf_counter() - t0, 2)

        assert ws_prog is not None and ws_prog["completed"] == 3, ws_prog
        by_name = {d["filename"]: d for d in ws_prog["documents"]}
        assert by_name["contract.pdf"]["page_count"] == 1
        assert by_name["financials.xlsx"]["page_count"] is None
        assert by_name["audit_notes.csv"]["page_count"] is None

        # Verify evidence & contradictions
        ev = tc.get(f"/workspaces/{ws_id}/evidence", headers=headers).json()
        assert ev["total"] >= 4, ev
        con = tc.get(f"/workspaces/{ws_id}/contradictions", headers=headers).json()
        assert con["total"] >= 1, f"Expected cross-format PDF vs XLSX contradiction, got: {con}"
        assert any(c["classification"] == "potential_contradiction" for c in con["items"]), con

        # Combined workspace summary
        summary = tc.post(f"/workspaces/{ws_id}/summary", json={}, headers=headers)
        assert summary.status_code == 200, summary.text
        sum_json = summary.json()
        assert not sum_json["insufficient_evidence"]

        # Spreadsheet-specific Q&A
        qa_sheet = tc.post(
            f"/workspaces/{ws_id}/qa",
            json={"query": "What is the Compliance_Code, Deadline, and Penalty_Rate in financials.xlsx?"},
            headers=headers,
        )
        assert qa_sheet.status_code == 200, qa_sheet.text
        qa_sheet_json = qa_sheet.json()
        assert "00421" in qa_sheet_json["answer"]
        sheet_cits = [c for c in qa_sheet_json["citations"] if c.get("sheet_name") == "Compliance"]
        assert len(sheet_cits) >= 1 and sheet_cits[0]["row_range"] == [1, 2], qa_sheet_json

        # Cross-document Q&A
        qa_cross = tc.post(
            f"/workspaces/{ws_id}/qa",
            json={"query": "What is Acme Ltd revenue in contract.pdf vs financials.xlsx, and what is EBITDA in audit_notes.csv?"},
            headers=headers,
        )
        assert qa_cross.status_code == 200, qa_cross.text
        qa_cross_json = qa_cross.json()
        cited_files = {c["filename"] for c in qa_cross_json["citations"]}

        print(json.dumps({
            "status": "ALL TASK 15 LIVE MULTI-FORMAT E2E TESTS PASSED",
            "total_processing_sec": total_proc_sec,
            "ingestion_ms_per_doc": {fn: by_name[fn]["ingestion_duration_ms"] for fn in doc_ids_by_name},
            "evidence_facts_total": ev["total"],
            "contradictions_total": con["total"],
            "contradiction_summaries": [c["discrepancy_summary"] for c in con["items"]],
            "summary_latency_ms": sum_json["latency_ms"],
            "summary_citations_count": len(sum_json["citations"]),
            "spreadsheet_qa_answer": qa_sheet_json["answer"],
            "spreadsheet_citation_example": sheet_cits[0],
            "cross_doc_qa_answer": qa_cross_json["answer"],
            "cross_doc_cited_files": sorted(cited_files),
        }, indent=2), flush=True)
    finally:
        if storage_paths:
            delete_from_storage(admin, storage_paths)
        if ws_id:
            admin.table("workspaces").delete().eq("id", ws_id).execute()
        if user_id:
            admin.auth.admin.delete_user(user_id)
        print("CLEANUP COMPLETED", flush=True)


if __name__ == "__main__":
    run_live_unified_e2e()

