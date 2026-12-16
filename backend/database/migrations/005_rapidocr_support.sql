-- Saransh RapidOCR Support Migration (Migration 005)
-- Target: Supabase PostgreSQL.
-- Note: Transactional migration. Review and execute manually in Supabase SQL Editor.

BEGIN;

ALTER TABLE public.extracted_blocks
    DROP CONSTRAINT IF EXISTS extracted_blocks_extraction_method_check,
    ADD CONSTRAINT extracted_blocks_extraction_method_check
        CHECK (extraction_method IN ('pymupdf', 'paddleocr', 'rapidocr', 'openpyxl', 'csv'));

ALTER TABLE public.extracted_blocks
    DROP CONSTRAINT IF EXISTS chk_extracted_blocks_source_mode,
    ADD CONSTRAINT chk_extracted_blocks_source_mode CHECK (
        (
            extraction_method IN ('openpyxl', 'csv')
            AND page IS NULL
            AND bbox IS NULL
            AND sheet_name IS NOT NULL AND length(trim(sheet_name)) > 0
            AND row_range IS NOT NULL
        )
        OR
        (
            extraction_method IN ('pymupdf', 'paddleocr', 'rapidocr')
            AND page IS NOT NULL
            AND sheet_name IS NULL
            AND row_range IS NULL
        )
    );

COMMIT;

