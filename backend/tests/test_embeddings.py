import math
import threading
from uuid import uuid4

import numpy as np

from backend.schemas.document import StructuredBlock
from backend.services.retrieval.chunking import chunk_blocks
from backend.services.retrieval.embeddings import (
    EMBEDDING_DIMENSIONS,
    EmbeddingInputError,
    EmbeddingValidationError,
    _validate_vectors,
    get_embedding_engine,
)


def _cosine(a: list[float], b: list[float]) -> float:
    va = np.array(a, dtype=np.float32)
    vb = np.array(b, dtype=np.float32)
    return float(np.dot(va, vb) / (np.linalg.norm(va) * np.linalg.norm(vb)))


def test_singleton_and_thread_safety():
    instances = []

    def grab():
        instances.append(get_embedding_engine())

    threads = [threading.Thread(target=grab) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert len({id(inst) for inst in instances}) == 1
    engine = instances[0]
    assert engine.tokenizer.is_exact is True


def test_chunking_integration_batching_and_progress():
    engine = get_embedding_engine()
    doc_id = str(uuid4())
    blocks = [
        StructuredBlock(
            document_id=doc_id,
            filename="report.pdf",
            page=p,
            block_id=f"{doc_id}_p{p}_b0",
            type="text",
            content=f"Page {p}: Consolidated revenue for FY2024 grew 14% to INR 1,250 crore.",
            bbox=[50.0, 50.0, 500.0, 90.0],
            reading_order=0,
            extraction_method="pymupdf",
        )
        for p in range(1, 22)  # 21 pages -> 21 chunks
    ]
    chunks = chunk_blocks(blocks, target_tokens=400, overlap_tokens=50, tokenizer=engine.tokenizer)
    assert len(chunks) == 21
    assert all(c.token_count_is_exact for c in chunks)

    progress_events = []
    vecs = engine.embed_chunks(
        chunks,
        batch_size=8,
        progress_callback=lambda done, total: progress_events.append((done, total)),
    )
    assert len(vecs) == 21
    assert progress_events == [(8, 21), (16, 21), (21, 21)]
    for v in vecs:
        assert len(v) == EMBEDDING_DIMENSIONS
        assert all(math.isfinite(x) for x in v)
        assert abs(float(np.linalg.norm(v)) - 1.0) < 1e-3


def test_semantic_similarity():
    engine = get_embedding_engine()
    docs = [
        "Consolidated revenue for FY2024 reached INR 1,250 crore, up 14% year-over-year.",
        "Force majeure penalty waiver requires written notice within 15 business days.",
        "The cafeteria serves lunch between 12:30 PM and 2:00 PM on weekdays.",
    ]
    doc_vecs = engine.embed_documents(docs)
    q_vec = engine.embed_query("What was the FY2024 consolidated revenue?")

    sims = [_cosine(q_vec, dv) for dv in doc_vecs]
    assert sims[0] > sims[1] and sims[0] > sims[2], f"Unexpected similarities: {sims}"


def test_error_handling_truncation_and_validation():
    engine = get_embedding_engine()

    # Empty input rejected
    try:
        engine.embed_documents(["   "])
        raise AssertionError("Expected EmbeddingInputError for blank input")
    except EmbeddingInputError:
        pass

    # Oversized input (>510 tokens) rejected rather than silently truncated
    oversized = " ".join(["revenue"] * 520)
    try:
        engine.embed_documents([oversized])
        raise AssertionError("Expected EmbeddingInputError for oversized input")
    except EmbeddingInputError:
        pass

    # Vector validation rejects bad dimension, NaN, and unnormalized vectors
    try:
        _validate_vectors(np.ones((1, 10), dtype=np.float32))
        raise AssertionError("Expected EmbeddingValidationError for wrong dim")
    except EmbeddingValidationError:
        pass

    try:
        bad = np.zeros((1, EMBEDDING_DIMENSIONS), dtype=np.float32)
        bad[0, 0] = np.nan
        _validate_vectors(bad)
        raise AssertionError("Expected EmbeddingValidationError for NaN")
    except EmbeddingValidationError:
        pass

    try:
        _validate_vectors(np.ones((1, EMBEDDING_DIMENSIONS), dtype=np.float32))
        raise AssertionError("Expected EmbeddingValidationError for unnormalized vector")
    except EmbeddingValidationError:
        pass


if __name__ == "__main__":
    test_singleton_and_thread_safety()
    test_chunking_integration_batching_and_progress()
    test_semantic_similarity()
    test_error_handling_truncation_and_validation()
    print("ALL EMBEDDING ENGINE TESTS PASSED (offline BGE-small-en-v1.5, 384d)")

