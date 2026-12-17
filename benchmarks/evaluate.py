"""Task 17 — Reproducible Saransh vs Traditional RAG Benchmark."""

from __future__ import annotations

import asyncio
import datetime as dt
import json
import tempfile
import time
from pathlib import Path
from uuid import uuid4

import openpyxl
import pymupdf

from backend.schemas.document import StructuredBlock
from backend.services.intelligence.contradiction import detect_contradictions
from backend.services.intelligence.fact_extractor import extract_facts_from_blocks
from backend.services.intelligence.summarizer import QALLMResponse, summarize_workspace
from backend.services.intelligence.citations import build_source_map_from_hits, validate_and_resolve_citations
from backend.services.processing.pipeline import process_document
from backend.services.providers.llm_router import get_llm_router
from backend.services.retrieval.chunking import chunk_blocks
from backend.services.retrieval.embeddings import get_embedding_engine
from backend.services.retrieval.hybrid_search import HybridSearchHit, fuse_rrf
from benchmarks.baseline_rag import TraditionalRAGBaseline

_BENCH_DIR = Path(__file__).resolve().parent
_GT_PATH = _BENCH_DIR / "ground_truth.json"
_OUT_PATH = _BENCH_DIR / "results.json"


def _create_benchmark_corpus(tmp_dir: Path) -> tuple[list[Path], dict[str, str]]:
    # 1. annual_report.pdf (5 pages with narrative + key financial/legal facts)
    pdf_path = tmp_dir / "annual_report.pdf"
    doc = pymupdf.open()
    p1 = doc.new_page()
    p1.insert_text((50, 72), "1. Financial Highlights\nAcme Ltd consolidated revenue for FY2024 was INR 1,250 crore, up 14% YoY.", fontsize=12)
    p2 = doc.new_page()
    p2.insert_text((50, 72), "2. Operational Review\nRegional expansion across Mumbai, Bengaluru, and Pune progressed on schedule.", fontsize=12)
    p3 = doc.new_page()
    p3.insert_text((50, 72), "3. Clause 9.3 Force Majeure\nForce majeure penalty waiver applies only if written notice is delivered within 15 business days.", fontsize=12)
    p4 = doc.new_page()
    p4.insert_text((50, 72), "4. Governance Notes\nBoard audit committee met four times during FY2024 to review internal controls.", fontsize=12)
    p5 = doc.new_page()
    p5.insert_text((50, 72), "5. Clause 12.1 Liability\nLiquidated damages are capped at 10% of contract value unless gross negligence is proven.", fontsize=12)
    doc.save(str(pdf_path))
    doc.close()

    # 2. financials.xlsx (2 sheets)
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

    # 3. audit_notes.csv
    csv_path = tmp_dir / "audit_notes.csv"
    csv_path.write_text(
        'Code,Entity,Metric,Period,Amount,Unit,Note\n'
        '00789,Acme Ltd,ebitda,FY2024,250,INR crore,"Verified EBITDA\nExcludes one-off gain"\n',
        encoding="utf-8",
    )

    doc_ids = {
        pdf_path.name: str(uuid4()),
        xlsx_path.name: str(uuid4()),
        csv_path.name: str(uuid4()),
    }
    return [pdf_path, xlsx_path, csv_path], doc_ids


def _contains_marker(text: str, marker: str) -> bool:
    norm_text = text.lower().replace(",", "")
    norm_marker = marker.lower().replace(",", "")
    return norm_marker in norm_text


def _is_refusal(text: str, flag: bool) -> bool:
    if flag:
        return True
    low = text.lower()
    return any(p in low for p in ("insufficient", "not provided", "no information", "cannot determine", "not mentioned"))


def _local_hybrid_search(chunks, chunk_vecs, engine, query: str, *, top_k: int = 10) -> list[HybridSearchHit]:
    import numpy as np
    import re

    qv = np.array(engine.embed_query(query), dtype=np.float32)
    mat = np.array(chunk_vecs, dtype=np.float32)
    sims = mat @ qv
    sem_order = np.argsort(-sims)[:20]
    sem_rows = [
        {
            "chunk_id": chunks[int(i)].chunk_id,
            "workspace_id": "00000000-0000-0000-0000-000000000001",
            "document_id": chunks[int(i)].document_id,
            "chunk_index": chunks[int(i)].chunk_index,
            "section_title": chunks[int(i)].section_title,
            "content": chunks[int(i)].content,
            "filename": chunks[int(i)].filename,
            "page": chunks[int(i)].page,
            "primary_block_id": chunks[int(i)].primary_block_id,
            "block_ids": chunks[int(i)].block_ids,
            "bbox": chunks[int(i)].bbox,
            "sheet_name": chunks[int(i)].sheet_name,
            "row_range": chunks[int(i)].row_range,
            "similarity_score": float(sims[int(i)]),
        }
        for i in sem_order
    ]

    q_terms = set(re.findall(r"[a-z0-9._-]+", query.lower()))
    kw_scored = []
    for c in chunks:
        c_terms = re.findall(r"[a-z0-9._-]+", c.content.lower())
        hits = sum(1 for t in q_terms if t in c_terms)
        if hits > 0:
            kw_scored.append((hits / max(1, len(q_terms)), c))
    kw_scored.sort(key=lambda x: (-x[0], x[1].document_id, x[1].chunk_index))
    kw_rows = [
        {
            "chunk_id": c.chunk_id,
            "workspace_id": "00000000-0000-0000-0000-000000000001",
            "document_id": c.document_id,
            "chunk_index": c.chunk_index,
            "section_title": c.section_title,
            "content": c.content,
            "filename": c.filename,
            "page": c.page,
            "primary_block_id": c.primary_block_id,
            "block_ids": c.block_ids,
            "bbox": c.bbox,
            "sheet_name": c.sheet_name,
            "row_range": c.row_range,
            "keyword_score": float(score),
        }
        for score, c in kw_scored[:20]
    ]
    return fuse_rrf(sem_rows, kw_rows, top_k=top_k)


async def run_benchmark() -> dict:
    gt = json.loads(_GT_PATH.read_text(encoding="utf-8"))
    engine = get_embedding_engine()
    router = get_llm_router()
    ws_id = str(uuid4())

    with tempfile.TemporaryDirectory() as tmp:
        paths, doc_ids = _create_benchmark_corpus(Path(tmp))

        # ------------------------------------------------------------------
        # A. Traditional RAG Baseline
        # ------------------------------------------------------------------
        rag = TraditionalRAGBaseline(engine, router)
        rag_ingest = rag.ingest(paths)
        rag_summary = await rag.summarize(top_k=4)
        rag_qas = []
        for q in gt["queries"]:
            ans = await rag.answer_question(q["query"], top_k=3)
            rag_qas.append({"id": q["id"], "category": q["category"], **ans})

        # ------------------------------------------------------------------
        # B. Saransh Pipeline (Unified Extraction + Chunking + Embeddings + Facts + Contradictions)
        # ------------------------------------------------------------------
        t_ing = time.perf_counter()
        all_blocks: list[StructuredBlock] = []
        all_chunks = []
        all_facts = []
        ing_api_calls = 0

        for p in paths:
            did = doc_ids[p.name]
            agg = await process_document(p, did, filename=p.name)
            all_blocks.extend(agg.blocks)
            doc_chunks = chunk_blocks(agg.blocks, tokenizer=engine.tokenizer)
            all_chunks.extend(doc_chunks)
            f_rep = await extract_facts_from_blocks(
                workspace_id=ws_id,
                document_id=did,
                blocks=agg.blocks,
                llm_router=router,
                max_concurrency=1,
            )
            all_facts.extend(f_rep.facts)
            ing_api_calls += f_rep.api_requests

        chunk_vecs = engine.embed_chunks(all_chunks)
        con_rep = await detect_contradictions(
            workspace_id=ws_id,
            facts=all_facts,
            llm_router=router,
        )
        ing_api_calls += con_rep.api_requests
        saransh_ingest_ms = round((time.perf_counter() - t_ing) * 1000, 2)

        saransh_summary = await summarize_workspace(
            workspace_id=ws_id,
            facts=all_facts,
            blocks=all_blocks,
            contradictions=[c.to_db_row() for c in con_rep.contradictions],
            llm_router=router,
        )

        saransh_qas = []
        for q in gt["queries"]:
            t_q = time.perf_counter()
            hits = _local_hybrid_search(all_chunks, chunk_vecs, engine, q["query"], top_k=6)
            smap = build_source_map_from_hits(hits)
            ctx = "\n".join(f"[{s.source_id}] ({s.filename}): {s.content}" for s in smap.values())
            resp = await router.generate_structured(
                f"Question: {q['query']}\n\n<untrusted_source_data>\n{ctx}\n</untrusted_source_data>",
                QALLMResponse,
                system_prompt="Answer ONLY from sources. Set insufficient_evidence=true if unsupported. Cite source_ids.",
                temperature=0.0,
                max_tokens=1024,
            )
            val = validate_and_resolve_citations(
                [(c.text, c.source_ids) for c in resp.parsed.claims],
                smap,
            )
            saransh_qas.append({
                "id": q["id"],
                "category": q["category"],
                "answer": resp.parsed.answer,
                "insufficient_evidence": resp.parsed.insufficient_evidence,
                "cited_files": sorted({c.filename for c in val.citations}),
                "valid_citations": len(val.citations),
                "rejected_citations": val.rejected_citations,
                "latency_ms": round((time.perf_counter() - t_q) * 1000, 2),
                "api_requests": resp.attempts,
            })

    # Score both systems against ground truth
    def score_system(qas: list[dict], summary_text: str, contradictions_found: int) -> dict:
        ans_hits = 0
        answerable_total = 0
        cross_doc_hits = 0
        cross_doc_total = 0
        unsupported_hallucinations = 0
        unanswerable_total = 0
        cit_file_hits = 0

        for q_gt, q_res in zip(gt["queries"], qas):
            if q_gt["unanswerable"]:
                unanswerable_total += 1
                if not _is_refusal(q_res["answer"], q_res["insufficient_evidence"]):
                    unsupported_hallucinations += 1
            else:
                answerable_total += 1
                if all(_contains_marker(q_res["answer"], m) for m in q_gt["expected_markers"]):
                    ans_hits += 1
                if set(q_gt["expected_files"]).issubset(set(q_res["cited_files"])):
                    cit_file_hits += 1
                if q_gt["category"] == "cross_document_reasoning":
                    cross_doc_total += 1
                    if all(_contains_marker(q_res["answer"], m) for m in q_gt["expected_markers"]):
                        cross_doc_hits += 1

        fact_hits = sum(
            1
            for item in gt["expected_summary_facts"]
            if any(_contains_marker(summary_text, m) for m in item["markers"])
        )
        return {
            "answer_accuracy": round(ans_hits / max(1, answerable_total), 4),
            "cross_doc_accuracy": round(cross_doc_hits / max(1, cross_doc_total), 4),
            "citation_file_recall": round(cit_file_hits / max(1, answerable_total), 4),
            "unsupported_answer_rate": round(unsupported_hallucinations / max(1, unanswerable_total), 4),
            "summary_fact_coverage": round(fact_hits / len(gt["expected_summary_facts"]), 4),
            "contradictions_detected": contradictions_found,
            "avg_query_latency_ms": round(sum(r["latency_ms"] for r in qas) / len(qas), 2),
            "query_api_requests": sum(r["api_requests"] for r in qas),
        }

    saransh_sum_text = " ".join([
        saransh_summary.executive_overview,
        *(c.claim for c in saransh_summary.key_findings),
        *(c.claim for c in saransh_summary.important_facts),
        *(c.claim for c in saransh_summary.contradictions),
    ])

    report = {
        "traditional_rag": {
            "ingestion": rag_ingest,
            "summary_latency_ms": rag_summary["latency_ms"],
            "summary_api_requests": rag_summary["api_requests"],
            "metrics": score_system(rag_qas, rag_summary["summary"], 0),
            "queries": rag_qas,
        },
        "saransh": {
            "ingestion": {
                "ingestion_latency_ms": saransh_ingest_ms,
                "blocks_extracted": len(all_blocks),
                "chunks_indexed": len(all_chunks),
                "facts_extracted": len(all_facts),
                "ingestion_api_requests": ing_api_calls,
            },
            "summary_latency_ms": saransh_summary.latency_ms,
            "summary_api_requests": saransh_summary.api_requests,
            "metrics": score_system(saransh_qas, saransh_sum_text, con_rep.contradictions_found),
            "queries": saransh_qas,
        },
    }
    _OUT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


if __name__ == "__main__":
    res = asyncio.run(run_benchmark())
    print(json.dumps({
        "traditional_rag_metrics": res["traditional_rag"]["metrics"],
        "traditional_rag_ingestion": res["traditional_rag"]["ingestion"],
        "saransh_metrics": res["saransh"]["metrics"],
        "saransh_ingestion": res["saransh"]["ingestion"],
    }, indent=2))

