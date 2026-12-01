from __future__ import annotations

import re
from typing import Any

from .chainage import extract_chainages_m, make_chunk_id
from .models import ChunkType, ExtractedChunk, ExtractedTable


def clean_cell(val: Any) -> str:
    if val is None:
        return ""
    return re.sub(r"\s+", " ", str(val)).strip()


def rows_to_markdown(headers: list[str], rows: list[list[str]]) -> str:
    if not headers and not rows:
        return ""
    col_count = max([len(headers)] + [len(r) for r in rows])
    hdr = headers + [""] * (col_count - len(headers))
    lines = [
        "| " + " | ".join(hdr) + " |",
        "| " + " | ".join(["---"] * col_count) + " |",
    ]
    for r in rows:
        padded = r + [""] * (col_count - len(r))
        lines.append("| " + " | ".join(padded) + " |")
    return "\n".join(lines)


def build_table_record_and_chunks(
    *,
    project_id: str,
    doc_name: str,
    doc_type: str,
    chunk_type: ChunkType,
    table_id: str,
    page_or_sheet: str | int,
    section_path: str,
    headers: list[str],
    rows: list[list[str]],
    id_prefix: str,
    caption: str = "",
    label_prefix: str = "",
    batch_size: int = 20,
    extra_metadata: dict[str, Any] | None = None,
) -> tuple[ExtractedTable, list[ExtractedChunk]]:
    """Build an ExtractedTable and header-repeated row-batch ExtractedChunks."""
    full_md = rows_to_markdown(headers, rows)
    table = ExtractedTable(
        table_id=table_id,
        doc_name=doc_name,
        page_or_sheet=page_or_sheet,
        section_path=section_path,
        caption=caption,
        headers=headers,
        rows=rows,
        markdown=full_md,
    )

    chunks: list[ExtractedChunk] = []
    batches = [
        rows[i : i + batch_size] for i in range(0, max(1, len(rows)), batch_size)
    ]
    total_batches = len(batches)
    for b_idx, batch in enumerate(batches, start=1):
        batch_md = rows_to_markdown(headers, batch)
        header_line = (
            label_prefix.format(batch=b_idx, total=total_batches)
            if label_prefix
            else f"[{doc_name} | {page_or_sheet} | {section_path} | Batch {b_idx}/{total_batches}]"
        )
        chunk_text = f"{header_line}\n{batch_md}".strip()
        meta = {"row_count": len(batch), "batch": b_idx}
        if extra_metadata:
            meta.update(extra_metadata)
        chunks.append(
            ExtractedChunk(
                chunk_id=make_chunk_id(project_id, doc_name, f"{id_prefix}_b{b_idx}"),
                project_id=project_id,
                doc_name=doc_name,
                doc_type=doc_type,
                chunk_type=chunk_type,
                section_path=section_path,
                page_or_sheet=page_or_sheet,
                table_id=table_id,
                chainage_tags=extract_chainages_m(chunk_text),
                text=chunk_text,
                metadata=meta,
            )
        )
    return table, chunks
