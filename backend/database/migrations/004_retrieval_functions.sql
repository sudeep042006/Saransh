-- Saransh Database Retrieval Functions Migration (Migration 004)
-- Target: Supabase PostgreSQL with pgvector 0.8.2 enabled.
-- Depends on: 001_initial_schema.sql, 002_vector_embeddings.sql.
-- Note: Transactional migration. Review and execute manually in Supabase SQL Editor.

BEGIN;

-- ============================================================================
-- 1. SEMANTIC SEARCH RPC (pgvector cosine distance via HNSW partial index)
-- ============================================================================
CREATE OR REPLACE FUNCTION public.search_chunks_semantic(
    p_workspace_id UUID,
    p_query_embedding JSONB,
    p_limit INTEGER DEFAULT 20,
    p_document_ids UUID[] DEFAULT NULL
)
RETURNS TABLE (
    chunk_id UUID,
    workspace_id UUID,
    document_id UUID,
    chunk_index INTEGER,
    section_title TEXT,
    content TEXT,
    filename TEXT,
    page INTEGER,
    primary_block_id TEXT,
    block_ids TEXT[],
    bbox DOUBLE PRECISION[],
    sheet_name TEXT,
    row_range INTEGER[],
    similarity_score DOUBLE PRECISION
)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
    v_uid UUID;
    v_query_vec VECTOR(384);
BEGIN
    -- 1. Verify authenticated caller
    v_uid := (SELECT auth.uid());
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    -- 2. Verify workspace ownership (alongside RLS)
    IF NOT EXISTS (
        SELECT 1
        FROM public.workspaces w
        WHERE w.id = p_workspace_id
          AND w.user_id = v_uid
    ) THEN
        RAISE EXCEPTION 'Workspace not found or access denied.' USING ERRCODE = '42501';
    END IF;

    -- 3. Enforce bounded result limit
    IF p_limit IS NULL OR p_limit < 1 OR p_limit > 100 THEN
        RAISE EXCEPTION 'p_limit must be between 1 and 100 (got %).', p_limit
            USING ERRCODE = '22023';
    END IF;

    -- 4. Validate 384-d finite non-zero query vector
    IF p_query_embedding IS NULL
       OR jsonb_typeof(p_query_embedding) <> 'array'
       OR jsonb_array_length(p_query_embedding) <> 384 THEN
        RAISE EXCEPTION 'p_query_embedding must be a 384-element numeric JSON array.'
            USING ERRCODE = '22023';
    END IF;

    SELECT array_agg(pe.val_f4 ORDER BY pe.elem_ord)::vector(384)
    INTO v_query_vec
    FROM (
        SELECT
            elem.elem_ord,
            (elem.val_json #>> '{}')::float4 AS val_f4
        FROM jsonb_array_elements(p_query_embedding) WITH ORDINALITY AS elem(val_json, elem_ord)
        WHERE jsonb_typeof(elem.val_json) = 'number'
    ) pe
    WHERE pe.val_f4 <> 'NaN'::float4
      AND pe.val_f4 <> 'Infinity'::float4
      AND pe.val_f4 <> '-Infinity'::float4
    HAVING COUNT(*) = 384
       AND SUM((pe.val_f4::double precision) * (pe.val_f4::double precision)) > 0.0;

    IF v_query_vec IS NULL THEN
        RAISE EXCEPTION 'p_query_embedding failed 384-d finite non-zero float32 validation.'
            USING ERRCODE = '22023';
    END IF;

    -- 5. Enable pgvector 0.8.2 iterative HNSW scan for filtered workspace/document queries
    PERFORM set_config('hnsw.iterative_scan', 'relaxed_order', true);
    PERFORM set_config('hnsw.max_scan_tuples', '20000', true);

    -- 6. Materialize HNSW candidates first; return either HNSW results or exact fallback (never both)
    RETURN QUERY
    WITH hnsw_candidates AS MATERIALIZED (
        SELECT
            dc.id AS chunk_id,
            dc.workspace_id,
            dc.document_id,
            dc.chunk_index,
            dc.section_title,
            dc.content,
            dc.filename,
            dc.page,
            dc.primary_block_id,
            dc.block_ids,
            dc.bbox,
            dc.sheet_name,
            dc.row_range,
            (dc.embedding <=> v_query_vec)::double precision AS distance
        FROM public.document_chunks AS dc
        WHERE dc.workspace_id = p_workspace_id
          AND dc.embedding IS NOT NULL
          AND (
              p_document_ids IS NULL
              OR cardinality(p_document_ids) = 0
              OR dc.document_id = ANY(p_document_ids)
          )
        ORDER BY dc.embedding <=> v_query_vec ASC
        LIMIT LEAST(p_limit * 2, 200)
    ),
    hnsw_stats AS (
        SELECT COUNT(*)::integer AS cnt FROM hnsw_candidates
    ),
    need_fallback AS (
        SELECT (
            (SELECT cnt FROM hnsw_stats) < p_limit
            AND EXISTS (
                SELECT 1
                FROM public.document_chunks AS dc
                WHERE dc.workspace_id = p_workspace_id
                  AND dc.embedding IS NOT NULL
                  AND (
                      p_document_ids IS NULL
                      OR cardinality(p_document_ids) = 0
                      OR dc.document_id = ANY(p_document_ids)
                  )
                OFFSET (SELECT cnt FROM hnsw_stats)
                LIMIT 1
            )
        ) AS run_exact
    ),
    exact_candidates AS MATERIALIZED (
        SELECT
            dc.id AS chunk_id,
            dc.workspace_id,
            dc.document_id,
            dc.chunk_index,
            dc.section_title,
            dc.content,
            dc.filename,
            dc.page,
            dc.primary_block_id,
            dc.block_ids,
            dc.bbox,
            dc.sheet_name,
            dc.row_range,
            ((dc.embedding <=> v_query_vec) + 0.0)::double precision AS distance
        FROM public.document_chunks AS dc
        WHERE (SELECT run_exact FROM need_fallback)
          AND dc.workspace_id = p_workspace_id
          AND dc.embedding IS NOT NULL
          AND (
              p_document_ids IS NULL
              OR cardinality(p_document_ids) = 0
              OR dc.document_id = ANY(p_document_ids)
          )
        ORDER BY
            ((dc.embedding <=> v_query_vec) + 0.0) ASC,
            dc.document_id ASC,
            dc.chunk_index ASC
        LIMIT p_limit
    ),
    final_results AS (
        SELECT * FROM hnsw_candidates
        WHERE NOT (SELECT run_exact FROM need_fallback)
        UNION ALL
        SELECT * FROM exact_candidates
        WHERE (SELECT run_exact FROM need_fallback)
    )
    SELECT
        fr.chunk_id,
        fr.workspace_id,
        fr.document_id,
        fr.chunk_index,
        fr.section_title,
        fr.content,
        fr.filename,
        fr.page,
        fr.primary_block_id,
        fr.block_ids,
        fr.bbox,
        fr.sheet_name,
        fr.row_range,
        (1.0 - fr.distance)::double precision AS similarity_score
    FROM final_results AS fr
    ORDER BY
        fr.distance ASC,
        fr.document_id ASC,
        fr.chunk_index ASC
    LIMIT p_limit;
END;
$$;

REVOKE ALL ON FUNCTION public.search_chunks_semantic(UUID, JSONB, INTEGER, UUID[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.search_chunks_semantic(UUID, JSONB, INTEGER, UUID[]) TO authenticated;

-- ============================================================================
-- 2. KEYWORD SEARCH RPC (PostgreSQL FTS via GIN index)
-- ============================================================================
CREATE OR REPLACE FUNCTION public.search_chunks_keyword(
    p_workspace_id UUID,
    p_query_text TEXT,
    p_limit INTEGER DEFAULT 20,
    p_document_ids UUID[] DEFAULT NULL
)
RETURNS TABLE (
    chunk_id UUID,
    workspace_id UUID,
    document_id UUID,
    chunk_index INTEGER,
    section_title TEXT,
    content TEXT,
    filename TEXT,
    page INTEGER,
    primary_block_id TEXT,
    block_ids TEXT[],
    bbox DOUBLE PRECISION[],
    sheet_name TEXT,
    row_range INTEGER[],
    keyword_score DOUBLE PRECISION
)
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
    v_uid UUID;
    v_tsquery TSQUERY;
BEGIN
    -- 1. Verify authenticated caller
    v_uid := (SELECT auth.uid());
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    -- 2. Verify workspace ownership (alongside RLS)
    IF NOT EXISTS (
        SELECT 1
        FROM public.workspaces w
        WHERE w.id = p_workspace_id
          AND w.user_id = v_uid
    ) THEN
        RAISE EXCEPTION 'Workspace not found or access denied.' USING ERRCODE = '42501';
    END IF;

    -- 3. Enforce bounded result limit & non-empty query text
    IF p_limit IS NULL OR p_limit < 1 OR p_limit > 100 THEN
        RAISE EXCEPTION 'p_limit must be between 1 and 100 (got %).', p_limit
            USING ERRCODE = '22023';
    END IF;

    IF p_query_text IS NULL OR length(trim(p_query_text)) = 0 THEN
        RAISE EXCEPTION 'p_query_text must not be empty.' USING ERRCODE = '22023';
    END IF;

    v_tsquery := websearch_to_tsquery('english', trim(p_query_text));
    IF v_tsquery = ''::tsquery THEN
        RETURN;
    END IF;

    -- 4. Execute FTS query using GIN index idx_document_chunks_fts
    RETURN QUERY
    SELECT
        dc.id AS chunk_id,
        dc.workspace_id,
        dc.document_id,
        dc.chunk_index,
        dc.section_title,
        dc.content,
        dc.filename,
        dc.page,
        dc.primary_block_id,
        dc.block_ids,
        dc.bbox,
        dc.sheet_name,
        dc.row_range,
        ts_rank_cd(dc.fts, v_tsquery)::double precision AS keyword_score
    FROM public.document_chunks AS dc
    WHERE dc.workspace_id = p_workspace_id
      AND dc.fts @@ v_tsquery
      AND (
          p_document_ids IS NULL
          OR cardinality(p_document_ids) = 0
          OR dc.document_id = ANY(p_document_ids)
      )
    ORDER BY
        keyword_score DESC,
        dc.document_id ASC,
        dc.chunk_index ASC
    LIMIT p_limit;
END;
$$;

REVOKE ALL ON FUNCTION public.search_chunks_keyword(UUID, TEXT, INTEGER, UUID[]) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.search_chunks_keyword(UUID, TEXT, INTEGER, UUID[]) TO authenticated;

COMMIT;

