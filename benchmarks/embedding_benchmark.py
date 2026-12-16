"""Time-constrained realistic embedding benchmark for Saransh (BGE-small-en-v1.5).

Uses persistent offline FastEmbed ONNX cache, BGE-small's actual WordPiece
tokenizer with 400-token target chunks via backend.services.retrieval.chunking,
live tqdm progress with peak RAM & throughput, a 5-minute global time budget,
and retrieval evaluation (Recall@5, MRR@10).
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from uuid import uuid4

os.environ.setdefault("HF_HUB_DISABLE_XET", "1")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

import numpy as np
import psutil
from fastembed import TextEmbedding
from tokenizers import Tokenizer as HFTokenizer
from tqdm import tqdm

from backend.schemas.document import StructuredBlock
from backend.services.retrieval.chunking import chunk_blocks

MODEL_NAME = "BAAI/bge-small-en-v1.5"
PERSISTENT_CACHE_DIR = Path.home() / ".cache" / "saransh_fastembed"
SAMPLES_DIR = Path(__file__).resolve().parent.parent / "tests" / "samples"
MAX_BUDGET_SEC = 300.0
RUN_1000_THRESHOLD_SEC = 180.0
BATCH_SIZE = 16


class BGEWordPieceTokenizer:
    """Adapter around BGE-small-en-v1.5's actual HuggingFace WordPiece tokenizer."""

    is_exact: bool = True

    def __init__(self, tokenizer_json_path: Path) -> None:
        self._tok = HFTokenizer.from_file(str(tokenizer_json_path))

    def tokenize(self, text: str) -> list[str]:
        return [str(tid) for tid in self._tok.encode(text, add_special_tokens=False).ids]

    def detokenize(self, tokens: list[str]) -> str:
        return self._tok.decode([int(t) for t in tokens], skip_special_tokens=True)

    def count_tokens(self, text: str) -> int:
        return len(self._tok.encode(text, add_special_tokens=False).ids)


def _find_tokenizer_json(cache_dir: Path) -> Path:
    matches = list(cache_dir.rglob("tokenizer.json"))
    if not matches:
        raise FileNotFoundError(f"No cached tokenizer.json found under {cache_dir}")
    return matches[0]


def _peak_ram_mb() -> float:
    info = psutil.Process(os.getpid()).memory_info()
    peak = getattr(info, "peak_wset", info.rss)
    return round(peak / (1024 * 1024), 2)


# ---------------------------------------------------------------------------
# Representative Multi-Domain Source Blocks & Verified Queries
# ---------------------------------------------------------------------------
VERIFIED_PASSAGES: list[dict[str, str]] = [
    {
        "key": "fin_rev",
        "domain": "financial",
        "text": (
            "Consolidated revenue for FY2024 increased 14.0% year-over-year to INR 1,250 crore, "
            "supported by enterprise SaaS renewals across banking and manufacturing clients. "
            "Gross margin improved 120 basis points to 64.5% following infrastructure consolidation."
        ),
        "query": "What was consolidated revenue for FY2024 and its year-over-year growth?",
    },
    {
        "key": "fin_debt",
        "domain": "financial",
        "text": (
            "Long-term debt-to-equity ratio declined from 0.62x in FY2023 to 0.41x as of March 31, 2024 "
            "following early prepayment of INR 85 crore in senior secured notes. Interest coverage "
            "strengthened from 5.8x to 8.4x over the same reporting period."
        ),
        "query": "How much did the long-term debt-to-equity ratio decrease to by March 31, 2024?",
    },
    {
        "key": "fin_divest",
        "domain": "financial",
        "text": (
            "Segment B revenue excludes the subsidiary XYZ divestiture completed on October 15, 2023, "
            "as disclosed in Note 14 of the audited financial statements. Comparable continuing "
            "operations grew 11.2% on a constant-currency basis."
        ),
        "query": "Which subsidiary divestiture is excluded from Segment B revenue?",
    },
    {
        "key": "leg_cap",
        "domain": "legal",
        "text": (
            "Under Clause 9.3 of the Master Services Agreement, aggregate liquidated damages are capped "
            "at 10% of total contract value, except in cases of gross negligence, willful misconduct, "
            "or breach of intellectual property indemnification obligations."
        ),
        "query": "What is the cap on liquidated damages under Clause 9.3 and what are the exceptions?",
    },
    {
        "key": "leg_waiver",
        "domain": "legal",
        "text": (
            "Penalty waiver for force majeure delays applies strictly if written notice detailing the "
            "triggering event and mitigation plan is delivered to the counterparty within 15 business days."
        ),
        "query": "Within how many business days must written force majeure notice be delivered for penalty waiver?",
    },
    {
        "key": "leg_conf",
        "domain": "legal",
        "text": (
            "Confidentiality and non-disclosure obligations under Article 7 survive expiration or "
            "termination of this Agreement for a fixed period of five (5) years, except for trade secrets "
            "which remain protected indefinitely."
        ),
        "query": "How long do confidentiality obligations under Article 7 survive after termination?",
    },
    {
        "key": "aca_rrf",
        "domain": "academic",
        "text": (
            "Reciprocal Rank Fusion (RRF) merges dense semantic retrieval and sparse BM25 keyword rankings "
            "using the score formula 1 / (k + rank) with smoothing constant k=60, eliminating the need "
            "for cross-model score calibration."
        ),
        "query": "How does Reciprocal Rank Fusion combine dense vector and BM25 rankings?",
    },
    {
        "key": "aca_mapred",
        "domain": "academic",
        "text": (
            "Hierarchical Map-Reduce evidence extraction processes all document batches rather than only "
            "top-k retrieved chunks, preserving rare numerical exceptions, dates, and conditional clauses "
            "across 1,000-page collections."
        ),
        "query": "Why does hierarchical Map-Reduce preserve rare exceptions better than top-k retrieval?",
    },
    {
        "key": "aca_quant",
        "domain": "academic",
        "text": (
            "INT8 ONNX quantization of transformer embedding models reduces memory footprint by roughly 3x "
            "and accelerates CPU inference while retaining over 99% of FP32 retrieval accuracy."
        ),
        "query": "What are the memory and accuracy effects of INT8 ONNX quantization?",
    },
    {
        "key": "mul_hi",
        "domain": "multilingual",
        "text": (
            "सारांश प्रणाली वित्तीय वर्ष 2024 के लिए कुल राजस्व ₹1,250 करोड़ और मुख्य अपवादों को "
            "मूल पृष्ठ संदर्भ के साथ सटीकता से सुरक्षित रखती है।"
        ),
        "query": "वित्तीय वर्ष 2024 का कुल राजस्व और अपवाद संरक्षण कैसा है?",
    },
    {
        "key": "mul_fr",
        "domain": "multilingual",
        "text": (
            "Le rapport annuel indique une croissance du chiffre d'affaires de 14% avec une marge "
            "d'EBITDA de 21,2% au quatrième trimestre, hors charges exceptionnelles."
        ),
        "query": "Quelle est la marge d'EBITDA au quatrième trimestre selon le rapport annuel?",
    },
    {
        "key": "mul_de",
        "domain": "multilingual",
        "text": (
            "Die Vertragsstrafe entfällt nur, wenn die schriftliche Mitteilung über höhere Gewalt "
            "innerhalb von 15 Werktagen nach Eintritt des Ereignisses eingeht."
        ),
        "query": "Innerhalb wie vieler Werktage muss die Mitteilung über höhere Gewalt eingehen?",
    },
]

_FILLER_SENTENCES = [
    "Quarterly audit committee reviews verified internal controls over financial reporting across all operating subsidiaries.",
    "Compliance schedules require reconciliation of intercompany balances prior to statutory filing deadlines.",
    "Operating lease liabilities are discounted using the incremental borrowing rate applicable at lease commencement.",
    "Sensitivity analysis indicates a 50 basis point interest rate shift alters annual financing costs by INR 4.2 crore.",
    "Standard indemnification procedures mandate prompt written notification and cooperation during third-party claims.",
]


def _load_or_build_blocks(tokenizer: BGEWordPieceTokenizer, min_chunks: int = 1000) -> tuple[list[StructuredBlock], str]:
    pdf_files = sorted(SAMPLES_DIR.glob("*.pdf")) if SAMPLES_DIR.exists() else []
    if pdf_files:
        try:
            import fitz  # PyMuPDF

            blocks: list[StructuredBlock] = []
            for pdf_path in pdf_files:
                doc_id = str(uuid4())
                with fitz.open(pdf_path) as doc:
                    for page_idx, page in enumerate(doc, start=1):
                        text = page.get_text("text").strip()
                        if text:
                            blocks.append(
                                StructuredBlock(
                                    document_id=doc_id,
                                    filename=pdf_path.name,
                                    page=page_idx,
                                    block_id=f"{doc_id}_p{page_idx}_b0",
                                    type="text",
                                    content=text,
                                    bbox=[0.0, 0.0, float(page.rect.width), float(page.rect.height)],
                                    reading_order=0,
                                    extraction_method="pymupdf",
                                )
                            )
            if blocks:
                return blocks, f"tests/samples PDFs ({len(pdf_files)} files)"
        except ImportError:
            pass

    print(
        f"[WARN] No readable PDFs found in {SAMPLES_DIR}; falling back to realistic "
        "multi-domain StructuredBlock corpus for chunking.",
        flush=True,
    )
    doc_id = str(uuid4())
    blocks = []
    # Page 1..12: one verified passage per page (each padded with ~220 tokens so it forms its own ~300-400 tok chunk)
    for idx, item in enumerate(VERIFIED_PASSAGES, start=1):
        pad = " ".join(_FILLER_SENTENCES[i % len(_FILLER_SENTENCES)] for i in range(12))
        blocks.append(
            StructuredBlock(
                document_id=doc_id,
                filename="saransh_benchmark_corpus.pdf",
                page=idx,
                block_id=f"{doc_id}_p{idx}_b0",
                type="text",
                content=f"{item['text']} {pad}",
                bbox=[50.0, 50.0, 540.0, 720.0],
                reading_order=0,
                extraction_method="pymupdf",
            )
        )

    # Expand pages up to min_chunks * 1.05 (~400 tokens per page -> 1 chunk per page)
    page_num = len(VERIFIED_PASSAGES) + 1
    while len(blocks) < min_chunks + 20:
        body = " ".join(_FILLER_SENTENCES[(page_num + j) % len(_FILLER_SENTENCES)] for j in range(20))
        blocks.append(
            StructuredBlock(
                document_id=doc_id,
                filename="saransh_benchmark_corpus.pdf",
                page=page_num,
                block_id=f"{doc_id}_p{page_num}_b0",
                type="text",
                content=f"Section {page_num} Audit Note: {body}",
                bbox=[50.0, 50.0, 540.0, 720.0],
                reading_order=0,
                extraction_method="pymupdf",
            )
        )
        page_num += 1

    return blocks, "fallback_structured_blocks (tests/samples missing)"


def _embed_chunks_with_progress(
    embedder: TextEmbedding,
    texts: list[str],
    stage_label: str,
    global_start: float,
) -> dict:
    total = len(texts)
    vectors: list[np.ndarray] = []
    stage_start = time.perf_counter()
    budget_exceeded = False

    pbar = tqdm(
        total=total,
        desc=stage_label,
        unit="chunk",
        file=sys.stdout,
        dynamic_ncols=True,
        mininterval=0.2,
    )
    for start in range(0, total, BATCH_SIZE):
        if time.perf_counter() - global_start >= MAX_BUDGET_SEC:
            budget_exceeded = True
            break
        batch = texts[start : start + BATCH_SIZE]
        batch_vecs = np.vstack(list(embedder.passage_embed(batch)))
        vectors.append(batch_vecs)

        done = min(total, start + len(batch))
        elapsed = max(1e-6, time.perf_counter() - stage_start)
        rate = done / elapsed
        eta = (total - done) / max(1e-6, rate)
        ram = _peak_ram_mb()
        pbar.set_postfix(
            {
                "emb/s": f"{rate:.1f}",
                "eta_s": f"{eta:.1f}",
                "ram_mb": f"{ram:.1f}",
            }
        )
        pbar.update(len(batch))
        sys.stdout.flush()

    pbar.close()
    elapsed_total = round(time.perf_counter() - stage_start, 3)
    processed = sum(v.shape[0] for v in vectors)
    throughput = round(processed / max(1e-6, elapsed_total), 2)
    mat = np.vstack(vectors) if vectors else np.empty((0, 384), dtype=np.float32)

    return {
        "stage": stage_label,
        "processed_chunks": processed,
        "total_chunks": total,
        "elapsed_sec": elapsed_total,
        "embeddings_per_sec": throughput,
        "peak_ram_mb": _peak_ram_mb(),
        "budget_exceeded": budget_exceeded,
        "vectors": mat,
    }


def _evaluate_retrieval(
    embedder: TextEmbedding,
    passage_vecs: np.ndarray,
    chunk_texts: list[str],
) -> dict:
    queries = [item["query"] for item in VERIFIED_PASSAGES]
    q_vecs = np.vstack(list(embedder.query_embed(queries)))

    q_norm = q_vecs / np.maximum(np.linalg.norm(q_vecs, axis=1, keepdims=True), 1e-12)
    p_norm = passage_vecs / np.maximum(np.linalg.norm(passage_vecs, axis=1, keepdims=True), 1e-12)
    sims = q_norm @ p_norm.T

    recall_5 = 0
    mrr_10 = 0.0
    for i, item in enumerate(VERIFIED_PASSAGES):
        ranked = np.argsort(-sims[i])
        snippet = item["text"][:60]
        rank = None
        for r_pos, c_idx in enumerate(ranked[:10], start=1):
            if snippet in chunk_texts[int(c_idx)]:
                rank = r_pos
                break
        if rank is not None:
            if rank <= 5:
                recall_5 += 1
            mrr_10 += 1.0 / rank

    n = len(VERIFIED_PASSAGES)
    return {
        "queries_evaluated": n,
        "recall_at_5": round(recall_5 / n, 4),
        "mrr_at_10": round(mrr_10 / n, 4),
    }


def main() -> None:
    global_start = time.perf_counter()
    print("[Stage 1/5] Loading cached BGE-small-en-v1.5 model & tokenizer (offline)...", flush=True)
    tok_path = _find_tokenizer_json(PERSISTENT_CACHE_DIR)
    bge_tokenizer = BGEWordPieceTokenizer(tok_path)

    t_init = time.perf_counter()
    embedder = TextEmbedding(
        model_name=MODEL_NAME,
        cache_dir=str(PERSISTENT_CACHE_DIR),
        local_files_only=True,
    )
    _ = list(embedder.passage_embed(["warmup"]))
    init_sec = round(time.perf_counter() - t_init, 3)

    print("[Stage 2/5] Preparing 400-token chunks via chunk_blocks()...", flush=True)
    blocks, source_desc = _load_or_build_blocks(bge_tokenizer, min_chunks=1000)
    chunks = chunk_blocks(
        blocks,
        target_tokens=400,
        overlap_tokens=50,
        tokenizer=bge_tokenizer,
    )
    chunk_texts = [c.content for c in chunks]
    print(f"Prepared {len(chunk_texts)} chunks (source={source_desc}).", flush=True)

    print("[Stage 3/5] Running 100-chunk benchmark...", flush=True)
    res_100 = _embed_chunks_with_progress(
        embedder,
        chunk_texts[:100],
        "100-chunk benchmark",
        global_start,
    )
    tp_100 = res_100["embeddings_per_sec"]
    est_1000 = round(1000 / max(1e-6, tp_100), 2)
    est_5000 = round(5000 / max(1e-6, tp_100), 2)
    est_10000 = round(10000 / max(1e-6, tp_100), 2)
    print(
        f"100-chunk throughput={tp_100} emb/s | Estimated 1,000 chunks={est_1000}s",
        flush=True,
    )

    # Retrieval accuracy check on 100-chunk index (contains all 12 verified passages on pages 1..12)
    print("[Stage 4/5] Evaluating retrieval accuracy (12 verified queries)...", flush=True)
    retrieval = _evaluate_retrieval(embedder, res_100["vectors"], chunk_texts[:100])

    res_1000_summary = None
    if est_1000 < RUN_1000_THRESHOLD_SEC and (time.perf_counter() - global_start) < MAX_BUDGET_SEC:
        print(
            f"[Stage 5/5] Estimated 1,000-chunk time ({est_1000}s) < 180s; running 1,000-chunk benchmark...",
            flush=True,
        )
        res_1000 = _embed_chunks_with_progress(
            embedder,
            chunk_texts[:1000],
            "1000-chunk benchmark",
            global_start,
        )
        tp_1000 = res_1000["embeddings_per_sec"]
        est_1000 = round(1000 / max(1e-6, tp_1000), 2)
        est_5000 = round(5000 / max(1e-6, tp_1000), 2)
        est_10000 = round(10000 / max(1e-6, tp_1000), 2)
        res_1000_summary = {
            k: v for k, v in res_1000.items() if k != "vectors"
        }
    else:
        print(
            f"[Stage 5/5] Skipping 1,000-chunk benchmark (est={est_1000}s >= 180s or budget exceeded).",
            flush=True,
        )

    report = {
        "model": MODEL_NAME,
        "offline_cached": True,
        "source": source_desc,
        "model_init_warmup_sec": init_sec,
        "total_chunks_prepared": len(chunk_texts),
        "benchmark_100": {k: v for k, v in res_100.items() if k != "vectors"},
        "benchmark_1000": res_1000_summary,
        "skipped_5000": True,
        "retrieval_eval": retrieval,
        "estimates_sec": {
            "chunks_1000": est_1000,
            "chunks_5000": est_5000,
            "chunks_10000": est_10000,
        },
        "peak_ram_mb": _peak_ram_mb(),
        "total_benchmark_elapsed_sec": round(time.perf_counter() - global_start, 2),
    }
    print(json.dumps(report, indent=2), flush=True)


if __name__ == "__main__":
    main()
