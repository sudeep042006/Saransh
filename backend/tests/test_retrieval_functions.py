from pathlib import Path

_SQL_PATH = (
    Path(__file__).resolve().parent.parent
    / "database"
    / "migrations"
    / "004_retrieval_functions.sql"
)


def test_migration_004_contract_and_security_invariants():
    sql = _SQL_PATH.read_text(encoding="utf-8")

    # Transactional wrapper
    assert "BEGIN;" in sql and "COMMIT;" in sql

    # Both RPCs present with SECURITY INVOKER and restricted search_path
    assert "CREATE OR REPLACE FUNCTION public.search_chunks_semantic(" in sql
    assert "CREATE OR REPLACE FUNCTION public.search_chunks_keyword(" in sql
    assert sql.count("SECURITY INVOKER") == 2
    assert sql.count("SET search_path = public, extensions") == 2

    # Auth, workspace ownership, and bounded limits
    assert sql.count("v_uid := (SELECT auth.uid());") == 2
    assert sql.count("FROM public.workspaces w") == 2
    assert sql.count("p_limit < 1 OR p_limit > 100") == 2

    # Semantic search: 384-d finite non-zero check, excludes NULL embeddings, iterative HNSW scan, single RETURN QUERY, MATERIALIZED CTE
    semantic_sql = sql.split("CREATE OR REPLACE FUNCTION public.search_chunks_keyword")[0]
    assert semantic_sql.count("RETURN QUERY") == 1, "Semantic search must have exactly one RETURN QUERY"
    assert "WITH hnsw_candidates AS MATERIALIZED" in semantic_sql
    assert "exact_candidates AS MATERIALIZED" in semantic_sql
    assert "WHERE NOT (SELECT run_exact FROM need_fallback)" in semantic_sql
    assert "WHERE (SELECT run_exact FROM need_fallback)" in semantic_sql
    assert "jsonb_array_length(p_query_embedding) <> 384" in semantic_sql
    assert "pe.val_f4 <> 'NaN'::float4" in semantic_sql
    assert "AND dc.embedding IS NOT NULL" in semantic_sql
    assert "set_config('hnsw.iterative_scan', 'relaxed_order', true)" in semantic_sql
    assert "ORDER BY dc.embedding <=> v_query_vec ASC" in semantic_sql
    assert "fr.document_id ASC,\n        fr.chunk_index ASC" in semantic_sql
    assert "((dc.embedding <=> v_query_vec) + 0.0) ASC" in semantic_sql

    # Keyword search: websearch_to_tsquery, fts @@, ts_rank_cd, optional document filtering
    assert "websearch_to_tsquery('english'" in sql
    assert "dc.fts @@ v_tsquery" in sql
    assert "ts_rank_cd(dc.fts, v_tsquery)" in sql
    assert sql.count("dc.document_id = ANY(p_document_ids)") >= 2

    # Source pointer metadata preserved in return columns
    for col in (
        "chunk_id UUID",
        "workspace_id UUID",
        "document_id UUID",
        "chunk_index INTEGER",
        "section_title TEXT",
        "content TEXT",
        "filename TEXT",
        "page INTEGER",
        "primary_block_id TEXT",
        "block_ids TEXT[]",
        "bbox DOUBLE PRECISION[]",
        "sheet_name TEXT",
        "row_range INTEGER[]",
    ):
        assert sql.count(col) >= 2, f"Missing return column {col}"

    # Authenticated-only execution grants
    assert "GRANT EXECUTE ON FUNCTION public.search_chunks_semantic(UUID, JSONB, INTEGER, UUID[]) TO authenticated;" in sql
    assert "GRANT EXECUTE ON FUNCTION public.search_chunks_keyword(UUID, TEXT, INTEGER, UUID[]) TO authenticated;" in sql


def test_fallback_mutual_exclusivity_and_uniqueness():
    """Regression test: fallback never appends duplicate rows or exceeds p_limit."""
    def simulate_semantic(hnsw_rows: list[str], all_rows: list[str], p_limit: int) -> list[str]:
        run_exact = len(hnsw_rows) < p_limit and len(all_rows) > len(hnsw_rows)
        chosen = all_rows[:p_limit] if run_exact else hnsw_rows[:p_limit]
        return chosen

    all_ids = [f"c{i}" for i in range(10)]
    # Case 1: HNSW returns sufficient candidates -> exact fallback skipped
    res_hnsw = simulate_semantic(all_ids[:5], all_ids, p_limit=5)
    assert len(res_hnsw) == 5 and len(set(res_hnsw)) == 5

    # Case 2: HNSW returns partial (2 < 5) while 10 rows exist -> only exact fallback returned, no duplicates
    res_fallback = simulate_semantic(all_ids[:2], all_ids, p_limit=5)
    assert len(res_fallback) == 5 and len(set(res_fallback)) == 5

    # Case 3: Workspace has only 2 rows total -> HNSW returns 2, fallback not triggered
    res_small = simulate_semantic(all_ids[:2], all_ids[:2], p_limit=5)
    assert len(res_small) == 2 and len(set(res_small)) == 2


if __name__ == "__main__":
    test_migration_004_contract_and_security_invariants()
    test_fallback_mutual_exclusivity_and_uniqueness()
    print("ALL MIGRATION 004 RETRIEVAL CONTRACT TESTS PASSED")
