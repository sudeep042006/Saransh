from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Callable

import numpy as np

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from fastembed import TextEmbedding
from tokenizers import Tokenizer as HFTokenizer

from backend.services.retrieval.chunking import DocumentChunk

EMBEDDING_MODEL_NAME = "BAAI/bge-small-en-v1.5"
EMBEDDING_DIMENSIONS = 384
MAX_MODEL_TOKENS = 512
SPECIAL_TOKENS_COUNT = 2  # [CLS] and [SEP]
MAX_CONTENT_TOKENS = MAX_MODEL_TOKENS - SPECIAL_TOKENS_COUNT
DEFAULT_BATCH_SIZE = 16
BGE_QUERY_INSTRUCTION = "Represent this sentence for searching relevant passages: "

_MODEL_LOCK = threading.Lock()
_ENGINE_SINGLETON: "EmbeddingEngine | None" = None


class EmbeddingInputError(ValueError):
    """Raised when an input text is empty or exceeds the model token limit."""


class EmbeddingValidationError(RuntimeError):
    """Raised when generated vectors fail dimension, finiteness, or norm checks."""


def resolve_cache_dir(cache_dir: str | Path | None = None) -> Path:
    """Resolve persistent FastEmbed cache directory portably across OS environments."""
    if cache_dir is not None:
        return Path(cache_dir).expanduser()
    env_path = os.getenv("FASTEMBED_CACHE_PATH", "").strip()
    if env_path:
        return Path(env_path).expanduser()
    xdg_cache = os.getenv("XDG_CACHE_HOME", "").strip()
    base_cache = Path(xdg_cache).expanduser() if xdg_cache else (Path.home() / ".cache")
    return base_cache / "saransh_fastembed"


class BGEWordPieceTokenizer:
    """BGE-small-en-v1.5 WordPiece tokenizer implementing the chunking Tokenizer protocol."""

    is_exact: bool = True

    def __init__(self, tokenizer_json_path: Path) -> None:
        self._tok = HFTokenizer.from_file(str(tokenizer_json_path))

    def tokenize(self, text: str) -> list[str]:
        return [str(tid) for tid in self._tok.encode(text, add_special_tokens=False).ids]

    def detokenize(self, tokens: list[str]) -> str:
        return self._tok.decode([int(t) for t in tokens], skip_special_tokens=True)

    def count_tokens(self, text: str) -> int:
        return len(self._tok.encode(text, add_special_tokens=False).ids)


def _find_cached_tokenizer(cache_dir: Path) -> Path | None:
    if not cache_dir.exists():
        return None
    matches = list(cache_dir.rglob("tokenizer.json"))
    return matches[0] if matches else None


def _validate_vectors(vecs: np.ndarray, expected_dim: int = EMBEDDING_DIMENSIONS) -> list[list[float]]:
    if vecs.ndim != 2 or vecs.shape[1] != expected_dim:
        raise EmbeddingValidationError(
            f"Expected shape (N, {expected_dim}), got {vecs.shape}."
        )
    if not np.all(np.isfinite(vecs)):
        raise EmbeddingValidationError("Embedding vectors contain non-finite (NaN/Inf) values.")
    norms = np.linalg.norm(vecs, axis=1)
    if not np.allclose(norms, 1.0, atol=1e-3):
        raise EmbeddingValidationError(
            f"Embedding vectors are not L2-normalized (norms min={norms.min():.4f}, max={norms.max():.4f})."
        )
    return vecs.astype(np.float32).tolist()


class EmbeddingEngine:
    """Lazy, thread-safe BAAI/bge-small-en-v1.5 ONNX CPU embedding engine."""

    def __init__(
        self,
        *,
        model_name: str = EMBEDDING_MODEL_NAME,
        cache_dir: str | Path | None = None,
        local_files_only: bool = True,
    ) -> None:
        self.model_name = model_name
        self.cache_dir = resolve_cache_dir(cache_dir)
        self.local_files_only = local_files_only
        self._init_lock = threading.Lock()
        self._embedder: TextEmbedding | None = None
        self._tokenizer: BGEWordPieceTokenizer | None = None

    def _ensure_loaded(self) -> tuple[TextEmbedding, BGEWordPieceTokenizer]:
        if self._embedder is not None and self._tokenizer is not None:
            return self._embedder, self._tokenizer

        with self._init_lock:
            if self._embedder is None:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
                self._embedder = TextEmbedding(
                    model_name=self.model_name,
                    cache_dir=str(self.cache_dir),
                    local_files_only=self.local_files_only,
                )
            if self._tokenizer is None:
                tok_path = _find_cached_tokenizer(self.cache_dir)
                if tok_path is None:
                    raise FileNotFoundError(
                        f"tokenizer.json not found in cache directory: {self.cache_dir}"
                    )
                self._tokenizer = BGEWordPieceTokenizer(tok_path)

        return self._embedder, self._tokenizer

    @property
    def tokenizer(self) -> BGEWordPieceTokenizer:
        _, tok = self._ensure_loaded()
        return tok

    def _validate_inputs(
        self,
        texts: list[str],
        tok: BGEWordPieceTokenizer,
        *,
        prefix: str = "",
    ) -> None:
        for idx, text in enumerate(texts):
            if not text or not text.strip():
                raise EmbeddingInputError(f"Input text at index {idx} is empty.")
            full_text = f"{prefix}{text}" if prefix else text
            total_with_special = len(
                tok._tok.encode(full_text, add_special_tokens=True).ids
            )
            if total_with_special > MAX_MODEL_TOKENS:
                raise EmbeddingInputError(
                    f"Input text at index {idx} has {total_with_special} tokens "
                    f"(including retrieval instruction and special tokens), exceeding "
                    f"the {MAX_MODEL_TOKENS}-token limit (truncation prevented)."
                )

    def embed_documents(
        self,
        texts: list[str],
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> list[list[float]]:
        """Embed document passages in batches with validation and optional progress callback."""
        if batch_size < 1:
            raise ValueError("batch_size must be >= 1.")
        if not texts:
            return []

        embedder, tok = self._ensure_loaded()
        self._validate_inputs(texts, tok)

        total = len(texts)
        all_vecs: list[np.ndarray] = []
        for start in range(0, total, batch_size):
            batch = texts[start : start + batch_size]
            batch_arr = np.vstack(list(embedder.passage_embed(batch)))
            all_vecs.append(batch_arr)
            if progress_callback is not None:
                progress_callback(min(total, start + len(batch)), total)

        return _validate_vectors(np.vstack(all_vecs))

    def embed_chunks(
        self,
        chunks: list[DocumentChunk],
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
        progress_callback: Callable[[int, int], None] | None = None,
    ) -> list[list[float]]:
        """Embed a list of DocumentChunk objects preserving order."""
        return self.embed_documents(
            [c.content for c in chunks],
            batch_size=batch_size,
            progress_callback=progress_callback,
        )

    def embed_query(self, query: str) -> list[float]:
        """Embed a single search query using BGE retrieval instructions."""
        return self.embed_queries([query])[0]

    def embed_queries(
        self,
        queries: list[str],
        *,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> list[list[float]]:
        """Embed search queries in batches using BGE retrieval instructions."""
        if batch_size < 1:
            raise ValueError("batch_size must be >= 1.")
        if not queries:
            return []

        embedder, tok = self._ensure_loaded()
        self._validate_inputs(queries, tok, prefix=BGE_QUERY_INSTRUCTION)

        all_vecs: list[np.ndarray] = []
        for start in range(0, len(queries), batch_size):
            batch = queries[start : start + batch_size]
            batch_arr = np.vstack(list(embedder.query_embed(batch)))
            all_vecs.append(batch_arr)

        return _validate_vectors(np.vstack(all_vecs))


def get_embedding_engine(
    *,
    cache_dir: str | Path | None = None,
    local_files_only: bool = True,
) -> EmbeddingEngine:
    """Return the single process-wide EmbeddingEngine instance (thread-safe)."""
    global _ENGINE_SINGLETON
    if _ENGINE_SINGLETON is not None:
        return _ENGINE_SINGLETON

    with _MODEL_LOCK:
        if _ENGINE_SINGLETON is None:
            _ENGINE_SINGLETON = EmbeddingEngine(
                cache_dir=cache_dir,
                local_files_only=local_files_only,
            )
    return _ENGINE_SINGLETON

