"""Grounded question answering over retrieved standards passages.

The model must answer only from the numbered passages it is given and quote
the sentence that carries the answer. The quote is then checked against the
passage text (``verify.find_quote``) and every number in the answer value
must appear in that quote. An answer that fails either check is withheld:
the officer sees "not verified" rather than an unsupported figure.
"""
from __future__ import annotations

from typing import Any

from src.llm import gateway
from src.llm.verify import find_quote, numbers, value_in_quote

_SCHEMA = {
    "type": "object",
    "properties": {
        "found": {"type": "boolean"},
        "answer": {"type": "string"},
        "value": {"type": "string"},
        "passage": {"type": "integer"},
        "quote": {"type": "string"},
    },
    "required": ["found", "answer", "value", "passage", "quote"],
}

_SYSTEM = (
    "You answer questions from Indian highway appraisal officers using ONLY the numbered passages from "
    "IRC / MoRTH / NHAI documents. If the passages do not state the answer, return found=false and leave "
    "the other fields empty. Never use outside knowledge. 'value' is the short figure or yes/no that answers "
    "the question (with units). 'quote' must be copied character for character from one passage and must "
    "contain every number in 'value'. 'passage' is that passage's number."
)


def grounded_answer(question: str, passages: list[dict[str, Any]], *, max_chars: int = 1400) -> dict[str, Any]:
    blocks = []
    for i, p in enumerate(passages, 1):
        head = f"[{i}] {p.get('document', '')} p.{p.get('pdf_page', '?')}" + (f" cl.{p['clause']}" if p.get("clause") else "")
        blocks.append(f"{head}\n{str(p.get('text', ''))[:max_chars]}")
    prompt = "PASSAGES\n\n" + "\n\n".join(blocks) + f"\n\nQUESTION: {question}"
    res = gateway.generate(prompt, system=_SYSTEM, schema=_SCHEMA, max_tokens=800, task="standards_qa")
    d = res.data if isinstance(res.data, dict) else {}
    out = {
        "found": bool(d.get("found")),
        "answer": str(d.get("answer", "")),
        "value": str(d.get("value", "")),
        "quote": str(d.get("quote", "")),
        "model": res.model,
        "latency_ms": res.latency_ms,
        "cached": res.cached,
        "verified": False,
        "citation": None,
        "reason": "",
    }
    if not out["found"]:
        out["reason"] = "model reports the passages do not answer the question"
        return out
    idx = int(d.get("passage") or 0)
    src = passages[idx - 1] if 1 <= idx <= len(passages) else None
    ok, score = find_quote(out["quote"], str(src.get("text", ""))) if src else (False, 0.0)
    if not ok:  # the model may have mis-numbered the passage
        for p in passages:
            ok, score = find_quote(out["quote"], str(p.get("text", "")))
            if ok:
                src = p
                break
    if not ok:
        out["reason"] = f"quote not found in passages (best {score:.2f})"
        return out
    if numbers(out["value"]) and not value_in_quote(out["value"], out["quote"]):
        out["reason"] = "a number in the answer is not in the quote"
        return out
    out["verified"] = True
    out["quote_score"] = round(score, 3)
    out["citation"] = {k: src.get(k) for k in ("document", "pdf_page", "clause", "source_path")}
    return out
