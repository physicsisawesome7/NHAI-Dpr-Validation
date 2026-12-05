from __future__ import annotations

import json
import os
import re
from typing import Any

from dotenv import load_dotenv
import httpx

from .models import ConsistencyObservation, SourceRef

DEFAULT_BASE_URL = "https://opencode.ai/zen/go/v1"
DEFAULT_TEXT_MODEL = "deepseek-v4.1-flash"


def _collect_doc_headers(docs: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    snippets: list[dict[str, str]] = []
    for doc_name, data in sorted(docs.items()):
        parts: list[str] = []
        for ch in data.get("chunks", [])[:5]:
            txt = ch.get("text", "").strip()
            if txt:
                parts.append(txt[:450])
        if not parts:
            for tbl in data.get("tables", [])[:2]:
                sec = tbl.get("section_path", "")
                if sec:
                    parts.append(sec[:300])
        if parts:
            snippets.append(
                {
                    "doc_name": doc_name,
                    "doc_type": data.get("doc_type", ""),
                    "excerpt": "\n---\n".join(parts)[:1500],
                }
            )
    return snippets


_SCOPE_SCHEMA = {
    "type": "object",
    "properties": {
        "contradictions": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "severity": {"type": "string", "enum": ["Critical", "Major", "Minor", "Advisory"]},
                    "title": {"type": "string"},
                    "description": {"type": "string"},
                    "doc_a": {"type": "string"},
                    "quote_a": {"type": "string"},
                    "doc_b": {"type": "string"},
                    "quote_b": {"type": "string"},
                    "suggested_action": {"type": "string"},
                },
                "required": ["severity", "title", "description", "doc_a", "quote_a", "doc_b", "quote_b", "suggested_action"],
            },
        }
    },
    "required": ["contradictions"],
}


def _page_of(doc: dict[str, Any], quote: str) -> str:
    """Page / slide / sheet on which a verified quote appears, so the finding links to its evidence."""
    from src.llm.verify import find_quote, norm

    q = norm(quote)
    items = list(doc.get("chunks", [])) + list(doc.get("tables", []))
    for it in items:  # exact containment first
        if q and q in norm(str(it.get("text") or it.get("markdown") or "")):
            return str(it.get("page_or_sheet", ""))
    for it in items:
        if find_quote(quote, str(it.get("text") or it.get("markdown") or ""))[0]:
            return str(it.get("page_or_sheet", ""))
    return ""


def check_semantic_scope_with_ai(
    project_id: str,
    docs: dict[str, dict[str, Any]],
) -> list[ConsistencyObservation]:
    """Gemini compares document headers for copy-paste scope contradictions; every quote is verified."""
    from src.llm import gateway
    from src.llm.verify import find_quote

    if not gateway.available() or len(docs) < 2:
        return []
    snippets = _collect_doc_headers(docs)
    if len(snippets) < 2:
        return []
    prompt = (
        "Compare ONLY the document header/intro excerpts below from one highway DPR.\n"
        "Report concrete contradictions in: highway number (e.g. NH-20 vs NH-753B), corridor/section name, "
        "lane configuration (2/4/6-lane), mode (HAM/EPC/BOT), or the IRC manual cited.\n"
        "quote_a and quote_b must be copied verbatim from the excerpt of doc_a and doc_b. "
        "Report only contradictions explicitly visible in the excerpts; otherwise return an empty list.\n\n"
        f"EXCERPTS:\n{json.dumps(snippets, ensure_ascii=False, indent=2)}"
    )
    try:
        res = gateway.generate(prompt, schema=_SCOPE_SCHEMA, max_tokens=3000, task="suite1:scope")
    except gateway.LLMUnavailable:
        return []
    by_doc = {sn["doc_name"]: sn["excerpt"] for sn in snippets}
    obs: list[ConsistencyObservation] = []
    for item in (res.data or {}).get("contradictions", []):
        da, db = item.get("doc_a", ""), item.get("doc_b", "")
        ok_a = find_quote(item.get("quote_a", ""), by_doc.get(da, ""))[0]
        ok_b = find_quote(item.get("quote_b", ""), by_doc.get(db, ""))[0]
        if not (ok_a and ok_b):
            continue  # unverifiable model output never reaches the officer
        sev = item.get("severity", "Major")
        obs.append(
            ConsistencyObservation(
                obs_id=f"S1-AI-{len(obs) + 1:02d}",
                suite="Suite 1: Scope & Code Consistency",
                severity=sev if sev in {"Critical", "Major", "Minor", "Advisory"} else "Major",
                title=item.get("title", "Cross-document scope contradiction"),
                description=item.get("description", "") + f" [AI-assisted ({res.model}); both quotes verified verbatim]",
                evidence_a=SourceRef(doc_name=da, page_or_sheet=_page_of(docs.get(da, {}), item.get("quote_a", "")),
                                     raw_value=item.get("quote_a", "")),
                evidence_b=SourceRef(doc_name=db, page_or_sheet=_page_of(docs.get(db, {}), item.get("quote_b", "")),
                                     raw_value=item.get("quote_b", "")),
                suggested_action=item.get("suggested_action", "Reconcile project scope across documents."),
            )
        )
    return obs
