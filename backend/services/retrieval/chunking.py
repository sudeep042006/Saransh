from __future__ import annotations

from typing import Literal, Protocol
from uuid import NAMESPACE_URL, UUID, uuid5

from pydantic import BaseModel, Field, field_validator

from backend.schemas.document import StructuredBlock, validate_unique_block_ids

_SARANSH_CHUNK_NAMESPACE = uuid5(NAMESPACE_URL, "https://saransh.ai/chunks/v1")


class Tokenizer(Protocol):
    """Configurable tokenizer interface for chunk sizing and splitting."""

    is_exact: bool

    def tokenize(self, text: str) -> list[str]:
        """Split text into token units."""
        ...

    def detokenize(self, tokens: list[str]) -> str:
        """Reconstruct text from token units."""
        ...

    def count_tokens(self, text: str) -> int:
        """Return token count for text."""
        ...


class WhitespaceApproxTokenizer:
    """Fast whitespace-word approximation (is_exact=False; not a model tokenizer)."""

    is_exact: bool = False

    def tokenize(self, text: str) -> list[str]:
        return text.split()

    def detokenize(self, tokens: list[str]) -> str:
        return " ".join(tokens)

    def count_tokens(self, text: str) -> int:
        return len(text.split())


_DEFAULT_TOKENIZER = WhitespaceApproxTokenizer()


class DocumentChunk(BaseModel):
    """Source-preserving chunk compatible with public.document_chunks."""

    chunk_id: str
    document_id: str
    chunk_index: int = Field(ge=0)
    section_title: str | None = None
    content: str = Field(min_length=1)
    filename: str
    page: int | None = Field(default=None, ge=1)
    primary_block_id: str
    block_ids: list[str] = Field(min_length=1)
    bbox: list[float] | None = None
    block_bboxes: list[list[float]] = Field(default_factory=list)
    sheet_name: str | None = None
    row_range: list[int] | None = None
    token_count: int = Field(ge=1)
    token_count_is_exact: bool = False
    chunk_type: Literal["text", "table"] = "text"

    @field_validator("row_range")
    @classmethod
    def _validate_row_range(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        if len(value) != 2 or value[0] < 1 or value[1] < value[0]:
            raise ValueError("row_range must contain two positive integers with end_row >= start_row.")
        return value

    def to_db_row(self, workspace_id: str) -> dict:
        """Serialize chunk into a dict matching public.document_chunks columns."""
        UUID(workspace_id)
        UUID(self.document_id)
        UUID(self.chunk_id)

        return {
            "id": self.chunk_id,
            "workspace_id": workspace_id,
            "document_id": self.document_id,
            "chunk_index": self.chunk_index,
            "section_title": self.section_title,
            "content": self.content,
            "filename": self.filename,
            "page": self.page,
            "primary_block_id": self.primary_block_id,
            "block_ids": self.block_ids,
            "bbox": self.bbox,
            "sheet_name": self.sheet_name,
            "row_range": self.row_range,
        }


def _deterministic_chunk_id(
    document_id: str,
    chunk_index: int,
    primary_block_id: str,
) -> str:
    seed = f"{document_id}:{chunk_index}:{primary_block_id}"
    return str(uuid5(_SARANSH_CHUNK_NAMESPACE, seed))


def _merge_bboxes(bboxes: list[list[float] | None]) -> tuple[list[float] | None, list[list[float]]]:
    valid = [b for b in bboxes if b is not None and len(b) == 4]
    if not valid:
        return None, []
    union = [
        min(b[0] for b in valid),
        min(b[1] for b in valid),
        max(b[2] for b in valid),
        max(b[3] for b in valid),
    ]
    return union, valid


def _split_text_tokens(
    text: str,
    target_tokens: int,
    overlap_tokens: int,
    tokenizer: Tokenizer,
) -> list[str]:
    tokens = tokenizer.tokenize(text)
    if len(tokens) <= target_tokens:
        stripped = text.strip()
        return [stripped] if stripped else []

    step = max(1, target_tokens - overlap_tokens)
    parts: list[str] = []
    start = 0
    while start < len(tokens):
        end = min(len(tokens), start + target_tokens)
        parts.append(tokenizer.detokenize(tokens[start:end]))
        if end >= len(tokens):
            break
        start += step
    return parts


def _parse_markdown_cells(row: str) -> list[str]:
    stripped = row.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|"):
        stripped = stripped[:-1]
    return [cell.strip() for cell in stripped.split("|")]


def _format_markdown_row(cells: list[str]) -> str:
    return "| " + " | ".join(cells) + " |"


def _split_oversized_table_row(
    row: str,
    header_lines: list[str],
    target_tokens: int,
    tokenizer: Tokenizer,
) -> list[str]:
    """Split an oversized Markdown row/cell while preserving headers and column context."""
    header_tokens = tokenizer.count_tokens("\n".join(header_lines))
    cells = _parse_markdown_cells(row)
    col_count = max(1, len(cells))
    row_key = cells[0] if cells else ""

    # Estimate overhead for "| ... | ... |" + repeated row_key
    pipe_overhead = col_count * 2 + 2
    row_key_tokens = tokenizer.count_tokens(f"{row_key} (cont.)") if row_key else 0
    available = max(4, target_tokens - header_tokens - pipe_overhead - row_key_tokens)

    # Distribute token budget across columns that exceed a fair share
    per_cell_budget = max(2, available // col_count)
    segments_per_col: list[list[str]] = []
    for cell in cells:
        if tokenizer.count_tokens(cell) <= per_cell_budget:
            segments_per_col.append([cell])
        else:
            segments_per_col.append(_split_text_tokens(cell, per_cell_budget, 0, tokenizer))

    max_parts = max(len(segs) for segs in segments_per_col)
    if max_parts <= 1:
        return ["\n".join([*header_lines, row])]

    out_chunks: list[str] = []
    for part_idx in range(max_parts):
        part_cells: list[str] = []
        for col_idx in range(col_count):
            segs = segments_per_col[col_idx]
            if part_idx < len(segs):
                part_cells.append(segs[part_idx])
            elif col_idx == 0 and row_key:
                part_cells.append(f"{row_key} (cont.)")
            else:
                part_cells.append("")
        out_chunks.append("\n".join([*header_lines, _format_markdown_row(part_cells)]))
    return out_chunks


def _split_rows_for_subtable(
    header_lines: list[str],
    data_lines: list[str],
    target_tokens: int,
    tokenizer: Tokenizer,
) -> list[str]:
    """Split data rows under a fixed header that already fits within target_tokens."""
    if not data_lines:
        return ["\n".join(header_lines)]

    chunks: list[str] = []
    current_rows: list[str] = []

    for row in data_lines:
        single_row_table = "\n".join([*header_lines, row])
        if tokenizer.count_tokens(single_row_table) > target_tokens:
            if current_rows:
                chunks.append("\n".join([*header_lines, *current_rows]))
                current_rows = []
            chunks.extend(_split_oversized_table_row(row, header_lines, target_tokens, tokenizer))
            continue

        candidate = "\n".join([*header_lines, *current_rows, row])
        if current_rows and tokenizer.count_tokens(candidate) > target_tokens:
            chunks.append("\n".join([*header_lines, *current_rows]))
            current_rows = [row]
        else:
            current_rows.append(row)

    if current_rows:
        chunks.append("\n".join([*header_lines, *current_rows]))

    return chunks


def _build_subtable_header(headers: list[str], col_indices: list[int]) -> list[str]:
    selected = [headers[i] for i in col_indices]
    sep = ["---" for _ in col_indices]
    return [_format_markdown_row(selected), _format_markdown_row(sep)]


def _split_markdown_table(
    content: str,
    target_tokens: int,
    tokenizer: Tokenizer,
) -> list[str]:
    lines = [line.rstrip() for line in content.splitlines() if line.strip()]
    if not lines:
        return []
    if tokenizer.count_tokens("\n".join(lines)) <= target_tokens:
        return ["\n".join(lines)]

    if len(lines) >= 2 and "---" in lines[1]:
        raw_header = lines[0]
        data_lines = lines[2:]
    else:
        raw_header = lines[0]
        data_lines = lines[1:]

    headers = _parse_markdown_cells(raw_header)
    col_count = len(headers)

    # Minimum skeleton for a 2-column (or 1-column) Markdown table + 1 row
    min_skeleton = "| A | B |\n| --- | --- |\n| 1 | 2 |" if col_count > 1 else "| A |\n| --- |\n| 1 |"
    if tokenizer.count_tokens(min_skeleton) > target_tokens:
        raise ValueError(
            f"Impossible chunk configuration: target_tokens={target_tokens} is too small "
            "to represent a Markdown table."
        )

    # 1. Handle individually oversized column headers without losing content
    extra_header_chunks: list[str] = []
    compact_headers = list(headers)
    # Reserve space for "| <id> | <col> |\n| --- | --- |\n| <v> | <v> |"
    max_single_header_tokens = max(2, (target_tokens - 12) // 2)
    for idx, h_text in enumerate(headers):
        if tokenizer.count_tokens(h_text) > max_single_header_tokens:
            label = f"[Col {idx + 1}]"
            prefix = f"Table Column {idx + 1} Header:"
            prefix_tokens = tokenizer.count_tokens(prefix)
            seg_budget = max(1, target_tokens - prefix_tokens)
            for seg in _split_text_tokens(h_text, seg_budget, 0, tokenizer):
                extra_header_chunks.append(f"{prefix} {seg}")
            short_tokens = tokenizer.tokenize(h_text)[: max(1, max_single_header_tokens - 2)]
            compact_headers[idx] = f"{tokenizer.detokenize(short_tokens)} {label}"

    # Verify even a 2-column header (col 0 + col k) fits with room for data
    header_lines = _build_subtable_header(compact_headers, list(range(col_count)))
    if tokenizer.count_tokens("\n".join([*header_lines, "| x |"])) <= target_tokens:
        return [
            *extra_header_chunks,
            *_split_rows_for_subtable(header_lines, data_lines, target_tokens, tokenizer),
        ]

    # 2. Split wide tables into column groups, always preserving col 0 (row identifier)
    parsed_rows = [_parse_markdown_cells(r) for r in data_lines]
    col_groups: list[list[int]] = []
    if col_count == 1:
        col_groups = [[0]]
    else:
        current_group: list[int] = [0]
        for col_idx in range(1, col_count):
            candidate_group = [*current_group, col_idx]
            candidate_header = _build_subtable_header(compact_headers, candidate_group)
            max_row_tokens = max(
                (
                    tokenizer.count_tokens(
                        _format_markdown_row([r[i] if i < len(r) else "" for i in candidate_group])
                    )
                    for r in parsed_rows
                ),
                default=4,
            )
            if (
                len(current_group) > 1
                and tokenizer.count_tokens("\n".join(candidate_header)) + max_row_tokens
                > target_tokens
            ):
                col_groups.append(current_group)
                current_group = [0, col_idx]
            else:
                current_group = candidate_group
        col_groups.append(current_group)

    out_chunks: list[str] = [*extra_header_chunks]
    for group in col_groups:
        sub_header = _build_subtable_header(compact_headers, group)
        if tokenizer.count_tokens("\n".join(sub_header)) >= target_tokens:
            raise ValueError(
                f"Impossible chunk configuration: target_tokens={target_tokens} cannot fit "
                "even a single column-group table header."
            )
        sub_rows = [
            _format_markdown_row([r[i] if i < len(r) else "" for i in group])
            for r in parsed_rows
        ]
        out_chunks.extend(_split_rows_for_subtable(sub_header, sub_rows, target_tokens, tokenizer))

    return out_chunks


def chunk_blocks(
    blocks: list[StructuredBlock],
    *,
    target_tokens: int = 400,
    overlap_tokens: int = 50,
    tokenizer: Tokenizer | None = None,
) -> list[DocumentChunk]:
    """Chunk validated StructuredBlock objects into source-preserving DocumentChunks."""
    if target_tokens < 1:
        raise ValueError("target_tokens must be >= 1.")
    if overlap_tokens < 0 or overlap_tokens >= target_tokens:
        raise ValueError("overlap_tokens must satisfy 0 <= overlap_tokens < target_tokens.")
    if not blocks:
        return []

    tok = tokenizer or _DEFAULT_TOKENIZER
    is_exact = bool(getattr(tok, "is_exact", False))
    validate_unique_block_ids(blocks)

    docs: dict[str, list[StructuredBlock]] = {}
    for block in blocks:
        docs.setdefault(str(block.document_id), []).append(block)

    all_chunks: list[DocumentChunk] = []

    for doc_id, doc_blocks in docs.items():
        sheet_order: dict[str | None, int] = {}
        for b in doc_blocks:
            if b.sheet_name not in sheet_order:
                sheet_order[b.sheet_name] = len(sheet_order)

        ordered = sorted(
            doc_blocks,
            key=lambda b: (b.page or 0, sheet_order[b.sheet_name], b.reading_order),
        )
        chunk_index = 0
        current_section: str | None = None

        partitions: dict[tuple[int | None, str | None], list[StructuredBlock]] = {}
        for b in ordered:
            partitions.setdefault((b.page, b.sheet_name), []).append(b)

        for (page, sheet_name), part_blocks in partitions.items():
            buf_blocks: list[StructuredBlock] = []
            buf_tokens = 0

            def flush_text_buffer() -> None:
                nonlocal buf_blocks, buf_tokens, chunk_index
                if not buf_blocks:
                    return
                merged_text = "\n\n".join(b.content.strip() for b in buf_blocks)
                union_bbox, valid_bboxes = _merge_bboxes([b.bbox for b in buf_blocks])
                block_ids = [b.block_id for b in buf_blocks]
                primary_id = block_ids[0]
                first = buf_blocks[0]
                all_chunks.append(
                    DocumentChunk(
                        chunk_id=_deterministic_chunk_id(doc_id, chunk_index, primary_id),
                        document_id=doc_id,
                        chunk_index=chunk_index,
                        section_title=current_section,
                        content=merged_text,
                        filename=first.filename,
                        page=page,
                        primary_block_id=primary_id,
                        block_ids=block_ids,
                        bbox=union_bbox,
                        block_bboxes=valid_bboxes,
                        sheet_name=sheet_name,
                        row_range=first.row_range,
                        token_count=max(1, tok.count_tokens(merged_text)),
                        token_count_is_exact=is_exact,
                        chunk_type="text",
                    )
                )
                chunk_index += 1
                buf_blocks = []
                buf_tokens = 0

            for block in part_blocks:
                text = block.content.strip()
                if not text:
                    continue

                if block.type == "table":
                    flush_text_buffer()
                    for table_part in _split_markdown_table(text, target_tokens, tok):
                        union_bbox, valid_bboxes = _merge_bboxes([block.bbox])
                        all_chunks.append(
                            DocumentChunk(
                                chunk_id=_deterministic_chunk_id(
                                    doc_id, chunk_index, block.block_id
                                ),
                                document_id=doc_id,
                                chunk_index=chunk_index,
                                section_title=current_section,
                                content=table_part,
                                filename=block.filename,
                                page=page,
                                primary_block_id=block.block_id,
                                block_ids=[block.block_id],
                                bbox=union_bbox,
                                block_bboxes=valid_bboxes,
                                sheet_name=sheet_name,
                                row_range=block.row_range,
                                token_count=max(1, tok.count_tokens(table_part)),
                                token_count_is_exact=is_exact,
                                chunk_type="table",
                            )
                        )
                        chunk_index += 1
                    continue

                if block.type == "heading":
                    flush_text_buffer()
                    current_section = text

                block_tokens = tok.count_tokens(text)
                if block_tokens > target_tokens:
                    flush_text_buffer()
                    for piece in _split_text_tokens(text, target_tokens, overlap_tokens, tok):
                        union_bbox, valid_bboxes = _merge_bboxes([block.bbox])
                        all_chunks.append(
                            DocumentChunk(
                                chunk_id=_deterministic_chunk_id(
                                    doc_id, chunk_index, block.block_id
                                ),
                                document_id=doc_id,
                                chunk_index=chunk_index,
                                section_title=current_section,
                                content=piece,
                                filename=block.filename,
                                page=page,
                                primary_block_id=block.block_id,
                                block_ids=[block.block_id],
                                bbox=union_bbox,
                                block_bboxes=valid_bboxes,
                                sheet_name=sheet_name,
                                row_range=block.row_range,
                                token_count=max(1, tok.count_tokens(piece)),
                                token_count_is_exact=is_exact,
                                chunk_type="text",
                            )
                        )
                        chunk_index += 1
                    continue

                if buf_blocks and buf_tokens + block_tokens > target_tokens:
                    flush_text_buffer()

                buf_blocks.append(block)
                buf_tokens += block_tokens

            flush_text_buffer()

    return all_chunks
