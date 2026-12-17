"""Traditional top-K semantic RAG baseline for fair comparison against Saransh."""

from __future__ import annotations

import csv
import time
from pathlib import Path

import numpy as np
import openpyxl
import pymupdf
from pydantic import BaseModel, Field

from backend.services.providers.llm_router import LLMRouter
from backend.services.retrieval.embeddings import EmbeddingEngine


class BaselineChunk(BaseModel):
    chunk_id: str
    filename: str
    text: str


class BaselineQALLM(BaseModel):
    insufficient_evidence: bool = False
    answer: str = Field(min_length=1)
    cited_chunk_ids: list[str] = Field(default_factory=list)


class BaselineSummaryLLM(BaseModel):
    summary: str = Field(min_length=1)
    cited_chunk_ids: list[str] = Field(default_factory=list)


def _plain_text_chunks(text: str, filename: str, *, chunk_words: int = 180) -> list[BaselineChunk]:
    words = text.split()
    chunks: list[BaselineChunk] = []
    for i in range(0, len(words), chunk_words):
        piece = " ".join(words[i : i + chunk_words]).strip()
        if piece:
            chunks.append(BaselineChunk(chunk_id=f"{filename}#c{len(chunks)}", filename=filename, text=piece))
    return chunks


class TraditionalRAGBaseline:
    """Naive fixed-word-chunk + dense vector top-K retrieval + single-pass LLM baseline."""

    def __init__(self, embedding_engine: EmbeddingEngine, llm_router: LLMRouter) -> None:
        self.engine = embedding_engine
        self.router = llm_router
        self.chunks: list[BaselineChunk] = []
        self.vectors: np.ndarray | None = None

    def ingest(self, file_paths: list[Path]) -> dict:
        t0 = time.perf_counter()
        all_chunks: list[BaselineChunk] = []
        for path in file_paths:
            ext = path.suffix.lower()
            if ext == ".pdf":
                with pymupdf.open(str(path)) as doc:
                    full_text = "\n".join(page.get_text("text") for page in doc)
                all_chunks.extend(_plain_text_chunks(full_text, path.name))
            elif ext == ".xlsx":
                wb = openpyxl.load_workbook(str(path), data_only=False)
                lines = []
                for ws in wb.worksheets:
                    for row in ws.iter_rows(values_only=True):
                        vals = [str(v) if v is not None else "" for v in row]
                        if any(vals):
                            lines.append(" ".join(vals))
                wb.close()
                all_chunks.extend(_plain_text_chunks("\n".join(lines), path.name))
            elif ext == ".csv":
                with path.open("r", encoding="utf-8-sig", newline="") as fh:
                    rows = [" ".join(r) for r in csv.reader(fh) if any(r)]
                all_chunks.extend(_plain_text_chunks("\n".join(rows), path.name))

        self.chunks = all_chunks
        vecs = self.engine.embed_documents([c.text for c in all_chunks]) if all_chunks else []
        self.vectors = np.array(vecs, dtype=np.float32) if vecs else None
        return {
            "ingestion_latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            "chunks_indexed": len(self.chunks),
            "ingestion_api_requests": 0,
        }

    def _retrieve_top_k(self, query: str, k: int) -> list[BaselineChunk]:
        if not self.chunks or self.vectors is None:
            return []
        qv = np.array(self.engine.embed_query(query), dtype=np.float32)
        sims = self.vectors @ qv
        top_idx = np.argsort(-sims)[:k]
        return [self.chunks[int(i)] for i in top_idx]

    async def answer_question(self, query: str, *, top_k: int = 3) -> dict:
        t0 = time.perf_counter()
        hits = self._retrieve_top_k(query, top_k)
        ctx = "\n".join(f"[{h.chunk_id}] ({h.filename}): {h.text}" for h in hits)
        prompt = f"Question: {query}\n\nContext:\n{ctx}"
        resp = await self.router.generate_structured(
            prompt,
            BaselineQALLM,
            system_prompt=(
                "Answer using ONLY the provided context. If not supported, set insufficient_evidence=true. "
                "Cite chunk IDs in cited_chunk_ids."
            ),
            temperature=0.0,
            max_tokens=1024,
        )
        valid_ids = {h.chunk_id for h in hits}
        cited_files = [
            next(h.filename for h in hits if h.chunk_id == cid)
            for cid in resp.parsed.cited_chunk_ids
            if cid in valid_ids
        ]
        invalid_cits = sum(1 for cid in resp.parsed.cited_chunk_ids if cid not in valid_ids)
        return {
            "answer": resp.parsed.answer,
            "insufficient_evidence": resp.parsed.insufficient_evidence,
            "cited_files": sorted(set(cited_files)),
            "valid_citations": len(cited_files),
            "invalid_citations": invalid_cits,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            "api_requests": resp.attempts,
        }

    async def summarize(self, *, top_k: int = 4) -> dict:
        t0 = time.perf_counter()
        hits = self._retrieve_top_k(
            "Summarize all financial metrics, legal obligations, compliance deadlines, and contradictions.",
            top_k,
        )
        ctx = "\n".join(f"[{h.chunk_id}] ({h.filename}): {h.text}" for h in hits)
        resp = await self.router.generate_structured(
            f"Summarize the document collection from these top-{top_k} chunks:\n{ctx}",
            BaselineSummaryLLM,
            temperature=0.0,
            max_tokens=1024,
        )
        valid_ids = {h.chunk_id for h in hits}
        invalid_cits = sum(1 for cid in resp.parsed.cited_chunk_ids if cid not in valid_ids)
        return {
            "summary": resp.parsed.summary,
            "valid_citations": len(resp.parsed.cited_chunk_ids) - invalid_cits,
            "invalid_citations": invalid_cits,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 2),
            "api_requests": resp.attempts,
        }

