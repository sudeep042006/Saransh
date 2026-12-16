-- Saransh Bulk Vector Persistence RPC Migration (Migration 003)
-- Target: Supabase PostgreSQL with pgvector 0.8.2 enabled.
-- Note: Transactional migration. Review and execute manually in Supabase SQL Editor.

BEGIN;

CREATE OR REPLACE FUNCTION public.bulk_update_chunk_embeddings(
    p_workspace_id UUID,
    p_document_id UUID,
    p_chunk_ids UUID[],
    p_embeddings JSONB
)
RETURNS INTEGER
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = public, extensions
AS $$
DECLARE
    v_uid UUID;
    v_expected_count INTEGER;
    v_distinct_count INTEGER;
    v_updated_count INTEGER;
BEGIN
    -- 1. Verify authenticated caller
    v_uid := (SELECT auth.uid());
    IF v_uid IS NULL THEN
        RAISE EXCEPTION 'Authentication required.' USING ERRCODE = '42501';
    END IF;

    -- 2. Verify workspace & document ownership (alongside RLS on workspaces, documents, document_chunks)
    IF NOT EXISTS (
        SELECT 1
        FROM public.workspaces w
        JOIN public.documents d ON d.workspace_id = w.id
        WHERE w.id = p_workspace_id
          AND w.user_id = v_uid
          AND d.id = p_document_id
    ) THEN
        RAISE EXCEPTION 'Workspace or document not found or access denied.' USING ERRCODE = '42501';
    END IF;

    -- 3. Validate batch structure and enforce max RPC batch size of 200
    IF p_chunk_ids IS NULL OR array_length(p_chunk_ids, 1) IS NULL THEN
        RETURN 0;
    END IF;

    v_expected_count := array_length(p_chunk_ids, 1);

    IF v_expected_count > 200 THEN
        RAISE EXCEPTION 'Batch size % exceeds maximum allowed RPC batch size of 200.', v_expected_count
            USING ERRCODE = '22023';
    END IF;

    IF p_embeddings IS NULL
       OR jsonb_typeof(p_embeddings) <> 'array'
       OR jsonb_array_length(p_embeddings) <> v_expected_count THEN
        RAISE EXCEPTION 'p_embeddings must be a JSON array matching p_chunk_ids length (%).', v_expected_count
            USING ERRCODE = '22023';
    END IF;

    -- 4. Reject duplicate chunk_ids in batch
    SELECT COUNT(DISTINCT cid) INTO v_distinct_count
    FROM unnest(p_chunk_ids) AS cid;

    IF v_distinct_count <> v_expected_count THEN
        RAISE EXCEPTION 'Duplicate chunk_ids detected in batch.' USING ERRCODE = '22023';
    END IF;

    -- 5. Single set-based CTE: validate numeric non-null elements, PostgreSQL NaN/Infinity,
    --    384 dimensions, and non-zero float32 vector norm, then update atomically.
    WITH input_rows AS (
        SELECT
            ids.chunk_id,
            vecs.vec_json
        FROM unnest(p_chunk_ids) WITH ORDINALITY AS ids(chunk_id, ord)
        JOIN jsonb_array_elements(p_embeddings) WITH ORDINALITY AS vecs(vec_json, ord)
          ON ids.ord = vecs.ord
        WHERE jsonb_typeof(vecs.vec_json) = 'array'
          AND jsonb_array_length(vecs.vec_json) = 384
    ),
    parsed_elements AS (
        SELECT
            ir.chunk_id,
            elem.elem_ord,
            (elem.val_json #>> '{}')::float4 AS val_f4
        FROM input_rows ir
        CROSS JOIN LATERAL jsonb_array_elements(ir.vec_json) WITH ORDINALITY AS elem(val_json, elem_ord)
        WHERE jsonb_typeof(elem.val_json) = 'number'
    ),
    validated_vectors AS (
        SELECT
            pe.chunk_id,
            array_agg(pe.val_f4 ORDER BY pe.elem_ord)::vector(384) AS embedding
        FROM parsed_elements pe
        WHERE pe.val_f4 <> 'NaN'::float4
          AND pe.val_f4 <> 'Infinity'::float4
          AND pe.val_f4 <> '-Infinity'::float4
        GROUP BY pe.chunk_id
        HAVING COUNT(*) = 384
           AND SUM((pe.val_f4::double precision) * (pe.val_f4::double precision)) > 0.0
    ),
    updated AS (
        UPDATE public.document_chunks AS dc
        SET embedding = vv.embedding
        FROM validated_vectors AS vv
        WHERE dc.id = vv.chunk_id
          AND dc.workspace_id = p_workspace_id
          AND dc.document_id = p_document_id
        RETURNING dc.id
    )
    SELECT COUNT(*) INTO v_updated_count
    FROM updated;

    IF v_updated_count <> v_expected_count THEN
        RAISE EXCEPTION 'Atomic bulk update aborted: expected % rows updated, got % (invalid vector, missing chunk_id, or access denied).',
            v_expected_count, v_updated_count
            USING ERRCODE = '22023';
    END IF;

    RETURN v_updated_count;
END;
$$;

REVOKE ALL ON FUNCTION public.bulk_update_chunk_embeddings(UUID, UUID, UUID[], JSONB) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.bulk_update_chunk_embeddings(UUID, UUID, UUID[], JSONB) TO authenticated;

COMMIT;
