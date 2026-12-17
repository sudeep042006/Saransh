from __future__ import annotations

import math
from typing import Callable
from uuid import UUID

from pydantic import BaseModel, Field
from supabase import Client

from backend.config import settings
from backend.schemas.document import StructuredBlock, validate_unique_block_ids
from backend.services.retrieval.chunking import DocumentChunk

EMBEDDING_DIMENSIONS = 384
DEFAULT_EMBEDDING_BATCH_SIZE = 16


class RepositoryError(RuntimeError):
    """Raised when ownership verification or payload validation fails."""


class BatchFailure(BaseModel):
    batch_index: int
    start_index: int
    end_index: int
    error: str


class PersistenceBatchResult(BaseModel):
    workspace_id: str
    document_id: str
    blocks_persisted: int = 0
    chunks_persisted: int = 0
    failed_block_batches: list[BatchFailure] = Field(default_factory=list)
    failed_chunk_batches: list[BatchFailure] = Field(default_factory=list)
    ok: bool = True


def _block_to_db_row(workspace_id: str, block: StructuredBlock) -> dict:
    return {
        "workspace_id": workspace_id,
        "document_id": str(block.document_id),
        "filename": block.filename,
        "page": block.page,
        "block_id": block.block_id,
        "type": block.type,
        "content": block.content,
        "bbox": block.bbox,
        "reading_order": block.reading_order,
        "extraction_method": block.extraction_method,
        "confidence": block.confidence,
        "sheet_name": block.sheet_name,
        "row_range": block.row_range,
    }


class DocumentRepository:
    """Idempotent, batched persistence for extracted_blocks and document_chunks."""

    def __init__(
        self,
        client: Client,
        *,
        batch_size: int | None = None,
        embedding_batch_size: int | None = None,
    ) -> None:
        resolved_batch = settings.db_write_batch_size if batch_size is None else batch_size
        resolved_emb = settings.embedding_batch_size if embedding_batch_size is None else embedding_batch_size
        if resolved_batch < 1:
            raise ValueError("batch_size must be >= 1.")
        if resolved_emb < 1:
            raise ValueError("embedding_batch_size must be >= 1.")
        self._client = client
        self.batch_size = resolved_batch
        self.embedding_batch_size = resolved_emb

    def verify_document_ownership(
        self,
        workspace_id: str,
        document_id: str,
        *,
        user_id: str | None = None,
    ) -> None:
        """Verify workspace and document exist and are accessible to the caller."""
        ws_str = str(UUID(workspace_id))
        doc_str = str(UUID(document_id))

        ws_query = self._client.table("workspaces").select("id, user_id").eq("id", ws_str)
        if user_id is not None:
            ws_query = ws_query.eq("user_id", str(UUID(user_id)))
        ws_rows = getattr(ws_query.limit(1).execute(), "data", None) or []
        if not ws_rows:
            raise RepositoryError("Workspace not found or access denied.")

        doc_rows = (
            getattr(
                self._client.table("documents")
                .select("id")
                .eq("id", doc_str)
                .eq("workspace_id", ws_str)
                .limit(1)
                .execute(),
                "data",
                None,
            )
            or []
        )
        if not doc_rows:
            raise RepositoryError("Document not found in workspace or access denied.")

    def _upsert_in_batches(
        self,
        table_name: str,
        rows: list[dict],
        on_conflict: str,
    ) -> tuple[int, list[BatchFailure]]:
        persisted = 0
        failures: list[BatchFailure] = []

        for batch_idx, start in enumerate(range(0, len(rows), self.batch_size)):
            end = min(len(rows), start + self.batch_size)
            batch = rows[start:end]
            try:
                self._client.table(table_name).upsert(
                    batch,
                    on_conflict=on_conflict,
                ).execute()
                persisted += len(batch)
            except Exception as exc:
                failures.append(
                    BatchFailure(
                        batch_index=batch_idx,
                        start_index=start,
                        end_index=end,
                        error=str(exc) or exc.__class__.__name__,
                    )
                )

        return persisted, failures

    def persist_blocks(
        self,
        workspace_id: str,
        document_id: str,
        blocks: list[StructuredBlock],
        *,
        user_id: str | None = None,
    ) -> tuple[int, list[BatchFailure]]:
        """Persist validated StructuredBlocks idempotently in batches."""
        ws_str = str(UUID(workspace_id))
        doc_str = str(UUID(document_id))
        self.verify_document_ownership(ws_str, doc_str, user_id=user_id)

        if not blocks:
            return 0, []

        validate_unique_block_ids(blocks)
        for block in blocks:
            if str(block.document_id) != doc_str:
                raise RepositoryError(
                    f"Block '{block.block_id}' belongs to document '{block.document_id}', "
                    f"expected '{doc_str}'."
                )

        rows = [_block_to_db_row(ws_str, b) for b in blocks]
        return self._upsert_in_batches("extracted_blocks", rows, on_conflict="document_id,block_id")

    def persist_chunks(
        self,
        workspace_id: str,
        document_id: str,
        chunks: list[DocumentChunk],
        *,
        user_id: str | None = None,
    ) -> tuple[int, list[BatchFailure]]:
        """Persist DocumentChunks idempotently in batches."""
        ws_str = str(UUID(workspace_id))
        doc_str = str(UUID(document_id))
        self.verify_document_ownership(ws_str, doc_str, user_id=user_id)

        if not chunks:
            return 0, []

        rows: list[dict] = []
        for chunk in chunks:
            if str(chunk.document_id) != doc_str:
                raise RepositoryError(
                    f"Chunk '{chunk.chunk_id}' belongs to document '{chunk.document_id}', "
                    f"expected '{doc_str}'."
                )
            rows.append(chunk.to_db_row(ws_str))

        return self._upsert_in_batches("document_chunks", rows, on_conflict="document_id,chunk_index")

    def persist_document_extraction(
        self,
        workspace_id: str,
        document_id: str,
        blocks: list[StructuredBlock],
        chunks: list[DocumentChunk],
        *,
        user_id: str | None = None,
    ) -> PersistenceBatchResult:
        """Persist extracted_blocks first, then document_chunks, supporting safe retries."""
        ws_str = str(UUID(workspace_id))
        doc_str = str(UUID(document_id))

        blocks_count, block_failures = self.persist_blocks(
            ws_str, doc_str, blocks, user_id=user_id
        )
        if block_failures:
            return PersistenceBatchResult(
                workspace_id=ws_str,
                document_id=doc_str,
                blocks_persisted=blocks_count,
                chunks_persisted=0,
                failed_block_batches=block_failures,
                failed_chunk_batches=[],
                ok=False,
            )

        chunks_count, chunk_failures = self.persist_chunks(
            ws_str, doc_str, chunks, user_id=user_id
        )
        return PersistenceBatchResult(
            workspace_id=ws_str,
            document_id=doc_str,
            blocks_persisted=blocks_count,
            chunks_persisted=chunks_count,
            failed_block_batches=[],
            failed_chunk_batches=chunk_failures,
            ok=not chunk_failures,
        )

    def list_blocks(self, workspace_id: str, document_id: str) -> list[dict]:
        """Fetch persisted blocks for a document in reading order."""
        ws_str = str(UUID(workspace_id))
        doc_str = str(UUID(document_id))
        res = (
            self._client.table("extracted_blocks")
            .select("*")
            .eq("workspace_id", ws_str)
            .eq("document_id", doc_str)
            .order("page")
            .order("reading_order")
            .execute()
        )
        return getattr(res, "data", None) or []

    def list_chunks(self, workspace_id: str, document_id: str) -> list[dict]:
        """Fetch persisted chunks for a document in chunk_index order."""
        ws_str = str(UUID(workspace_id))
        doc_str = str(UUID(document_id))
        res = (
            self._client.table("document_chunks")
            .select("*")
            .eq("workspace_id", ws_str)
            .eq("document_id", doc_str)
            .order("chunk_index")
            .execute()
        )
        return getattr(res, "data", None) or []

    def get_chunks_missing_embeddings(
        self,
        workspace_id: str,
        document_id: str,
        *,
        user_id: str | None = None,
        limit: int | None = None,
    ) -> list[dict]:
        """Return chunks in chunk_index order whose embedding is NULL (resumable)."""
        ws_str = str(UUID(workspace_id))
        doc_str = str(UUID(document_id))
        self.verify_document_ownership(ws_str, doc_str, user_id=user_id)

        query = (
            self._client.table("document_chunks")
            .select("id, workspace_id, document_id, chunk_index, content")
            .eq("workspace_id", ws_str)
            .eq("document_id", doc_str)
            .is_("embedding", "null")
            .order("chunk_index")
        )
        if limit is not None:
            query = query.limit(limit)
        return getattr(query.execute(), "data", None) or []

    @staticmethod
    def _validate_embedding_pairs(
        chunk_embeddings: list[tuple[str, list[float]]],
    ) -> list[tuple[str, list[float]]]:
        seen_ids: set[str] = set()
        validated: list[tuple[str, list[float]]] = []
        for chunk_id, vec in chunk_embeddings:
            cid = str(UUID(chunk_id))
            if cid in seen_ids:
                raise RepositoryError(f"Duplicate chunk_id '{cid}' in embedding batch.")
            seen_ids.add(cid)

            if len(vec) != EMBEDDING_DIMENSIONS:
                raise RepositoryError(
                    f"Chunk '{cid}' embedding has {len(vec)} dimensions; expected {EMBEDDING_DIMENSIONS}."
                )
            if not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in vec):
                raise RepositoryError(f"Chunk '{cid}' embedding contains non-finite values.")
            if not any(x != 0.0 for x in vec):
                raise RepositoryError(f"Chunk '{cid}' embedding is a zero vector.")

            validated.append((cid, [float(x) for x in vec]))
        return validated

    def persist_chunk_embeddings(
        self,
        workspace_id: str,
        document_id: str,
        chunk_embeddings: list[tuple[str, list[float]]],
        *,
        user_id: str | None = None,
        batch_size: int | None = None,
    ) -> tuple[int, list[BatchFailure]]:
        """Persist validated 384-d embeddings via bulk_update_chunk_embeddings RPC."""
        effective_batch_size = batch_size if batch_size is not None else self.embedding_batch_size
        if effective_batch_size < 1:
            raise ValueError("batch_size must be >= 1.")

        ws_str = str(UUID(workspace_id))
        doc_str = str(UUID(document_id))
        self.verify_document_ownership(ws_str, doc_str, user_id=user_id)

        if not chunk_embeddings:
            return 0, []

        validated = self._validate_embedding_pairs(chunk_embeddings)

        # Verify every target chunk belongs to (workspace_id, document_id)
        existing_rows = (
            getattr(
                self._client.table("document_chunks")
                .select("id")
                .eq("workspace_id", ws_str)
                .eq("document_id", doc_str)
                .execute(),
                "data",
                None,
            )
            or []
        )
        owned_ids = {str(r["id"]) for r in existing_rows}
        missing = [cid for cid, _ in validated if cid not in owned_ids]
        if missing:
            raise RepositoryError(
                f"Cross-workspace or missing chunk_ids rejected: {missing[:5]}"
            )

        persisted = 0
        failures: list[BatchFailure] = []
        for batch_idx, start in enumerate(range(0, len(validated), effective_batch_size)):
            end = min(len(validated), start + effective_batch_size)
            batch = validated[start:end]
            chunk_ids = [cid for cid, _ in batch]
            vectors = [vec for _, vec in batch]
            try:
                res = self._client.rpc(
                    "bulk_update_chunk_embeddings",
                    {
                        "p_workspace_id": ws_str,
                        "p_document_id": doc_str,
                        "p_chunk_ids": chunk_ids,
                        "p_embeddings": vectors,
                    },
                ).execute()
                updated_count = getattr(res, "data", None)
                if updated_count != len(batch):
                    raise RepositoryError(
                        f"Bulk RPC updated {updated_count} rows; expected {len(batch)}."
                    )
                persisted += len(batch)
            except Exception as exc:
                failures.append(
                    BatchFailure(
                        batch_index=batch_idx,
                        start_index=start,
                        end_index=end,
                        error=str(exc) or exc.__class__.__name__,
                    )
                )

        return persisted, failures

    def embed_and_persist_document_chunks(
        self,
        workspace_id: str,
        document_id: str,
        *,
        embedding_engine,
        user_id: str | None = None,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> tuple[int, list[BatchFailure]]:
        """Resumably embed all chunks with NULL embedding and persist vectors."""
        pending = self.get_chunks_missing_embeddings(
            workspace_id, document_id, user_id=user_id
        )
        if not pending:
            return 0, []

        texts = [row["content"] for row in pending]
        vectors = embedding_engine.embed_documents(
            texts,
            batch_size=self.embedding_batch_size,
            progress_callback=progress_callback,
        )
        pairs = [(str(row["id"]), vec) for row, vec in zip(pending, vectors)]
        return self.persist_chunk_embeddings(
            workspace_id,
            document_id,
            pairs,
            batch_size=min(self.batch_size, 200),
            user_id=user_id,
        )

