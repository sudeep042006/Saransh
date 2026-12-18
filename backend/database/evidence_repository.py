from __future__ import annotations

import time
from uuid import UUID

from supabase import Client

from backend.schemas.evidence import ContradictionRecord, EvidenceFact


def _sanitize_pg_value(value):
    if isinstance(value, str):
        cleaned = value.replace("\x00", "")
        return cleaned.encode("utf-8", errors="replace").decode("utf-8")
    if isinstance(value, list):
        return [_sanitize_pg_value(v) for v in value]
    if isinstance(value, dict):
        return {k: _sanitize_pg_value(v) for k, v in value.items()}
    return value


def _sanitize_pg_row(row: dict) -> dict:
    return {k: _sanitize_pg_value(v) for k, v in row.items()}


class EvidenceRepositoryError(RuntimeError):
    """Raised when evidence ownership verification or validation fails."""


def _is_transient_db_error(exc: Exception) -> bool:
    msg = f"{exc.__class__.__name__} {exc}".lower()
    return any(
        marker in msg
        for marker in (
            "timeout",
            "timed out",
            "57014",
            "502",
            "503",
            "504",
            "connection",
            "disconnect",
            "remoteprotocolerror",
            "reset",
            "broken pipe",
            "eof",
        )
    )


class EvidenceRepository:
    """Workspace-scoped, idempotent persistence for public.evidence_facts."""

    def __init__(self, client: Client, *, batch_size: int = 200) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be >= 1.")
        self._client = client
        self.batch_size = batch_size

    def verify_document_ownership(
        self,
        workspace_id: str,
        document_id: str,
        *,
        user_id: str | None = None,
    ) -> None:
        ws_str = str(UUID(workspace_id))
        doc_str = str(UUID(document_id))

        ws_q = self._client.table("workspaces").select("id").eq("id", ws_str)
        if user_id is not None:
            ws_q = ws_q.eq("user_id", str(UUID(user_id)))
        if not (getattr(ws_q.limit(1).execute(), "data", None) or []):
            raise EvidenceRepositoryError("Workspace not found or access denied.")

        doc_q = (
            self._client.table("documents")
            .select("id")
            .eq("id", doc_str)
            .eq("workspace_id", ws_str)
            .limit(1)
            .execute()
        )
        if not (getattr(doc_q, "data", None) or []):
            raise EvidenceRepositoryError("Document not found in workspace or access denied.")

    def get_processed_block_ids(
        self,
        workspace_id: str,
        document_id: str,
        *,
        user_id: str | None = None,
    ) -> set[str]:
        """Return block_ids that already have facts persisted for resumable extraction."""
        ws_str = str(UUID(workspace_id))
        doc_str = str(UUID(document_id))
        self.verify_document_ownership(ws_str, doc_str, user_id=user_id)

        rows = (
            getattr(
                self._client.table("evidence_facts")
                .select("block_id")
                .eq("workspace_id", ws_str)
                .eq("document_id", doc_str)
                .execute(),
                "data",
                None,
            )
            or []
        )
        return {str(r["block_id"]) for r in rows if r.get("block_id")}

    def persist_facts(
        self,
        workspace_id: str,
        document_id: str,
        facts: list[EvidenceFact],
        *,
        user_id: str | None = None,
    ) -> tuple[int, list[str]]:
        """Persist source-grounded EvidenceFact objects idempotently in batches."""
        ws_str = str(UUID(workspace_id))
        doc_str = str(UUID(document_id))
        self.verify_document_ownership(ws_str, doc_str, user_id=user_id)

        if not facts:
            return 0, []

        seen_ids: set[str] = set()
        rows: list[dict] = []
        for fact in facts:
            if fact.workspace_id != ws_str or fact.document_id != doc_str:
                raise EvidenceRepositoryError(
                    f"Fact '{fact.id}' workspace/document mismatch."
                )
            if fact.id in seen_ids:
                continue
            seen_ids.add(fact.id)
            rows.append(_sanitize_pg_row(fact.to_db_row()))

        persisted = 0
        errors: list[str] = []
        for batch_idx, start in enumerate(range(0, len(rows), self.batch_size)):
            batch = rows[start : start + self.batch_size]
            last_exc: Exception | None = None
            for attempt in range(4):
                try:
                    self._client.table("evidence_facts").upsert(
                        batch,
                        on_conflict="id",
                    ).execute()
                    persisted += len(batch)
                    last_exc = None
                    break
                except Exception as exc:
                    last_exc = exc
                    if _is_transient_db_error(exc) and attempt < 3:
                        time.sleep(0.5 * (2**attempt))
                        continue
                    break
            if last_exc is not None:
                errors.append(f"Batch {batch_idx}: {last_exc}")

        return persisted, errors

    def list_facts(
        self,
        workspace_id: str,
        document_id: str | None = None,
    ) -> list[dict]:
        """List persisted facts for a workspace or specific document."""
        ws_str = str(UUID(workspace_id))
        query = (
            self._client.table("evidence_facts")
            .select("*")
            .eq("workspace_id", ws_str)
        )
        if document_id is not None:
            query = query.eq("document_id", str(UUID(document_id)))
        res = query.order("created_at").execute()
        return getattr(res, "data", None) or []

    def verify_workspace_ownership(
        self,
        workspace_id: str,
        *,
        user_id: str | None = None,
    ) -> None:
        ws_str = str(UUID(workspace_id))
        ws_q = self._client.table("workspaces").select("id").eq("id", ws_str)
        if user_id is not None:
            ws_q = ws_q.eq("user_id", str(UUID(user_id)))
        if not (getattr(ws_q.limit(1).execute(), "data", None) or []):
            raise EvidenceRepositoryError("Workspace not found or access denied.")

    def persist_contradictions(
        self,
        workspace_id: str,
        records: list[ContradictionRecord],
        *,
        user_id: str | None = None,
    ) -> tuple[int, list[str]]:
        """Persist ContradictionRecord objects idempotently into public.contradictions."""
        ws_str = str(UUID(workspace_id))
        self.verify_workspace_ownership(ws_str, user_id=user_id)

        if not records:
            return 0, []

        seen_pairs: set[tuple[str, str]] = set()
        rows: list[dict] = []
        for rec in records:
            if rec.workspace_id != ws_str:
                raise EvidenceRepositoryError(
                    f"Contradiction '{rec.id}' workspace mismatch."
                )
            pair = tuple(sorted((rec.fact_a_id, rec.fact_b_id)))
            if pair[0] == pair[1] or pair in seen_pairs:
                continue
            seen_pairs.add(pair)
            rows.append(_sanitize_pg_row(rec.to_db_row()))

        persisted = 0
        errors: list[str] = []
        for batch_idx, start in enumerate(range(0, len(rows), self.batch_size)):
            batch = rows[start : start + self.batch_size]
            last_exc: Exception | None = None
            for attempt in range(4):
                try:
                    self._client.table("contradictions").upsert(
                        batch,
                        on_conflict="id",
                    ).execute()
                    persisted += len(batch)
                    last_exc = None
                    break
                except Exception as exc:
                    last_exc = exc
                    if _is_transient_db_error(exc) and attempt < 3:
                        time.sleep(0.5 * (2**attempt))
                        continue
                    break
            if last_exc is not None:
                errors.append(f"Contradiction batch {batch_idx}: {last_exc}")

        return persisted, errors

    def list_contradictions(self, workspace_id: str) -> list[dict]:
        """List persisted contradictions in a workspace."""
        ws_str = str(UUID(workspace_id))
        res = (
            self._client.table("contradictions")
            .select("*")
            .eq("workspace_id", ws_str)
            .order("created_at")
            .execute()
        )
        return getattr(res, "data", None) or []

