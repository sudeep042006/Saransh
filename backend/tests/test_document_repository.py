from uuid import uuid4

from backend.database.document_repository import DocumentRepository, RepositoryError
from backend.database.supabase_client import (
    get_supabase_auth_client,
    get_supabase_client,
    get_user_scoped_client,
)
from backend.schemas.document import StructuredBlock
from backend.services.retrieval.chunking import chunk_blocks


def _build_sample_blocks(doc_id: str) -> list[StructuredBlock]:
    return [
        StructuredBlock(
            document_id=doc_id,
            filename="annual_report.pdf",
            page=1,
            block_id=f"{doc_id}_p1_b0",
            type="heading",
            content="1. Financial Highlights",
            bbox=[50.0, 40.0, 400.0, 65.0],
            reading_order=0,
            extraction_method="pymupdf",
        ),
        StructuredBlock(
            document_id=doc_id,
            filename="annual_report.pdf",
            page=1,
            block_id=f"{doc_id}_p1_b1",
            type="text",
            content="Revenue increased to INR 1,250 crore in FY2024.",
            bbox=[50.0, 75.0, 520.0, 105.0],
            reading_order=1,
            extraction_method="pymupdf",
        ),
        StructuredBlock(
            document_id=doc_id,
            filename="disclosures.xlsx",
            page=None,
            block_id=f"{doc_id}_s1_b0",
            type="table",
            content="| Metric | FY2024 |\n| --- | --- |\n| Revenue | 1250 |",
            bbox=None,
            reading_order=0,
            extraction_method="openpyxl",
            sheet_name="Summary",
            row_range=[1, 2],
        ),
    ]


def test_batch_failure_and_retry_handling_unit():
    """Verify partial batch failure reporting and safe idempotent retry."""

    class FlakyClient:
        def __init__(self, ws_id: str, doc_id: str):
            self.ws_id = ws_id
            self.doc_id = doc_id
            self.attempts = 0
            self.stored_blocks: dict[tuple[str, str], dict] = {}
            self.stored_chunks: dict[tuple[str, int], dict] = {}

        def table(self, name: str):
            parent = self

            class Q:
                def __init__(self):
                    self._op = None
                    self._rows = []

                def select(self, *a):
                    self._op = "select"
                    return self

                def eq(self, *a):
                    return self

                def limit(self, *a):
                    return self

                def upsert(self, rows, on_conflict=None):
                    self._op = "upsert"
                    self._rows = rows
                    return self

                def execute(self):
                    if self._op == "select":
                        return type("R", (), {"data": [{"id": parent.doc_id, "user_id": "u"}]})()
                    if name == "extracted_blocks":
                        parent.attempts += 1
                        if parent.attempts == 2:
                            raise ConnectionError("Simulated transient batch 2 error")
                        for r in self._rows:
                            parent.stored_blocks[(r["document_id"], r["block_id"])] = r
                    elif name == "document_chunks":
                        for r in self._rows:
                            parent.stored_chunks[(r["document_id"], r["chunk_index"])] = r
                    return type("R", (), {"data": self._rows})()

            return Q()

    ws_id = str(uuid4())
    doc_id = str(uuid4())
    blocks = _build_sample_blocks(doc_id)
    chunks = chunk_blocks(blocks)
    flaky = FlakyClient(ws_id, doc_id)
    repo = DocumentRepository(flaky, batch_size=2)

    # First run: batch 2 of blocks fails -> chunks not written yet, failure reported
    res1 = repo.persist_document_extraction(ws_id, doc_id, blocks, chunks)
    assert not res1.ok
    assert res1.blocks_persisted == 2
    assert len(res1.failed_block_batches) == 1
    assert res1.chunks_persisted == 0

    # Retry: succeeds idempotently with zero duplicates
    res2 = repo.persist_document_extraction(ws_id, doc_id, blocks, chunks)
    assert res2.ok
    assert res2.blocks_persisted == 3
    assert res2.chunks_persisted == len(chunks)
    assert len(flaky.stored_blocks) == 3
    assert len(flaky.stored_chunks) == len(chunks)


def run_live_supabase_repository_tests():
    admin = get_supabase_client()
    auth_client = get_supabase_auth_client()
    tag = uuid4().hex[:8]
    email_a = f"saransh_repo_a_{tag}@example.com"
    email_b = f"saransh_repo_b_{tag}@example.com"
    password = f"TestPass!_{tag}"

    user_a_id = None
    user_b_id = None
    ws_id = None

    try:
        ua = admin.auth.admin.create_user({"email": email_a, "password": password, "email_confirm": True})
        ub = admin.auth.admin.create_user({"email": email_b, "password": password, "email_confirm": True})
        user_a_id = str(ua.user.id)
        user_b_id = str(ub.user.id)

        tok_a = auth_client.auth.sign_in_with_password({"email": email_a, "password": password}).session.access_token
        tok_b = auth_client.auth.sign_in_with_password({"email": email_b, "password": password}).session.access_token

        client_a = get_user_scoped_client(tok_a)
        client_b = get_user_scoped_client(tok_b)

        ws_id = client_a.table("workspaces").insert({"user_id": user_a_id, "name": f"Repo WS {tag}"}).execute().data[0]["id"]
        doc_id = str(uuid4())
        client_a.table("documents").insert(
            {
                "id": doc_id,
                "workspace_id": ws_id,
                "filename": "annual_report.pdf",
                "storage_bucket": "saransh",
                "storage_path": f"{ws_id}/{doc_id}/annual_report.pdf",
                "processing_status": "pending",
            }
        ).execute()

        blocks = _build_sample_blocks(doc_id)
        chunks = chunk_blocks(blocks)
        repo_a = DocumentRepository(client_a, batch_size=2)
        repo_b = DocumentRepository(client_b, batch_size=2)

        # 1. Persist blocks + chunks
        res = repo_a.persist_document_extraction(ws_id, doc_id, blocks, chunks, user_id=user_a_id)
        assert res.ok and res.blocks_persisted == 3 and res.chunks_persisted == len(chunks), res

        # 2. Idempotent retry -> no duplicate rows
        res_retry = repo_a.persist_document_extraction(ws_id, doc_id, blocks, chunks, user_id=user_a_id)
        assert res_retry.ok
        persisted_blocks = repo_a.list_blocks(ws_id, doc_id)
        persisted_chunks = repo_a.list_chunks(ws_id, doc_id)
        assert len(persisted_blocks) == 3
        assert len(persisted_chunks) == len(chunks)
        assert any(b["row_range"] == [1, 2] for b in persisted_blocks)

        # 3. Foreign key integrity: chunk referencing nonexistent block_id fails batch cleanly
        bad_chunk = chunks[0].model_copy(update={"primary_block_id": "missing_block_id"})
        _, fk_failures = repo_a.persist_chunks(ws_id, doc_id, [bad_chunk], user_id=user_a_id)
        assert len(fk_failures) == 1

        # 4. Cross-user isolation: User B cannot read or write User A's workspace/document
        try:
            repo_b.persist_document_extraction(ws_id, doc_id, blocks, chunks, user_id=user_b_id)
            raise AssertionError("Expected RepositoryError for cross-user write")
        except RepositoryError:
            pass
        assert repo_b.list_blocks(ws_id, doc_id) == []
        assert repo_b.list_chunks(ws_id, doc_id) == []

        print("LIVE SUPABASE REPOSITORY TESTS PASSED (persist, idempotency, FK, cross-user RLS)")
    finally:
        if ws_id:
            admin.table("workspaces").delete().eq("id", ws_id).execute()
        if user_a_id:
            admin.auth.admin.delete_user(user_a_id)
        if user_b_id:
            admin.auth.admin.delete_user(user_b_id)
        print("CLEANUP COMPLETED")


if __name__ == "__main__":
    test_batch_failure_and_retry_handling_unit()
    print("UNIT BATCH FAILURE & RETRY TEST PASSED")
    run_live_supabase_repository_tests()

