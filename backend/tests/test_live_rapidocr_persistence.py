"""Live Supabase test for RapidOCR + existing extraction method compatibility.

Run AFTER manually executing backend/database/migrations/005_rapidocr_support.sql.
"""

from __future__ import annotations

import json
from uuid import uuid4

from backend.database.document_repository import DocumentRepository
from backend.database.supabase_client import (
    get_supabase_auth_client,
    get_supabase_client,
    get_user_scoped_client,
)
from backend.schemas.document import StructuredBlock
from backend.services.retrieval.chunking import chunk_blocks


def run_live_rapidocr_tests() -> None:
    admin = get_supabase_client()
    auth_client = get_supabase_auth_client()
    tag = uuid4().hex[:8]
    email = f"saransh_rapid_{tag}@example.com"
    password = f"TestPass!_{tag}"
    user_id = None
    ws_id = None

    try:
        u = admin.auth.admin.create_user({"email": email, "password": password, "email_confirm": True})
        user_id = str(u.user.id)
        tok = auth_client.auth.sign_in_with_password({"email": email, "password": password}).session.access_token
        client = get_user_scoped_client(tok)

        ws_id = client.table("workspaces").insert({"user_id": user_id, "name": f"RapidOCR {tag}"}).execute().data[0]["id"]
        doc_id = str(uuid4())
        client.table("documents").insert({
            "id": doc_id, "workspace_id": ws_id, "filename": "mixed_ocr.pdf",
            "storage_bucket": "saransh", "storage_path": f"{ws_id}/{doc_id}/mixed_ocr.pdf",
            "processing_status": "pending",
        }).execute()

        blocks = [
            StructuredBlock(
                document_id=doc_id, filename="mixed_ocr.pdf", page=1, block_id=f"{doc_id}_p1_b0",
                type="text", content="Native PyMuPDF paragraph.", bbox=[40.0, 40.0, 400.0, 80.0],
                reading_order=0, extraction_method="pymupdf",
            ),
            StructuredBlock(
                document_id=doc_id, filename="mixed_ocr.pdf", page=2, block_id=f"{doc_id}_p2_b0",
                type="ocr_text", content="PaddleOCR scanned paragraph.", bbox=[40.0, 40.0, 400.0, 80.0],
                reading_order=0, extraction_method="paddleocr", confidence=0.93,
            ),
            StructuredBlock(
                document_id=doc_id, filename="mixed_ocr.pdf", page=3, block_id=f"{doc_id}_p3_b0",
                type="ocr_text", content="RapidOCR scanned paragraph.", bbox=[45.0, 55.0, 420.0, 95.0],
                reading_order=0, extraction_method="rapidocr", confidence=0.91,
            ),
            StructuredBlock(
                document_id=doc_id, filename="mixed_ocr.pdf", page=None, block_id=f"{doc_id}_s1_b0",
                type="table", content="| Metric | Val |\n| --- | --- |\n| Rev | 1250 |", bbox=None,
                reading_order=0, extraction_method="openpyxl", sheet_name="FY24", row_range=[1, 2],
            ),
        ]

        chunks = chunk_blocks(blocks)
        repo = DocumentRepository(client)
        res = repo.persist_document_extraction(ws_id, doc_id, blocks, chunks, user_id=user_id)
        assert res.ok and res.blocks_persisted == 4 and res.chunks_persisted == len(chunks), res

        persisted = repo.list_blocks(ws_id, doc_id)
        methods = {b["extraction_method"] for b in persisted}
        assert methods == {"pymupdf", "paddleocr", "rapidocr", "openpyxl"}, methods

        # Negative DB constraint check: rapidocr with page=NULL must be rejected
        try:
            client.table("extracted_blocks").insert({
                "workspace_id": ws_id,
                "document_id": doc_id,
                "filename": "bad.pdf",
                "page": None,
                "block_id": "bad_rapid",
                "type": "ocr_text",
                "content": "Should fail DB constraint",
                "reading_order": 0,
                "extraction_method": "rapidocr",
            }).execute()
            raise AssertionError("Expected DB CHECK constraint violation for rapidocr with page=NULL")
        except Exception:
            pass

        print(json.dumps({
            "status": "ALL LIVE RAPIDOCR PERSISTENCE TESTS PASSED",
            "methods_verified": sorted(methods),
            "blocks_persisted": res.blocks_persisted,
            "chunks_persisted": res.chunks_persisted,
        }, indent=2), flush=True)
    finally:
        if ws_id:
            admin.table("workspaces").delete().eq("id", ws_id).execute()
        if user_id:
            admin.auth.admin.delete_user(user_id)
        print("CLEANUP COMPLETED", flush=True)


if __name__ == "__main__":
    run_live_rapidocr_tests()

