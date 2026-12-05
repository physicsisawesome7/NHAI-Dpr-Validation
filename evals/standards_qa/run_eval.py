"""Standards Q&A evaluation: retrieval hit@k, verified grounded answers, closed-book baseline.

    python -m evals.standards_qa.run_eval            # uses the local KB + Vertex Gemini (ADC)
    python -m evals.standards_qa.run_eval --k 8

Scoring
  retrieval hit@k   the expected code (and page +-1 when given) is among the top-k passages
  grounded correct  answer verified against a passage AND the value matches the accepted regex
  grounded wrong    a verified answer whose value does not match (the harmful case)
  withheld          no verified answer (abstained or failed verification) - safe but unhelpful
  closed-book       the same model with no passages; correct if the value matches

Writes evals/standards_qa/results.json and results.md.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path

from src.dpr_validate.kb_client import StandardsKBClient
from src.llm import gateway
from src.llm.grounded import grounded_answer

HERE = Path(__file__).resolve().parent

_CB_SCHEMA = {"type": "object", "properties": {"value": {"type": "string"}, "answer": {"type": "string"}},
              "required": ["value", "answer"]}


def _hit(passages, item, k):
    if not item.get("doc"):
        return None
    for p in passages[:k]:
        if p.get("document") != item["doc"]:
            continue
        if item.get("page") is None or abs(int(p.get("pdf_page") or 0) - item["page"]) <= 1:
            return True
    return False


def _match(item, value: str, answer: str) -> bool:
    return bool(re.search(item["accept"], f"{value} || {answer}", re.I))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--k", type=int, default=8)
    args = ap.parse_args()
    items = json.loads((HERE / "questions.json").read_text(encoding="utf-8"))["items"]
    kb = StandardsKBClient()
    print("KB:", kb.health())
    print("LLM:", gateway.status().get("models"))
    rows = []
    for it in items:
        t0 = time.time()
        ps = kb.search(it["q"], top_k=args.k)
        ret_ms = int((time.time() - t0) * 1000)
        g = grounded_answer(it["q"], ps)
        cb = gateway.generate(
            it["q"] + "\nAnswer from your knowledge of Indian IRC/MoRTH codes. 'value' is the short figure with units.",
            schema=_CB_SCHEMA, max_tokens=400, task="standards_qa_closed_book",
        )
        cbd = cb.data if isinstance(cb.data, dict) else {}
        answerable = it.get("answerable", True)
        if answerable:
            g_ok = g["verified"] and _match(it, g["value"], g["answer"])
            g_wrong = g["verified"] and not g_ok
            cb_ok = _match(it, str(cbd.get("value", "")), str(cbd.get("answer", "")))
        else:  # correct behaviour is to withhold
            g_ok, g_wrong = not g["verified"], g["verified"]
            cb_ok = None
        row = {
            "id": it["id"], "q": it["q"], "answerable": answerable,
            "hit@1": _hit(ps, it, 1), "hit@3": _hit(ps, it, 3), f"hit@{args.k}": _hit(ps, it, args.k),
            "top": [f"{p.get('document')} p.{p.get('pdf_page')}" for p in ps[:3]],
            "retrieval_ms": ret_ms,
            "grounded": {k: g[k] for k in ("verified", "value", "quote", "reason", "citation")},
            "grounded_correct": g_ok, "grounded_wrong": g_wrong,
            "cited_expected_code": (bool(g["citation"]) and g["citation"].get("document") == it["doc"]) if answerable and g_ok else None,
            "closed_book_value": cbd.get("value"), "closed_book_correct": cb_ok,
        }
        rows.append(row)
        print(f"{it['id']} hit@{args.k}={row[f'hit@{args.k}']} grounded={'OK' if g_ok else ('WRONG' if g_wrong else 'withheld')}"
              f" value={g['value']!r} cb={cbd.get('value')!r} {g['reason']}")

    ans = [r for r in rows if r["answerable"]]
    neg = [r for r in rows if not r["answerable"]]

    def rate(xs, key):
        v = [x[key] for x in xs if x[key] is not None]
        return round(sum(1 for x in v if x) / len(v), 3) if v else None

    summary = {
        "questions": len(rows), "answerable": len(ans), "unanswerable": len(neg), "k": args.k,
        "retrieval_hit@1": rate(ans, "hit@1"), "retrieval_hit@3": rate(ans, "hit@3"),
        f"retrieval_hit@{args.k}": rate(ans, f"hit@{args.k}"),
        "grounded_correct": rate(ans, "grounded_correct"),
        "grounded_wrong": rate(ans, "grounded_wrong"),
        "cited_expected_code": rate(ans, "cited_expected_code"),
        "grounded_withheld": round(sum(1 for r in ans if not r["grounded"]["verified"]) / len(ans), 3),
        "closed_book_correct": rate(ans, "closed_book_correct"),
        "abstained_on_unanswerable": rate(neg, "grounded_correct"),
        "model": gateway.vertex_models()[0] if gateway.provider() == "vertex" else gateway.provider(),
        "kb_mode": kb.mode,
    }
    (HERE / "results.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2), encoding="utf-8")
    md = ["# Standards Q&A evaluation", "", "| metric | value |", "|---|---|"]
    md += [f"| {k} | {v} |" for k, v in summary.items()]
    md += ["", "| id | hit@k | grounded | value | cited | closed-book |", "|---|---|---|---|---|---|"]
    for r in rows:
        gs = "correct" if r["grounded_correct"] and r["answerable"] else (
            "WRONG" if r["grounded_wrong"] else ("abstained (correct)" if not r["answerable"] and r["grounded_correct"] else "withheld"))
        cit = (r["grounded"].get("citation") or {})
        md.append(f"| {r['id']} | {r[f'hit@{args.k}']} | {gs} | {r['grounded']['value']} | {cit.get('document', '')} p.{cit.get('pdf_page', '')} | {r['closed_book_value']} |")
    (HERE / "results.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
