from __future__ import annotations

import argparse

from .chainage import extract_chainages_m
from .project_store import ProjectWorkspace
from .qdrant_store import ProjectQdrantStore


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Hybrid search (Dense + BM25) over a project's local Qdrant DB."
    )
    parser.add_argument("--project", required=True, help="Project ID")
    parser.add_argument("--query", required=True, help="Search query")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--doc-name", default=None)
    parser.add_argument("--chunk-type", default=None)
    parser.add_argument("--chainage", default=None, help="e.g. 118+920")
    parser.add_argument("--base-dir", default="data/projects")
    args = parser.parse_args()

    chainage_m = None
    if args.chainage:
        parsed = extract_chainages_m(args.chainage)
        chainage_m = parsed[0] if parsed else None

    workspace = ProjectWorkspace(project_id=args.project, base_dir=args.base_dir)
    store = ProjectQdrantStore(workspace)
    try:
        hits = store.search(
            query=args.query,
            top_k=args.top_k,
            doc_name=args.doc_name,
            chunk_type=args.chunk_type,
            chainage_m=chainage_m,
        )
    finally:
        store.close()

    for i, hit in enumerate(hits, start=1):
        print(
            f"\n--- Hit {i} | score={hit['score']:.4f} | "
            f"doc={hit['doc_name']} | page={hit['page_or_sheet']} | "
            f"type={hit['chunk_type']} | chainages={hit.get('chainage_tags', [])} ---"
        )
        print(hit["text"][:700])


if __name__ == "__main__":
    main()
