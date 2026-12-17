"""End-to-end Task 13 integration test: upload -> process_pdf -> chunk -> embed -> facts -> QA/summary."""

from __future__ import annotations

import json
import time
from uuid import uuid4

import pymupdf
from fastapi.testclient import TestClient

from backend.database.supabase_client import (
    delete_from_storage,
    get_supabase_auth_client,
    get_supabase_client,
)
from backend.main import app


def _make_sample_pdf_bytes() -> bytes:
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((50, 72), "1. Financial Highlights\nConsolidated revenue for FY2024 was INR 1,250 crore.", fontsize=12)
    p2 = doc.new_page()
    p2.insert_text((50, 72), "2. Legal Terms\nForce majeure penalty waiver requires written notice within 15 business days.", fontsize=12)
    return doc.tobytes()


def run_e2e_pipeline_test() -> None:
    admin = get_supabase_client()
    auth_client = get_supabase_auth_client()
    tc = TestClient(app)

    tag = uuid4().hex[:8]
    email = f"saransh_e2e_p_{tag}@example.com"
    password = f"TestPass!_{tag}"
    user_id = None
    ws_id = None
    storage_paths = []

    try:
        u = admin.auth.admin.create_user({"email": email, "password": password, "email_confirm": True})
        user_id = str(u.user.id)
        tok = auth_client.auth.sign_in_with_password({"email": email, "password": password}).session.access_token
        headers = {"Authorization": f"Bearer {tok}"}

        ws_id = tc.post("/workspaces", json={"name": f"E2E Pipeline {tag}"}, headers=headers).json()["id"]
        pdf_bytes = _make_sample_pdf_bytes()
        up = tc.post(
            f"/workspaces/{ws_id}/documents",
            files=[("files", ("e2e_sample.pdf", pdf_bytes, "application/pdf"))],
            headers=headers,
        )
        assert up.status_code == 201, up.text
        doc_id = up.json()["uploaded"][0]["id"]
        storage_paths.append(up.json()["uploaded"][0]["storage_path"])

        proc = tc.post(f"/workspaces/{ws_id}/documents/process", headers=headers)
        assert proc.status_code == 202, proc.text

        # Wait/poll progress endpoint
        final_prog = None
        for _ in range(30):
            r = tc.get(f"/workspaces/{ws_id}/documents/{doc_id}/progress", headers=headers)
            assert r.status_code == 200
            final_prog = r.json()
            if final_prog["processing_status"] in ("completed", "failed"):
                break
            time.sleep(0.5)

        assert final_prog is not None and final_prog["processing_status"] == "completed", final_prog
        assert final_prog["progress_percent"] == 100
        assert final_prog["processed_pages"] == 2

        qa = tc.post(
            f"/workspaces/{ws_id}/qa",
            json={"query": "How many business days are required for force majeure notice?"},
            headers=headers,
        )
        assert qa.status_code == 200, qa.text
        assert "15" in qa.json()["answer"] and len(qa.json()["citations"]) >= 1

        summary = tc.post(f"/workspaces/{ws_id}/summary", json={}, headers=headers)
        assert summary.status_code == 200, summary.text
        assert not summary.json()["insufficient_evidence"]

        print(json.dumps({
            "status": "ALL TASK 13 E2E PIPELINE TESTS PASSED",
            "ingestion_duration_ms": final_prog["ingestion_duration_ms"],
            "qa_latency_ms": qa.json()["total_latency_ms"],
            "summary_latency_ms": summary.json()["latency_ms"],
            "qa_citations": len(qa.json()["citations"]),
            "summary_citations": len(summary.json()["citations"]),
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
    run_e2e_pipeline_test()

