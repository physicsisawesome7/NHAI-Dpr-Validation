from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Literal
from pydantic import BaseModel, Field


ChunkType = Literal[
    "text",
    "table",
    "excel_sheet",
    "slide",
    "drawing_summary",
    "completeness_flag",
]


class ExtractedTable(BaseModel):
    """Structured table preserved verbatim for deterministic downstream checks."""

    table_id: str
    doc_name: str
    page_or_sheet: str | int
    section_path: str = ""
    caption: str = ""
    headers: list[str] = Field(default_factory=list)
    rows: list[list[str]] = Field(default_factory=list)
    markdown: str = ""


class ExtractedChunk(BaseModel):
    """Single provenance-tagged unit ready for embedding and Qdrant storage."""

    chunk_id: str
    project_id: str
    doc_name: str
    doc_type: str
    chunk_type: ChunkType
    section_path: str = ""
    page_or_sheet: str | int = ""
    table_id: str | None = None
    chainage_tags: list[int] = Field(default_factory=list)
    text: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class DocumentExtractionResult(BaseModel):
    """Full structured extraction output saved to extracted/<doc_stem>.json."""

    project_id: str
    source_file: str
    doc_name: str
    doc_type: str
    extractor_used: str
    extracted_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    total_pages_or_sheets: int = 0
    chunks: list[ExtractedChunk] = Field(default_factory=list)
    tables: list[ExtractedTable] = Field(default_factory=list)
    image_flags: list[dict[str, Any]] = Field(default_factory=list)


class FileManifestEntry(BaseModel):
    source_file: str
    doc_type: str
    sha256: str
    extractor_used: str
    chunk_count: int
    table_count: int
    extracted_json: str
    ingested_at: str


class ProjectManifest(BaseModel):
    project_id: str
    created_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    updated_at: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    files: dict[str, FileManifestEntry] = Field(default_factory=dict)
