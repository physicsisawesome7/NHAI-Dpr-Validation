from __future__ import annotations

import csv
from pathlib import Path

from .models import DocumentExtractionResult
from .table_utils import build_table_record_and_chunks, clean_cell


def extract_csv(
    csv_path: str | Path,
    project_id: str,
    doc_type: str = "dpr_csv",
    table_chunk_rows: int = 20,
) -> DocumentExtractionResult:
    """Extract CSV rows into a normalized table and header-repeated chunks."""
    path = Path(csv_path).resolve()
    doc_name = path.name

    with path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        rows = [[clean_cell(c) for c in r] for r in reader]
    rows = [r for r in rows if any(r)]
    if not rows:
        return DocumentExtractionResult(
            project_id=project_id,
            source_file=str(path),
            doc_name=doc_name,
            doc_type=doc_type,
            extractor_used="python_csv",
            total_pages_or_sheets=1,
        )

    headers = rows[0]
    data_rows = rows[1:]
    table_id = f"{Path(doc_name).stem}_csv"
    table_rec, chunks = build_table_record_and_chunks(
        project_id=project_id,
        doc_name=doc_name,
        doc_type=doc_type,
        chunk_type="table",
        table_id=table_id,
        page_or_sheet=doc_name,
        section_path="CSV Table",
        headers=headers,
        rows=data_rows,
        id_prefix="csv",
        label_prefix=f"[{doc_name} | CSV | Batch {{batch}}/{{total}}]",
        batch_size=table_chunk_rows,
    )

    return DocumentExtractionResult(
        project_id=project_id,
        source_file=str(path),
        doc_name=doc_name,
        doc_type=doc_type,
        extractor_used="python_csv",
        total_pages_or_sheets=1,
        chunks=chunks,
        tables=[table_rec],
    )
