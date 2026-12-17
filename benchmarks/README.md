# Saransh Benchmarks

## 1. Saransh vs. Traditional RAG (`evaluate.py`)
Compares Traditional top-K vector RAG (`benchmarks/baseline_rag.py`) against Saransh (unified PDF/XLSX/CSV extraction, hybrid RRF search, evidence ledger, contradiction detection, and Map-Reduce summarization) on identical documents (`annual_report.pdf`, `financials.xlsx`, `audit_notes.csv`), identical embeddings (`BAAI/bge-small-en-v1.5`), and identical LLM routing (`gemini-3.5-flash-lite` / `openrouter/free`).

### Reproducible Execution
From the repository root:
```powershell
backend\.venv\Scripts\python.exe -m benchmarks.evaluate
```
Results are written to `benchmarks/results.json`.

## 2. Embedding Scalability Benchmark (`embedding_benchmark.py`)
```powershell
backend\.venv\Scripts\python.exe -u -m benchmarks.embedding_benchmark
```
Evaluates `BAAI/bge-small-en-v1.5` offline throughput on 100 and 1,000 400-token chunks with live progress and peak RAM tracking.

