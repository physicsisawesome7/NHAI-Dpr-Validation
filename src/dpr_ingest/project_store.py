from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from .models import DocumentExtractionResult, FileManifestEntry, ProjectManifest


def slugify_project_id(project_id: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", project_id.strip())
    return cleaned.strip("_") or "default_project"


def compute_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


class ProjectWorkspace:
    """Manages an isolated per-project directory under data/projects/<project_id>/."""

    def __init__(self, project_id: str, base_dir: str | Path = "data/projects") -> None:
        self.project_id = slugify_project_id(project_id)
        self.root = Path(base_dir) / self.project_id
        self.extracted_dir = self.root / "extracted"
        self.qdrant_dir = self.root / "qdrant_db"
        self.manifest_path = self.root / "manifest.json"

        self.extracted_dir.mkdir(parents=True, exist_ok=True)
        self.qdrant_dir.mkdir(parents=True, exist_ok=True)

    def load_manifest(self) -> ProjectManifest:
        if self.manifest_path.exists():
            return ProjectManifest.model_validate_json(
                self.manifest_path.read_text(encoding="utf-8")
            )
        return ProjectManifest(project_id=self.project_id)

    def save_manifest(self, manifest: ProjectManifest) -> None:
        manifest.updated_at = datetime.now(timezone.utc).isoformat()
        self.manifest_path.write_text(
            manifest.model_dump_json(indent=2), encoding="utf-8"
        )

    def save_extraction(self, result: DocumentExtractionResult) -> Path:
        stem = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(result.doc_name).stem)
        out_path = self.extracted_dir / f"{stem}.json"
        out_path.write_text(result.model_dump_json(indent=2), encoding="utf-8")

        manifest = self.load_manifest()
        file_hash = compute_sha256(Path(result.source_file))
        manifest.files[result.doc_name] = FileManifestEntry(
            source_file=result.source_file,
            doc_type=result.doc_type,
            sha256=file_hash,
            extractor_used=result.extractor_used,
            chunk_count=len(result.chunks),
            table_count=len(result.tables),
            extracted_json=str(out_path),
            ingested_at=result.extracted_at,
        )
        self.save_manifest(manifest)
        return out_path
