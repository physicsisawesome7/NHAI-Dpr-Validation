from __future__ import annotations

from collections import Counter
import os
from pathlib import Path
import re
from typing import Any

from dotenv import load_dotenv
from qdrant_client import QdrantClient, models

load_dotenv(".env")

DEFAULT_KB_URL = os.environ.get("QDRANT_KB_URL", "http://127.0.0.1:6333")
DEFAULT_KB_COLLECTION = os.environ.get("QDRANT_KB_COLLECTION", "nh753b_reference_docling_v1")
LOCAL_KB_PATH = Path(__file__).resolve().parents[2] / "data" / "standards_kb"
LOCAL_KB_COLLECTION = "nh_standards_local"

_STOPWORDS = {
    "the", "and", "for", "with", "that", "from", "this", "are", "shall",
    "have", "will", "not", "into", "per", "all", "any", "under", "its",
}


def _tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[a-z0-9:.-]+", text.lower()) if len(t) > 1 and t not in _STOPWORDS]


_CODE_RX = re.compile(r"\bIRC\s*[:\-]?\s*(SP\s*[:\-]?\s*)?(\d{1,3})\b", re.I)
_LANE_HINTS = (
    (re.compile(r"\b(2|two)[- ]?lan", re.I), "IRC:SP:73"),
    (re.compile(r"\b(4|four)[- ]?lan", re.I), "IRC:SP:84"),
    (re.compile(r"\b(6|six)[- ]?lan", re.I), "IRC:SP:87"),
    (re.compile(r"\bexpressway", re.I), "IRC:SP:99"),
)


def infer_codes(question: str) -> list[str]:
    """Codes a question names (IRC:SP:84, IRC 37...) or implies (4-lane -> IRC:SP:84), most specific first.

    The 2/4/6-lane manuals repeat many clauses almost word for word, so without this a correct figure is
    often cited from a sibling manual.
    """
    out: list[str] = []
    for m in _CODE_RX.finditer(question or ""):
        out.append(f"IRC:SP:{m.group(2)}" if m.group(1) else f"IRC:{m.group(2)}")
    if not out:
        out += [code for rx, code in _LANE_HINTS if rx.search(question or "")]
    return list(dict.fromkeys(out))


class StandardsKBClient:
    """Read-only client for the shared NHAI/IRC/MoRTH/BIS Qdrant Knowledge Base."""

    def __init__(
        self,
        url: str | None = None,
        collection_name: str | None = None,
        timeout: float = 5.0,
    ) -> None:
        self.url = (url or DEFAULT_KB_URL).strip()
        self.collection_name = (collection_name or DEFAULT_KB_COLLECTION).strip()
        self.timeout = timeout
        self._client: QdrantClient | None = None

    @property
    def client(self) -> QdrantClient:
        if self._client is None:
            self._client = QdrantClient(url=self.url, timeout=self.timeout)
        return self._client

    # ---- local hybrid fallback (scripts/build_standards_kb.py) -------------------------
    _LOCAL: dict[str, Any] = {}

    def _remote_ok(self) -> bool:
        if "remote_ok" not in self.__dict__:
            try:
                self.client.get_collection(self.collection_name)
                self.__dict__["remote_ok"] = True
            except Exception:
                self.__dict__["remote_ok"] = False
        return self.__dict__["remote_ok"]

    @classmethod
    def _local(cls) -> QdrantClient | None:
        if "client" not in cls._LOCAL:
            cls._LOCAL["client"] = None
            if LOCAL_KB_PATH.exists():
                try:
                    c = QdrantClient(path=str(LOCAL_KB_PATH))
                    if c.collection_exists(LOCAL_KB_COLLECTION):
                        cls._LOCAL["client"] = c
                except Exception:
                    cls._LOCAL["client"] = None
        return cls._LOCAL["client"]

    @property
    def mode(self) -> str:
        if self._remote_ok():
            return "remote"
        return "local" if self._local() is not None else "none"

    def _search_local(self, query: str, top_k: int, preferred_docs: list[str] | None) -> list[dict[str, Any]]:
        from fastembed import SparseTextEmbedding, TextEmbedding

        c = self._local()
        if c is None:
            return []
        if "dense" not in self._LOCAL:
            self._LOCAL["dense"] = TextEmbedding("BAAI/bge-small-en-v1.5")
            self._LOCAL["sparse"] = SparseTextEmbedding("Qdrant/bm25")
        dv = list(self._LOCAL["dense"].query_embed(query))[0]
        sv = list(self._LOCAL["sparse"].query_embed(query))[0]
        res = c.query_points(
            LOCAL_KB_COLLECTION,
            prefetch=[
                models.Prefetch(query=dv.tolist(), using="dense", limit=40),
                models.Prefetch(query=models.SparseVector(indices=sv.indices.tolist(), values=sv.values.tolist()), using="bm25", limit=40),
            ],
            query=models.FusionQuery(fusion=models.Fusion.RRF),
            limit=max(top_k * 4, 20),
            with_payload=True,
        ).points
        pref = [d.lower() for d in (preferred_docs or [])]
        q_set = set(_tokens(query))
        scored = []
        for rank, pt in enumerate(res):
            pl = pt.payload or {}
            sc = 1.0 / (rank + 3)
            doc = str(pl.get("document", "")).lower()
            if any(pd and doc.startswith(pd) and not doc[len(pd):len(pd) + 1].isdigit() for pd in pref):
                sc += 0.3
            body = Counter(_tokens(str(pl.get("text", ""))))
            sc += 0.01 * sum(min(2, body[t]) for t in q_set)
            scored.append((sc, pt, pl))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            {
                "point_id": str(pt.id),
                "score": round(sc, 4),
                "reference_id": pl.get("reference_id", ""),
                "document": pl.get("document", ""),
                "priority": pl.get("priority", ""),
                "area": pl.get("area", ""),
                "source_path": pl.get("source_path", ""),
                "pdf_page": pl.get("pdf_page"),
                "clause": pl.get("clause", ""),
                "kind": pl.get("kind", ""),
                "text": pl.get("text", ""),
            }
            for sc, pt, pl in scored[:top_k]
        ]

    def health(self) -> dict[str, Any]:
        if not self._remote_ok():
            c = self._local()
            if c is not None:
                return {
                    "ok": True,
                    "mode": "local",
                    "url": str(LOCAL_KB_PATH),
                    "collection": LOCAL_KB_COLLECTION,
                    "points_count": c.count(LOCAL_KB_COLLECTION).count,
                }
        try:
            info = self.client.get_collection(self.collection_name)
            return {
                "ok": True,
                "url": self.url,
                "collection": self.collection_name,
                "points_count": info.points_count or 0,
            }
        except Exception as exc:
            return {
                "ok": False,
                "url": self.url,
                "collection": self.collection_name,
                "points_count": 0,
                "error": str(exc),
            }

    def list_reference_documents(self, limit_scan: int = 5000) -> list[dict[str, Any]]:
        """Sample unique reference documents & page counts from the KB (excluding 08_nh753b_*)."""
        docs: dict[str, dict[str, Any]] = {}
        try:
            pts, _ = self.client.scroll(
                self.collection_name,
                scroll_filter=models.Filter(
                    must_not=[
                        models.FieldCondition(
                            key="source_path",
                            match=models.MatchText(text="08_nh753b_project_evidence"),
                        )
                    ]
                ),
                limit=limit_scan,
                with_payload=["reference_id", "document", "priority", "area", "source_path", "expected_pages"],
            )
            for p in pts:
                pl = p.payload or {}
                doc = str(pl.get("document") or "").strip()
                if not doc or doc in docs:
                    continue
                docs[doc] = {
                    "reference_id": pl.get("reference_id", ""),
                    "document": doc,
                    "priority": pl.get("priority", ""),
                    "area": pl.get("area", ""),
                    "source_path": pl.get("source_path", ""),
                    "expected_pages": pl.get("expected_pages", 0),
                }
        except Exception:
            return []
        return sorted(docs.values(), key=lambda x: (x["area"], x["document"]))

    def search(
        self,
        query: str,
        top_k: int = 6,
        preferred_docs: list[str] | None = None,
        exclude_project_evidence: bool = True,
        candidate_limit: int = 40,
    ) -> list[dict[str, Any]]:
        """Search standards chunks using Qdrant MatchText candidates + relevance & priority re-ranking."""
        q_clean = re.sub(r"\s+", " ", query).strip()
        if not q_clean:
            return []
        if preferred_docs is None:
            preferred_docs = infer_codes(q_clean)
        if not self._remote_ok():
            return self._search_local(q_clean, top_k, preferred_docs)

        must_not: list[models.FieldCondition] = []
        if exclude_project_evidence:
            must_not.append(
                models.FieldCondition(
                    key="source_path",
                    match=models.MatchText(text="08_nh753b_project_evidence"),
                )
            )

        q_toks = _tokens(q_clean)
        # Build phrase + key-term probes so Qdrant finds both exact phrases and multi-term matches
        probes: list[str] = []
        if len(q_toks) <= 3:
            probes.append(q_clean)
        else:
            probes.append(" ".join(q_toks[:2]))
            probes.append(" ".join(q_toks[:3]))
            for t in q_toks:
                if len(t) >= 5 or any(ch.isdigit() for ch in t) or ":" in t:
                    if t not in probes:
                        probes.append(t)
                        if len(probes) >= 5:
                            break
        if preferred_docs:
            for pd in preferred_docs[:2]:
                if pd and pd not in probes:
                    probes.append(pd)

        seen_ids: set[str] = set()
        candidates: list[dict[str, Any]] = []
        for probe in probes:
            flt = models.Filter(
                must=[models.FieldCondition(key="text", match=models.MatchText(text=probe))],
                must_not=must_not or None,
            )
            try:
                pts, _ = self.client.scroll(
                    self.collection_name,
                    scroll_filter=flt,
                    limit=candidate_limit,
                    with_payload=True,
                )
            except Exception:
                continue
            for pt in pts:
                pid = str(pt.id)
                if pid in seen_ids:
                    continue
                seen_ids.add(pid)
                pl = pt.payload or {}
                candidates.append({"point_id": pid, **pl})

        if not candidates:
            return []

        q_set = set(q_toks)
        pref_set = {d.lower() for d in (preferred_docs or [])}

        scored: list[tuple[float, dict[str, Any]]] = []
        for item in candidates:
            txt = str(item.get("text") or "")
            doc = str(item.get("document") or "")
            area = str(item.get("area") or "")
            src_path = str(item.get("source_path") or "").lower()
            prio = str(item.get("priority") or "")

            body_toks = Counter(_tokens(f"{doc} {area} {txt}"))
            overlap = sum(min(2, body_toks[t]) for t in q_set)
            if overlap == 0:
                continue
            score = float(overlap) / max(1.0, len(q_set) ** 0.5)

            # Circular / MoRTH / IRC precedence weighting
            if "nhai-" in src_path or "morth-" in src_path:
                score += 0.45
            if prio.lower() == "core":
                score += 0.35
            if any(pd in doc.lower() for pd in pref_set):
                score += 0.65
            if q_clean.lower() in txt.lower():
                score += 0.8
            # Down-rank front-matter / committee member tables unless explicitly requested
            if "superintending engineer" in txt.lower() and "committee" not in q_clean.lower():
                score -= 0.8

            scored.append((score, item))

        scored.sort(key=lambda x: x[0], reverse=True)
        out: list[dict[str, Any]] = []
        for sc, item in scored[:top_k]:
            out.append(
                {
                    "point_id": item["point_id"],
                    "score": round(sc, 4),
                    "reference_id": item.get("reference_id", ""),
                    "document": item.get("document", ""),
                    "priority": item.get("priority", ""),
                    "area": item.get("area", ""),
                    "source_path": item.get("source_path", ""),
                    "pdf_page": item.get("pdf_page"),
                    "kind": item.get("kind", ""),
                    "text": item.get("text", ""),
                }
            )
        return out
