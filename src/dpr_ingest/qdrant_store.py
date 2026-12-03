from __future__ import annotations

import os
import re
import threading
import uuid
from typing import Any

# Suppress Windows symlink warnings from huggingface_hub during FastEmbed model load
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from fastembed import SparseTextEmbedding, TextEmbedding
from qdrant_client import QdrantClient, models

from .models import DocumentExtractionResult
from .project_store import ProjectWorkspace

COLLECTION_NAME = "dpr_chunks"
DENSE_MODEL_NAME = "BAAI/bge-small-en-v1.5"
SPARSE_MODEL_NAME = "Qdrant/bm25"
DENSE_DIM = 384
DEFAULT_PROJECT_QDRANT_URL = os.environ.get(
    "QDRANT_PROJECT_URL",
    os.environ.get("QDRANT_KB_URL", "http://127.0.0.1:6333"),
)

_CACHED_DENSE_MODEL: TextEmbedding | None = None
_CACHED_SPARSE_MODEL: SparseTextEmbedding | None = None
_MODEL_LOCK = threading.Lock()


def project_collection_name(project_id: str) -> str:
    """Return a deterministic Qdrant server collection name for a DPR project."""
    slug = re.sub(r"[^a-z0-9_-]+", "_", (project_id or "").strip().lower()).strip("_")
    return f"dpr_proj_{slug or 'default'}"


def _to_qdrant_point_id(chunk_id: str) -> str:
    """Convert internal 32-hex chunk_id (or arbitrary string) into a canonical UUID string for Qdrant server."""
    raw = str(chunk_id or "").strip()
    try:
        return str(uuid.UUID(raw))
    except ValueError:
        return str(uuid.uuid5(uuid.NAMESPACE_DNS, raw or "empty"))


class ProjectQdrantStore:
    """Per-project Qdrant store (uses Qdrant HTTP server on 6333 when available, with local path fallback)."""

    def __init__(
        self,
        workspace: ProjectWorkspace,
        url: str | None = None,
        prefer_remote: bool = True,
    ) -> None:
        self.workspace = workspace
        self._dense_model: TextEmbedding | None = None
        self._sparse_model: SparseTextEmbedding | None = None

        mode = os.environ.get("QDRANT_PROJECT_MODE", "").strip().lower()
        target_url = (url or DEFAULT_PROJECT_QDRANT_URL).strip()
        self.is_remote = False
        self.collection_name = COLLECTION_NAME
        self.location = f"local:{workspace.qdrant_dir}"

        if prefer_remote and mode != "local" and target_url:
            try:
                remote_client = QdrantClient(url=target_url, timeout=10.0)
                remote_client.get_collections()
                self.client = remote_client
                self.is_remote = True
                self.collection_name = project_collection_name(workspace.project_id)
                self.location = target_url
            except Exception:
                self.client = QdrantClient(path=str(workspace.qdrant_dir))
        else:
            self.client = QdrantClient(path=str(workspace.qdrant_dir))

        self._ensure_collection()

    @property
    def dense_model(self) -> TextEmbedding:
        global _CACHED_DENSE_MODEL
        if self._dense_model is None:
            with _MODEL_LOCK:
                if _CACHED_DENSE_MODEL is None:
                    _CACHED_DENSE_MODEL = TextEmbedding(model_name=DENSE_MODEL_NAME)
            self._dense_model = _CACHED_DENSE_MODEL
        return self._dense_model

    @property
    def sparse_model(self) -> SparseTextEmbedding:
        global _CACHED_SPARSE_MODEL
        if self._sparse_model is None:
            with _MODEL_LOCK:
                if _CACHED_SPARSE_MODEL is None:
                    _CACHED_SPARSE_MODEL = SparseTextEmbedding(model_name=SPARSE_MODEL_NAME)
            self._sparse_model = _CACHED_SPARSE_MODEL
        return self._sparse_model

    def _ensure_collection(self) -> None:
        existing = {c.name for c in self.client.get_collections().collections}
        if self.collection_name not in existing:
            self.client.create_collection(
                collection_name=self.collection_name,
                vectors_config={
                    "dense": models.VectorParams(
                        size=DENSE_DIM,
                        distance=models.Distance.COSINE,
                    )
                },
                sparse_vectors_config={
                    "bm25": models.SparseVectorParams(
                        modifier=models.Modifier.IDF
                    )
                },
            )
            if self.is_remote:
                for field, schema in (
                    ("doc_name", models.PayloadSchemaType.KEYWORD),
                    ("chunk_type", models.PayloadSchemaType.KEYWORD),
                    ("chainage_tags", models.PayloadSchemaType.INTEGER),
                ):
                    try:
                        self.client.create_payload_index(
                            collection_name=self.collection_name,
                            field_name=field,
                            field_schema=schema,
                        )
                    except Exception:
                        pass

    def delete_document(self, doc_name: str) -> None:
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="doc_name",
                            match=models.MatchValue(value=doc_name),
                        )
                    ]
                )
            ),
        )

    def upsert_document(self, result: DocumentExtractionResult) -> int:
        self.delete_document(result.doc_name)
        chunks = result.chunks
        if not chunks:
            return 0

        texts = [c.text for c in chunks]
        dense_vecs = list(self.dense_model.embed(texts))
        sparse_vecs = list(self.sparse_model.embed(texts))

        points: list[models.PointStruct] = []
        for chunk, d_vec, s_vec in zip(chunks, dense_vecs, sparse_vecs):
            payload = chunk.model_dump()
            points.append(
                models.PointStruct(
                    id=_to_qdrant_point_id(chunk.chunk_id),
                    vector={
                        "dense": d_vec.tolist(),
                        "bm25": models.SparseVector(
                            indices=s_vec.indices.tolist(),
                            values=s_vec.values.tolist(),
                        ),
                    },
                    payload=payload,
                )
            )

        batch_size = 100
        for start in range(0, len(points), batch_size):
            self.client.upsert(
                collection_name=self.collection_name,
                points=points[start : start + batch_size],
            )
        return len(points)

    def search(
        self,
        query: str,
        top_k: int = 5,
        doc_name: str | None = None,
        chunk_type: str | None = None,
        chainage_m: int | None = None,
    ) -> list[dict[str, Any]]:
        d_vec = list(self.dense_model.embed([query]))[0].tolist()
        s_vec = list(self.sparse_model.embed([query]))[0]

        conditions: list[models.Condition] = []
        if doc_name:
            conditions.append(
                models.FieldCondition(
                    key="doc_name", match=models.MatchValue(value=doc_name)
                )
            )
        if chunk_type:
            conditions.append(
                models.FieldCondition(
                    key="chunk_type", match=models.MatchValue(value=chunk_type)
                )
            )
        if chainage_m is not None:
            conditions.append(
                models.FieldCondition(
                    key="chainage_tags", match=models.MatchValue(value=chainage_m)
                )
            )

        query_filter = models.Filter(must=conditions) if conditions else None
        prefetch_limit = max(top_k * 3, 15)

        res = self.client.query_points(
            collection_name=self.collection_name,
            prefetch=[
                models.Prefetch(
                    query=d_vec,
                    using="dense",
                    limit=prefetch_limit,
                    filter=query_filter,
                ),
                models.Prefetch(
                    query=models.SparseVector(
                        indices=s_vec.indices.tolist(),
                        values=s_vec.values.tolist(),
                    ),
                    using="bm25",
                    limit=prefetch_limit,
                    filter=query_filter,
                ),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=top_k,
        )

        return [
            {"score": p.score, **p.payload}
            for p in res.points
            if p.payload is not None
        ]

    def count(self) -> int:
        return self.client.count(collection_name=self.collection_name).count

    def close(self) -> None:
        self.client.close()
