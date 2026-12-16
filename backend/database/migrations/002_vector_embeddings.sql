-- Saransh Vector Embeddings Migration (Migration 002)
-- Target: Supabase PostgreSQL with pgvector 0.8.2 enabled.
-- Finalized model: BAAI/bge-small-en-v1.5 (384 dimensions, cosine similarity).
-- Note: Transactional migration. Review and execute manually in Supabase SQL Editor.

BEGIN;

-- 1. Add nullable 384-dimensional vector column to existing document_chunks table
ALTER TABLE public.document_chunks
    ADD COLUMN IF NOT EXISTS embedding VECTOR(384);

-- 2. HNSW index for cosine similarity search (partial index skips unembedded chunks)
CREATE INDEX IF NOT EXISTS idx_document_chunks_embedding_hnsw
    ON public.document_chunks
    USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64)
    WHERE embedding IS NOT NULL;

-- 3. Partial index to accelerate resumable queries for chunks missing embeddings
CREATE INDEX IF NOT EXISTS idx_document_chunks_missing_embedding
    ON public.document_chunks (workspace_id, document_id, chunk_index)
    WHERE embedding IS NULL;

COMMIT;

