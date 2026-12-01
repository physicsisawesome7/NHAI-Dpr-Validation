from __future__ import annotations

import os
from typing import Any

# Suppress Windows symlink warnings from huggingface_hub during FastEmbed model load
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

from fastembed import SparseTextEmbedding, TextEmbedding
from qdrant_client import QdrantClient, models

from .models import DocumentExtractionResult, ExtractedChunk
from .project_store import ProjectWorkspace

COLLECTION_NAME = "dpr_chunks"
DENSE_MODEL_NAME = "BAAI/bge-small-en-v1.5"
SPARSE_MODEL_NAME = "Qdrant/bm25"
DENSE_DIM = 384


class ProjectQdrantStore:
    """Embedded per-project Qdrant store with Dense + BM25 hybrid vectors."""

    def __init__(self, workspace: ProjectWorkspace) -> None:
        self.workspace = workspace
        self.client = QdrantClient(path=str(workspace.qdrant_dir))
        self._dense_model: TextEmbedding | None = None
        self._sparse_model: SparseTextEmbedding | None = None
        self._ensure_collection()

    @property
    def dense_model(self) -> TextEmbedding:
        if self._dense_model is None:
            self._dense_model = TextEmbedding(model_name=DENSE_MODEL_NAME)
        return self._dense_model

    @property
    def sparse_model(self) -> SparseTextEmbedding:
        if self._sparse_model is None:
            self._sparse_model = SparseTextEmbedding(model_name=SPARSE_MODEL_NAME)
        return self._sparse_model

    def _ensure_collection(self) -> None:
        existing = {c.name for c in self.client.get_collections().collections}
        if COLLECTION_NAME not in existing:
            self.client.create_collection(
                collection_name=COLLECTION_NAME,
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

    def delete_document(self, doc_name: str) -> None:
        self.client.delete(
            collection_name=COLLECTION_NAME,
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
                    id=chunk.chunk_id,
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

        self.client.upsert(collection_name=COLLECTION_NAME, points=points)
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
            collection_name=COLLECTION_NAME,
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
        return self.client.count(collection_name=COLLECTION_NAME).count

    def close(self) -> None:
        self.client.close()
