"""Rebuild the IRC / MoRTH / NHAI standards knowledge base locally.

Reads ``knowledge-base/00_index/manifest.json``, downloads each public
reference that is not already on disk (verifying the recorded SHA-256),
splits every page into clause-aware chunks (clause numbers such as 5.3.1 are
kept as metadata) and indexes them with hybrid vectors — dense
BAAI/bge-small-en-v1.5 + sparse BM25 — into an embedded Qdrant store at
``data/standards_kb`` (collection ``nh_standards_local``).

``StandardsKBClient`` uses this store automatically when the shared Qdrant
server is not reachable, so Suite 7 and the Ask copilot work offline.

    python -m scripts.build_standards_kb            # core set (default)
    python -m scripts.build_standards_kb --all      # every downloadable reference
    python -m scripts.build_standards_kb --only IRC:SP:84-2019 IRC:73-2023
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
import uuid
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
KB_DIR = ROOT / "knowledge-base"
MANIFEST = KB_DIR / "00_index" / "manifest.json"
STORE = ROOT / "data" / "standards_kb"
COLLECTION = "nh_standards_local"

CORE = {
    "IRC:SP:84-2019", "IRC:SP:73-2018", "IRC:SP:87-2019", "IRC:SP:99-2023", "IRC:73-2023", "IRC:38-1988",
    "IRC:SP:23-1983", "IRC:SP:19-2020", "IRC:37-2018", "IRC:SP:13-2022", "IRC:5-2024", "IRC:6-2017",
    "IRC:SP:88-2019", "IRC:67-2022", "IRC:35-2015", "IRC:78-2024", "IRC:SP:41-1994", "IRC:SP:90-2023",
    "IRC:SP:55-2014", "IRC:66-1976", "IRC:SP:48-2023", "IRC:119-2015", "IRC:108-2015",
}
CORE_PATH_HINTS = ("MoRTH-Shoulder", "Sixth-Revision", "Datalake-DPR", "Complete-DPR-Sharing", "Alignment-Approval",
                   "Route-Alignment", "High-Speed-NH", "Railway-GAD-SOP", "Amendment-and-Errata",
                   "Specifications-for-Road-and-Bridge-Works", "Independent-Proof-Checking", "DPR-RFP-Amendments")

CLAUSE_RX = re.compile(r"(?m)^\s*((?:\d{1,2}\.){1,4}\d{1,3})\.?\s+(?=[A-Z(])")
TABLE_RX = re.compile(r"(?m)^\s*(Table\s+\d+(?:\.\d+)*)", re.I)


def _sha(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for b in iter(lambda: fh.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fetch(ref: dict, log) -> Path | None:
    rel = ref.get("path")
    if not rel:
        return None
    dest = KB_DIR / rel
    if dest.exists() and (not ref.get("sha256") or _sha(dest) == ref["sha256"]):
        return dest
    url = ref.get("resolved_url") or ref.get("source_url")
    if not url:
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        with httpx.stream("GET", url, follow_redirects=True, timeout=120.0,
                          headers={"User-Agent": "dpr-standards-kb/1.0"}) as r:
            r.raise_for_status()
            with dest.open("wb") as fh:
                for chunk in r.iter_bytes():
                    fh.write(chunk)
    except Exception as exc:
        log(f"  download failed: {ref['reference']}: {exc}")
        dest.unlink(missing_ok=True)
        return None
    if dest.read_bytes()[:4] != b"%PDF":
        log(f"  not a PDF: {ref['reference']} ({url})")
        dest.unlink(missing_ok=True)
        return None
    if ref.get("sha256") and _sha(dest) != ref["sha256"]:
        log(f"  sha256 differs from manifest for {ref['reference']} (kept; publisher may have re-issued)")
    return dest


def chunk_page(text: str, max_chars: int = 1100) -> list[tuple[str, str]]:
    """Split a page at clause headings; returns (clause, text) pairs."""
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    cuts = [m.start() for m in CLAUSE_RX.finditer(text)]
    if not cuts or cuts[0] != 0:
        cuts = [0] + cuts
    pieces = []
    for i, s in enumerate(cuts):
        seg = text[s: cuts[i + 1] if i + 1 < len(cuts) else len(text)].strip()
        if not seg:
            continue
        m = CLAUSE_RX.match(seg)
        clause = m.group(1) if m else ""
        tm = TABLE_RX.search(seg)
        if not clause and tm:
            clause = tm.group(1)
        while len(seg) > max_chars:
            cut = seg.rfind(". ", 0, max_chars)
            cut = cut + 1 if cut > max_chars // 2 else max_chars
            pieces.append((clause, seg[:cut].strip()))
            seg = seg[cut:].strip()
        if len(seg) > 40:
            pieces.append((clause, seg))
    # merge tiny neighbours
    merged: list[tuple[str, str]] = []
    for c, t in pieces:
        if merged and len(merged[-1][1]) + len(t) < 450:
            merged[-1] = (merged[-1][0] or c, merged[-1][1] + "\n" + t)
        else:
            merged.append((c, t))
    return merged


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--only", nargs="*")
    ap.add_argument("--rebuild", action="store_true", help="drop the collection first")
    args = ap.parse_args()

    import pymupdf
    from fastembed import SparseTextEmbedding, TextEmbedding
    from qdrant_client import QdrantClient, models

    log = lambda m: print(m, flush=True)  # noqa: E731
    man = json.loads(MANIFEST.read_text(encoding="utf-8"))
    refs = [r for r in man["references"] if r.get("status") == "downloaded" and r.get("path")]
    if args.only:
        refs = [r for r in refs if r["reference"] in set(args.only)]
    elif not args.all:
        refs = [r for r in refs if r["reference"] in CORE or any(h in r["path"] for h in CORE_PATH_HINTS)]
    log(f"{len(refs)} references selected")

    STORE.mkdir(parents=True, exist_ok=True)
    client = QdrantClient(path=str(STORE))
    if args.rebuild and client.collection_exists(COLLECTION):
        client.delete_collection(COLLECTION)
    if not client.collection_exists(COLLECTION):
        client.create_collection(
            COLLECTION,
            vectors_config={"dense": models.VectorParams(size=384, distance=models.Distance.COSINE)},
            sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
    done_refs = set()
    reg_path = STORE / "registry.json"
    registry = json.loads(reg_path.read_text(encoding="utf-8")) if reg_path.exists() else {}
    done_refs = {k for k, v in registry.items() if v.get("chunks")}

    dense = TextEmbedding("BAAI/bge-small-en-v1.5")
    sparse = SparseTextEmbedding("Qdrant/bm25")
    t0 = time.time()
    for ref in refs:
        code = ref["reference"]
        if code in done_refs:
            log(f"= {code} already indexed")
            continue
        pdf = fetch(ref, log)
        if not pdf:
            continue
        doc = pymupdf.open(pdf)
        rows = []
        for pno in range(doc.page_count):
            txt = doc[pno].get_text("text")
            for clause, t in chunk_page(txt):
                rows.append({
                    "reference_id": ref.get("reference_id", ""),
                    "document": code,
                    "subject": ref.get("subject", ""),
                    "area": ref.get("area", ""),
                    "priority": ref.get("priority", ""),
                    "source_path": ref["path"],
                    "source_url": ref.get("resolved_url") or ref.get("source_url", ""),
                    "pdf_page": pno + 1,
                    "clause": clause,
                    "kind": "clause" if clause else "text",
                    "text": t,
                })
        if not rows:
            log(f"! {code}: no text layer ({doc.page_count} pages) — needs OCR, skipped")
            registry[code] = {"pages": doc.page_count, "chunks": 0, "note": "no text layer"}
            continue
        texts = [f"{r['document']} {r['subject']} {('Clause ' + r['clause']) if r['clause'] else ''}\n{r['text']}" for r in rows]
        dv = list(dense.embed(texts, batch_size=64))
        sv = list(sparse.embed(texts, batch_size=64))
        pts = [
            models.PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{code}|{r['pdf_page']}|{i}")),
                vector={"dense": d.tolist(), "bm25": models.SparseVector(indices=s.indices.tolist(), values=s.values.tolist())},
                payload=r,
            )
            for i, (r, d, s) in enumerate(zip(rows, dv, sv))
        ]
        for i in range(0, len(pts), 256):
            client.upsert(COLLECTION, pts[i:i + 256])
        registry[code] = {"pages": doc.page_count, "chunks": len(rows), "path": ref["path"],
                          "clauses": sum(1 for r in rows if r["clause"])}
        reg_path.write_text(json.dumps(registry, indent=1), encoding="utf-8")
        log(f"+ {code}: {doc.page_count} pages -> {len(rows)} chunks ({time.time() - t0:.0f}s)")
    n = client.count(COLLECTION).count
    client.close()
    log(f"done: {n} points in {STORE}/{COLLECTION}")


if __name__ == "__main__":
    sys.exit(main())
