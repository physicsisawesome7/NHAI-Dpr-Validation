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


def check_semantic_scope_with_ai(
    project_id: str,
    docs: dict[str, dict[str, Any]],
) -> list[ConsistencyObservation]:
    """Use OpenCode Go LLM strictly on short doc headers/intros to catch copy-paste scope errors."""
    load_dotenv(".env")
    api_key = os.environ.get("OPENCODE_API_KEY", "").strip()
    if not api_key or len(docs) < 2:
        return []

    snippets = _collect_doc_headers(docs)
    if len(snippets) < 2:
        return []

    prompt = (
        "You are auditing highway DPR documents for cross-document scope/copy-paste contradictions.\n"
        "Compare ONLY the provided document header/intro excerpts below.\n"
        "Look for concrete contradictions in: highway number (e.g. NH-20 vs NH-753B), project corridor name, "
        "lane configuration (2-lane vs 4-lane vs 6-lane), contract mode (HAM vs EPC), or cited IRC manual.\n"
        "Return strict JSON: {\"contradictions\": [{\"severity\": \"Critical|Major|Minor\", "
        "\"title\": str, \"description\": str, \"doc_a\": str, \"quote_a\": str, "
        "\"doc_b\": str, \"quote_b\": str, \"suggested_action\": str}]}.\n"
        "Only report explicit contradictions clearly visible in the excerpts. If none, return {\"contradictions\": []}.\n\n"
        f"EXCERPTS:\n{json.dumps(snippets, ensure_ascii=False, indent=2)}"
    )

    base_url = os.environ.get("OPENCODE_BASE_URL", DEFAULT_BASE_URL).rstrip("/")
    model = os.environ.get("OPENCODE_TEXT_MODEL", DEFAULT_TEXT_MODEL).strip()
    try:
        resp = httpx.post(
            f"{base_url}/chat/completions",
            headers={
                "Authorization": f"Bearer {api_key}",
                "x-opencode-session": f"nhai-consistency-{project_id}",
            },
            json={
                "model": model,
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0.0,
                "max_tokens": 2500,
                "reasoning_effort": "low",
                "response_format": {"type": "json_object"},
            },
            timeout=60.0,
        )
        resp.raise_for_status()
        content = resp.json()["choices"][0]["message"].get("content", "") or "{}"
        m = re.search(r"\{.*\}", content, re.DOTALL)
        parsed = json.loads(m.group(0) if m else content)
    except Exception:
        return []

    obs: list[ConsistencyObservation] = []
    for idx, item in enumerate(parsed.get("contradictions", []), start=1):
        sev = item.get("severity", "Major")
        if sev not in {"Critical", "Major", "Minor", "Advisory"}:
            sev = "Major"
        obs.append(
            ConsistencyObservation(
                obs_id=f"S1-AI-{idx:02d}",
                suite="Suite 1: Scope & Code Consistency",
                severity=sev,
                title=item.get("title", "Cross-document scope contradiction"),
                description=item.get("description", ""),
                evidence_a=SourceRef(
                    doc_name=item.get("doc_a", "Unknown"),
                    raw_value=item.get("quote_a", ""),
                ),
                evidence_b=SourceRef(
                    doc_name=item.get("doc_b", "Unknown"),
                    raw_value=item.get("quote_b", ""),
                ),
                suggested_action=item.get("suggested_action", "Reconcile project scope across documents."),
            )
        )
    return obs
