-- STATUS: EXECUTED IN SUPABASE (verified: 6 tables, pgvector 0.8.2, RLS, storage bucket `saransh`). Do not re-run.
-- Saransh Initial Database Schema (Migration 001)
-- Target: Supabase PostgreSQL with pgvector 0.8.2 enabled and storage bucket `saransh` provisioned.
-- Note: Transactional migration. Do not execute automatically; review and apply via Supabase SQL Editor or CLI.

BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE EXTENSION IF NOT EXISTS vector;

-- Shared updated_at trigger helper
CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS TRIGGER
LANGUAGE plpgsql
AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

-- ============================================================================
-- 1. WORKSPACES
-- ============================================================================
CREATE TABLE public.workspaces (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    description TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_workspaces_user_id ON public.workspaces(user_id);
CREATE INDEX idx_workspaces_id_user_id ON public.workspaces(id, user_id);

CREATE TRIGGER trg_workspaces_updated_at
    BEFORE UPDATE ON public.workspaces
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- ============================================================================
-- 2. DOCUMENTS (with processing status & progress checkpoints)
-- ============================================================================
CREATE TABLE public.documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    filename TEXT NOT NULL CHECK (length(trim(filename)) > 0),
    storage_bucket TEXT NOT NULL DEFAULT 'saransh',
    storage_path TEXT NOT NULL CHECK (length(trim(storage_path)) > 0),
    mime_type TEXT,
    file_size_bytes BIGINT CHECK (file_size_bytes IS NULL OR file_size_bytes >= 0),
    page_count INTEGER CHECK (page_count IS NULL OR page_count >= 1),

    -- Processing status & checkpoints
    processing_status TEXT NOT NULL DEFAULT 'pending' CHECK (
        processing_status IN (
            'pending',
            'triaging',
            'extracting',
            'ocr_processing',
            'aggregating',
            'indexing',
            'analyzing',
            'completed',
            'failed'
        )
    ),
    progress_percent INTEGER NOT NULL DEFAULT 0 CHECK (progress_percent BETWEEN 0 AND 100),
    current_stage TEXT,
    processed_pages INTEGER NOT NULL DEFAULT 0 CHECK (processed_pages >= 0),
    failed_regions_count INTEGER NOT NULL DEFAULT 0 CHECK (failed_regions_count >= 0),
    error_message TEXT,
    ingestion_duration_ms INTEGER CHECK (ingestion_duration_ms IS NULL OR ingestion_duration_ms >= 0),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (workspace_id, storage_path),
    UNIQUE (id, workspace_id)
);

CREATE INDEX idx_documents_workspace_id ON public.documents(workspace_id);
CREATE INDEX idx_documents_status ON public.documents(workspace_id, processing_status);

CREATE TRIGGER trg_documents_updated_at
    BEFORE UPDATE ON public.documents
    FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();

-- ============================================================================
-- 3. EXTRACTED BLOCKS (matches StructuredBlock contract v1)
-- ============================================================================
CREATE TABLE public.extracted_blocks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    document_id UUID NOT NULL,

    filename TEXT NOT NULL CHECK (length(trim(filename)) > 0),
    page INTEGER CHECK (page IS NULL OR page >= 1),
    block_id TEXT NOT NULL CHECK (length(trim(block_id)) > 0),
    type TEXT NOT NULL CHECK (type IN ('text', 'heading', 'table', 'ocr_text', 'list', 'failed')),
    content TEXT NOT NULL,
    bbox DOUBLE PRECISION[],
    reading_order INTEGER NOT NULL CHECK (reading_order >= 0),
    extraction_method TEXT NOT NULL CHECK (extraction_method IN ('pymupdf', 'paddleocr', 'openpyxl', 'csv')),
    confidence DOUBLE PRECISION CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)),
    sheet_name TEXT,
    row_range INTEGER[],

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (document_id, block_id),
    UNIQUE (workspace_id, document_id, block_id),

    CONSTRAINT fk_extracted_blocks_document_workspace
        FOREIGN KEY (document_id, workspace_id)
        REFERENCES public.documents(id, workspace_id)
        ON DELETE CASCADE,

    CONSTRAINT chk_extracted_blocks_bbox CHECK (
        bbox IS NULL OR (
            array_length(bbox, 1) = 4
            AND bbox[1] >= 0 AND bbox[2] >= 0
            AND bbox[3] >= bbox[1] AND bbox[4] >= bbox[2]
        )
    ),
    CONSTRAINT chk_extracted_blocks_row_range CHECK (
        row_range IS NULL OR (
            array_length(row_range, 1) = 2
            AND row_range[1] >= 1
            AND row_range[2] >= row_range[1]
        )
    ),
    CONSTRAINT chk_extracted_blocks_source_mode CHECK (
        (
            extraction_method IN ('openpyxl', 'csv')
            AND page IS NULL
            AND bbox IS NULL
            AND sheet_name IS NOT NULL AND length(trim(sheet_name)) > 0
            AND row_range IS NOT NULL
        )
        OR
        (
            extraction_method IN ('pymupdf', 'paddleocr')
            AND page IS NOT NULL
            AND sheet_name IS NULL
            AND row_range IS NULL
        )
    )
);

CREATE INDEX idx_extracted_blocks_workspace ON public.extracted_blocks(workspace_id);
CREATE INDEX idx_extracted_blocks_doc_order ON public.extracted_blocks(document_id, page, reading_order);

-- ============================================================================
-- 4. DOCUMENT CHUNKS (FTS indexed; embedding column & vector index deferred)
-- ============================================================================
CREATE TABLE public.document_chunks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    document_id UUID NOT NULL,
    chunk_index INTEGER NOT NULL CHECK (chunk_index >= 0),
    section_title TEXT,
    content TEXT NOT NULL CHECK (length(trim(content)) > 0),

    -- Preserved citation source references
    filename TEXT NOT NULL CHECK (length(trim(filename)) > 0),
    page INTEGER CHECK (page IS NULL OR page >= 1),
    primary_block_id TEXT NOT NULL,
    block_ids TEXT[] NOT NULL DEFAULT '{}',
    bbox DOUBLE PRECISION[],
    sheet_name TEXT,
    row_range INTEGER[],

    -- PostgreSQL Full-Text Search vector
    fts TSVECTOR GENERATED ALWAYS AS (
        to_tsvector('english', coalesce(section_title, '') || ' ' || content)
    ) STORED,

    -- Deferred until embedding dimensions are finalized:
    -- embedding VECTOR(<dim>),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (document_id, chunk_index),

    CONSTRAINT fk_document_chunks_document_workspace
        FOREIGN KEY (document_id, workspace_id)
        REFERENCES public.documents(id, workspace_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_document_chunks_primary_block_workspace
        FOREIGN KEY (workspace_id, document_id, primary_block_id)
        REFERENCES public.extracted_blocks(workspace_id, document_id, block_id)
        ON DELETE CASCADE,

    CONSTRAINT chk_document_chunks_bbox CHECK (
        bbox IS NULL OR (
            array_length(bbox, 1) = 4
            AND bbox[1] >= 0 AND bbox[2] >= 0
            AND bbox[3] >= bbox[1] AND bbox[4] >= bbox[2]
        )
    ),
    CONSTRAINT chk_document_chunks_row_range CHECK (
        row_range IS NULL OR (
            array_length(row_range, 1) = 2
            AND row_range[1] >= 1
            AND row_range[2] >= row_range[1]
        )
    )
);

CREATE INDEX idx_document_chunks_workspace ON public.document_chunks(workspace_id);
CREATE INDEX idx_document_chunks_document ON public.document_chunks(document_id, chunk_index);
CREATE INDEX idx_document_chunks_primary_block ON public.document_chunks(workspace_id, document_id, primary_block_id);
CREATE INDEX idx_document_chunks_fts ON public.document_chunks USING GIN (fts);

-- ============================================================================
-- 5. EVIDENCE FACTS (Path B structured evidence ledger)
-- ============================================================================
CREATE TABLE public.evidence_facts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    document_id UUID NOT NULL,
    block_id TEXT NOT NULL,

    -- Preserved citation source references
    filename TEXT NOT NULL CHECK (length(trim(filename)) > 0),
    page INTEGER CHECK (page IS NULL OR page >= 1),
    bbox DOUBLE PRECISION[],
    sheet_name TEXT,
    row_range INTEGER[],

    fact_type TEXT NOT NULL CHECK (
        fact_type IN ('entity', 'metric', 'date', 'obligation', 'condition', 'exception', 'statement')
    ),
    entity TEXT,
    metric TEXT,
    numeric_value DOUBLE PRECISION,
    raw_value TEXT,
    unit TEXT,
    fact_date TEXT,
    reporting_period TEXT,
    condition_text TEXT,
    exception_text TEXT,
    statement TEXT NOT NULL CHECK (length(trim(statement)) > 0),
    supporting_excerpt TEXT NOT NULL CHECK (length(trim(supporting_excerpt)) > 0),
    confidence DOUBLE PRECISION CHECK (confidence IS NULL OR (confidence >= 0.0 AND confidence <= 1.0)),

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    UNIQUE (id, workspace_id),

    CONSTRAINT fk_evidence_facts_document_workspace
        FOREIGN KEY (document_id, workspace_id)
        REFERENCES public.documents(id, workspace_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_evidence_facts_block_workspace
        FOREIGN KEY (workspace_id, document_id, block_id)
        REFERENCES public.extracted_blocks(workspace_id, document_id, block_id)
        ON DELETE CASCADE,

    CONSTRAINT chk_evidence_facts_bbox CHECK (
        bbox IS NULL OR (
            array_length(bbox, 1) = 4
            AND bbox[1] >= 0 AND bbox[2] >= 0
            AND bbox[3] >= bbox[1] AND bbox[4] >= bbox[2]
        )
    ),
    CONSTRAINT chk_evidence_facts_row_range CHECK (
        row_range IS NULL OR (
            array_length(row_range, 1) = 2
            AND row_range[1] >= 1
            AND row_range[2] >= row_range[1]
        )
    )
);

CREATE INDEX idx_evidence_facts_workspace ON public.evidence_facts(workspace_id);
CREATE INDEX idx_evidence_facts_document ON public.evidence_facts(document_id);
CREATE INDEX idx_evidence_facts_block ON public.evidence_facts(workspace_id, document_id, block_id);
CREATE INDEX idx_evidence_facts_entity_metric ON public.evidence_facts(workspace_id, entity, metric);

-- ============================================================================
-- 6. CONTRADICTIONS (Cross-document fact comparison)
-- ============================================================================
CREATE TABLE public.contradictions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id UUID NOT NULL REFERENCES public.workspaces(id) ON DELETE CASCADE,
    fact_a_id UUID NOT NULL,
    fact_b_id UUID NOT NULL,

    classification TEXT NOT NULL CHECK (
        classification IN ('potential_contradiction', 'legitimate_difference', 'unresolved_conflict')
    ),
    entity TEXT,
    metric TEXT,
    reporting_period TEXT,
    discrepancy_summary TEXT NOT NULL CHECK (length(trim(discrepancy_summary)) > 0),
    numeric_delta DOUBLE PRECISION,
    unit TEXT,
    context_notes TEXT,

    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CHECK (fact_a_id <> fact_b_id),

    CONSTRAINT fk_contradictions_fact_a_workspace
        FOREIGN KEY (fact_a_id, workspace_id)
        REFERENCES public.evidence_facts(id, workspace_id)
        ON DELETE CASCADE,

    CONSTRAINT fk_contradictions_fact_b_workspace
        FOREIGN KEY (fact_b_id, workspace_id)
        REFERENCES public.evidence_facts(id, workspace_id)
        ON DELETE CASCADE
);

-- Prevent both (A, B) and reversed (B, A) duplicate pairs in the same workspace
CREATE UNIQUE INDEX uq_contradictions_unordered_pair
    ON public.contradictions (workspace_id, LEAST(fact_a_id, fact_b_id), GREATEST(fact_a_id, fact_b_id));

CREATE INDEX idx_contradictions_workspace ON public.contradictions(workspace_id, classification);
CREATE INDEX idx_contradictions_fact_a ON public.contradictions(fact_a_id);
CREATE INDEX idx_contradictions_fact_b ON public.contradictions(fact_b_id);

-- ============================================================================
-- 7. ROW-LEVEL SECURITY (RLS) POLICIES
-- ============================================================================
ALTER TABLE public.workspaces ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.extracted_blocks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.evidence_facts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.contradictions ENABLE ROW LEVEL SECURITY;

-- Workspaces: direct auth.uid() ownership
CREATE POLICY "workspaces_owner_all"
    ON public.workspaces
    FOR ALL
    USING ((SELECT auth.uid()) = user_id)
    WITH CHECK ((SELECT auth.uid()) = user_id);

-- Child tables: ownership enforced via parent workspace
CREATE POLICY "documents_workspace_owner_all"
    ON public.documents
    FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM public.workspaces w
            WHERE w.id = documents.workspace_id AND w.user_id = (SELECT auth.uid())
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM public.workspaces w
            WHERE w.id = documents.workspace_id AND w.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY "extracted_blocks_workspace_owner_all"
    ON public.extracted_blocks
    FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM public.workspaces w
            WHERE w.id = extracted_blocks.workspace_id AND w.user_id = (SELECT auth.uid())
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM public.workspaces w
            WHERE w.id = extracted_blocks.workspace_id AND w.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY "document_chunks_workspace_owner_all"
    ON public.document_chunks
    FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM public.workspaces w
            WHERE w.id = document_chunks.workspace_id AND w.user_id = (SELECT auth.uid())
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM public.workspaces w
            WHERE w.id = document_chunks.workspace_id AND w.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY "evidence_facts_workspace_owner_all"
    ON public.evidence_facts
    FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM public.workspaces w
            WHERE w.id = evidence_facts.workspace_id AND w.user_id = (SELECT auth.uid())
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM public.workspaces w
            WHERE w.id = evidence_facts.workspace_id AND w.user_id = (SELECT auth.uid())
        )
    );

CREATE POLICY "contradictions_workspace_owner_all"
    ON public.contradictions
    FOR ALL
    USING (
        EXISTS (
            SELECT 1 FROM public.workspaces w
            WHERE w.id = contradictions.workspace_id AND w.user_id = (SELECT auth.uid())
        )
    )
    WITH CHECK (
        EXISTS (
            SELECT 1 FROM public.workspaces w
            WHERE w.id = contradictions.workspace_id AND w.user_id = (SELECT auth.uid())
        )
    );

COMMIT;
