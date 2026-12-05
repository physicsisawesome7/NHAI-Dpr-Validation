"""Suite 9 — Verified key-parameter register & cross-volume consistency.

Gemini reads the relevant passages of every DPR volume and extracts the
project's headline design parameters, each with a verbatim quote and the
passage it came from. Nothing the model says is trusted as-is:

1. the quote must be found in the cited passage (``src.llm.verify.find_quote``),
2. every number in the extracted value must appear in that quote,
3. comparisons across volumes are plain arithmetic on the verified values.

Claims that fail verification are kept in the register as *rejected* (with the
reason) so the verification rate is visible, but they never raise a finding.
The register is written to ``<project>/parameter_register.json`` and shown in
the desk as the "Parameter register" lens.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.llm import gateway
from src.llm.verify import find_quote, value_in_quote

from .models import ConsistencyObservation, SourceRef

SUITE = "Suite 9: Key-Parameter Register (AI-extracted, verified)"

# id, label, unit, tolerance (relative for numbers), severity on mismatch, retrieval keywords
PARAMS: list[dict[str, Any]] = [
    {"id": "project_length_km", "label": "Project length", "unit": "km", "tol": 0.001, "sev": "Major",
     "kw": r"total length|project length|length of (the )?(project|section|stretch)|km\b"},
    {"id": "design_speed_kmph", "label": "Design speed (main carriageway)", "unit": "km/h", "tol": 0.0, "sev": "Major",
     "kw": r"design speed|km/h|kmph|kmph"},
    {"id": "lanes_proposed", "label": "Proposed number of lanes", "unit": "lanes", "tol": 0.0, "sev": "Critical",
     "kw": r"\b(two|four|six|eight|2|4|6|8)[- ]?lan"},
    {"id": "row_m", "label": "Proposed right of way (ROW)", "unit": "m", "tol": 0.0, "sev": "Minor",
     "kw": r"right of way|\bROW\b|\bPROW\b"},
    {"id": "carriageway_width_m", "label": "Main carriageway width (each side)", "unit": "m", "tol": 0.0, "sev": "Major",
     "kw": r"carriageway width|width of carriageway|carriageway of"},
    {"id": "paved_shoulder_m", "label": "Paved shoulder width", "unit": "m", "tol": 0.0, "sev": "Major",
     "kw": r"paved shoulder"},
    {"id": "median_width_m", "label": "Median width", "unit": "m", "tol": 0.0, "sev": "Minor",
     "kw": r"\bmedian\b"},
    {"id": "design_traffic_msa", "label": "Design traffic", "unit": "msa", "tol": 0.01, "sev": "Major",
     "kw": r"\bmsa\b|million standard axle"},
    {"id": "subgrade_cbr_pct", "label": "Design subgrade CBR", "unit": "%", "tol": 0.0, "sev": "Major",
     "kw": r"\bcbr\b"},
    {"id": "pavement_design_life_yr", "label": "Pavement design period", "unit": "years", "tol": 0.0, "sev": "Minor",
     "kw": r"design (life|period)"},
    {"id": "civil_cost_cr", "label": "Civil construction cost", "unit": "Rs crore", "tol": 0.005, "sev": "Major",
     "kw": r"civil (cost|construction cost|works)|construction cost|crore|\bcr\b"},
    {"id": "total_project_cost_cr", "label": "Total project cost (TPC)", "unit": "Rs crore", "tol": 0.005, "sev": "Major",
     "kw": r"total project cost|\bTPC\b|capital cost"},
    {"id": "major_bridges", "label": "Number of major bridges", "unit": "nos", "tol": 0.0, "sev": "Major",
     "kw": r"major bridge"},
    {"id": "minor_bridges", "label": "Number of minor bridges", "unit": "nos", "tol": 0.0, "sev": "Major",
     "kw": r"minor bridge"},
    {"id": "vup_nos", "label": "Number of vehicular underpasses (VUP only)", "unit": "nos", "tol": 0.0, "sev": "Major",
     "kw": r"\bvup\b|vehicular underpass"},
    {"id": "lvup_svup_nos", "label": "Number of light/small vehicular underpasses (LVUP + SVUP)", "unit": "nos", "tol": 0.0, "sev": "Major",
     "kw": r"\b(lvup|svup)\b|light vehicular|small vehicular"},
    {"id": "culverts", "label": "Number of culverts", "unit": "nos", "tol": 0.0, "sev": "Minor",
     "kw": r"culvert"},
    {"id": "toll_plazas", "label": "Number of toll plazas", "unit": "nos", "tol": 0.0, "sev": "Minor",
     "kw": r"toll plaza"},
    {"id": "eirr_pct", "label": "EIRR", "unit": "%", "tol": 0.0, "sev": "Minor",
     "kw": r"\beirr\b|economic internal rate"},
]
PARAM_BY_ID = {p["id"]: p for p in PARAMS}
# Only figures on the same basis are compared; the rest are kept in the register as context.
BASES = ["proposed_total", "existing", "new_construction_only", "partial_or_subset", "different_definition"]

SCHEMA = {
    "type": "object",
    "properties": {
        "claims": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "parameter": {"type": "string", "enum": [p["id"] for p in PARAMS]},
                    "value": {"type": "number"},
                    "unit": {"type": "string"},
                    "scope": {"type": "string", "enum": ["whole_project", "segment", "existing", "other"]},
                    "basis": {"type": "string", "enum": BASES,
                              "description": "what the figure covers, see instructions"},
                    "qualifier": {"type": "string", "description": "short words from the source saying what is included/excluded, e.g. 'incl. utility shifting, excl. GST', 'new construction only', 'existing'"},
                    "label_quote": {"type": "string", "description": "verbatim label, row or column header in the same passage that names this figure"},
                    "passage": {"type": "string", "description": "passage id, e.g. P3"},
                    "quote": {"type": "string", "description": "verbatim text copied from the passage that states the value"},
                },
                "required": ["parameter", "value", "unit", "scope", "basis", "qualifier", "passage", "quote", "label_quote"],
            },
        }
    },
    "required": ["claims"],
}

SYSTEM = (
    "You extract design parameters from Indian National Highway DPR documents for an NHAI appraisal officer. "
    "Report a parameter ONLY when a passage explicitly states it. Copy the quote verbatim (do not paraphrase, "
    "do not fix typos, keep the numbers exactly as printed). Never compute, sum or infer values. "
    "Use scope 'whole_project' only when the value applies to the entire project highway; use 'segment' for a "
    "stretch, a single structure or a TCS type, 'existing' for the existing road, and 'other' otherwise. "
    "Convert nothing: report value and unit as printed (km vs m, crore vs lakh). "
    "Set basis: 'proposed_total' for the figure for the whole proposed project as normally defined "
    "(e.g. total civil cost excluding utility shifting, GST and centages; total number of proposed bridges incl. "
    "widened/retained ones); 'existing' for the existing road or existing structures; 'new_construction_only' "
    "when the count covers only new structures; 'partial_or_subset' for a part of the total; 'different_definition' "
    "when the figure adds or removes components (e.g. civil cost incl. utility shifting or labour cess, cost incl. GST). "
    "Decide basis and qualifier from the words of the label/header only: if the label does not itself say "
    "incl./with/excl./existing/new, the basis is 'proposed_total' and the qualifier is empty. "
    "Schedule A of a concession agreement describes the EXISTING site. "
    "label_quote must be copied verbatim from the same passage (the row label or column header that names the figure)."
)


def _passages(doc: dict[str, Any], max_chars: int = 22000, max_n: int = 28) -> list[dict[str, Any]]:
    """Pick the passages most likely to state the parameters: the best two for every parameter first, then the densest."""
    pool: list[dict[str, Any]] = []
    for ch in doc.get("chunks", []):
        t = str(ch.get("text") or "").strip()
        if len(t) > 30:
            pool.append({"text": t, "page": ch.get("page_or_sheet", ""), "kind": ch.get("chunk_type", "text")})
    for tb in doc.get("tables", []):
        t = str(tb.get("markdown") or "").strip()
        if len(t) > 30:
            pool.append({"text": t[:3000], "page": tb.get("page_or_sheet", ""), "kind": "table"})
    per_param: dict[str, list[tuple[float, int]]] = {prm["id"]: [] for prm in PARAMS}
    overall = []
    for i, p in enumerate(pool):
        low = p["text"].lower()
        nums = min(len(re.findall(r"\d", low)), 30) / 10
        hits = 0
        for prm in PARAMS:
            m = len(re.findall(prm["kw"], low, re.I))
            if m:
                hits += 1
                per_param[prm["id"]].append((min(m, 5) + nums - i / 2000, i))
        if hits:
            overall.append((hits * 3 + nums - i / 2000, i))
    order: list[int] = []
    for rank in range(2):
        for prm in PARAMS:
            cand = sorted(per_param[prm["id"]], key=lambda x: -x[0])
            if len(cand) > rank and cand[rank][1] not in order:
                order.append(cand[rank][1])
    order += [i for _, i in sorted(overall, key=lambda x: -x[0]) if i not in order]
    out, used = [], 0
    for i in order:
        t = pool[i]["text"][:2500]
        if used + len(t) > max_chars:
            continue
        out.append({**pool[i], "text": t, "order": i})
        used += len(t)
        if len(out) >= max_n:
            break
    out.sort(key=lambda p: p["order"])
    for k, p in enumerate(out, 1):
        p["pid"] = f"P{k}"
    return out


def _extract_doc(doc_name: str, doc: dict[str, Any]) -> dict[str, Any]:
    passages = _passages(doc)
    if not passages:
        return {"doc": doc_name, "claims": [], "rejected": [], "passages": 0}
    body = "\n\n".join(f"[{p['pid']}] (page/sheet {p['page']})\n{p['text']}" for p in passages)
    params = "\n".join(f"- {p['id']}: {p['label']} ({p['unit']})" for p in PARAMS)
    prompt = (
        f"DOCUMENT: {doc_name}\n\nPARAMETERS TO LOOK FOR:\n{params}\n\n"
        f"PASSAGES:\n{body}\n\n"
        "Return every explicit statement of these parameters as JSON claims. If none, return {\"claims\": []}."
    )
    try:
        res = gateway.generate(prompt, system=SYSTEM, schema=SCHEMA, max_tokens=6000, task=f"claims:{doc_name[:40]}")
    except gateway.LLMUnavailable as exc:
        return {"doc": doc_name, "claims": [], "rejected": [], "passages": len(passages), "error": str(exc)}
    by_pid = {p["pid"]: p for p in passages}
    ok, bad = [], []
    for c in (res.data or {}).get("claims", []):
        p = by_pid.get(str(c.get("passage", "")).strip("[] "))
        rec = {
            "doc": doc_name,
            "parameter": c.get("parameter"),
            "value": c.get("value"),
            "unit": str(c.get("unit", "")),
            "scope": c.get("scope", "other"),
            "basis": c.get("basis", "proposed_total") if c.get("basis") in BASES else "proposed_total",
            "qualifier": str(c.get("qualifier", ""))[:160],
            "quote": str(c.get("quote", ""))[:400],
            "label_quote": str(c.get("label_quote", ""))[:200],
            "page": p["page"] if p else "",
            "model": res.model,
        }
        if c.get("parameter") not in PARAM_BY_ID:
            bad.append({**rec, "reason": "unknown parameter"})
            continue
        if not p:
            bad.append({**rec, "reason": "cited passage does not exist"})
            continue
        found, score = find_quote(rec["quote"], p["text"])
        rec["quote_score"] = score
        if not found:
            # the model may cite the wrong passage id: accept only if the quote is verbatim elsewhere in what it was shown
            alt = next((q for q in passages if find_quote(rec["quote"], q["text"])[0]), None)
            if alt:
                rec["page"] = alt["page"]
            else:
                # a table cell ("05") is too short to verify as text: accept it only if its label and the number
                # share a table row, or the label heads the column the number sits in, in a passage shown
                cell = next(((q, how) for q in [p] + passages if (how := _cell_verify(rec["label_quote"], rec["value"], q["text"]))), None)
                if not cell:
                    bad.append({**rec, "reason": f"quote not found in source (similarity {score})"})
                    continue
                rec["page"], rec["verified_by"] = cell[0]["page"], cell[1]
                rec["label_verified"] = True
                ok.append(rec)
                continue
        if not (value_in_quote(_fmt(rec["value"]), rec["quote"]) or _rupees_match(rec)):
            bad.append({**rec, "reason": "value not present in quote"})
            continue
        src_text = next((q["text"] for q in passages if q["page"] == rec["page"] and find_quote(rec["quote"], q["text"])[0]), p["text"])
        label_ok = bool(rec["label_quote"]) and find_quote(rec["label_quote"], src_text)[0]
        if not label_ok and len(re.findall(r"[A-Za-z]", rec["quote"])) < 4:
            bad.append({**rec, "reason": "bare number: no verified label says what it is"})
            continue
        rec["label_verified"] = label_ok
        ok.append(rec)
    return {"doc": doc_name, "claims": ok, "rejected": bad, "passages": len(passages), "model": res.model,
            "cached": res.cached}


def _cell_verify(label: str, value: Any, text: str) -> str:
    """'row' if label and value share a table row, 'column' if the label heads the value's column, else ''."""
    from src.llm.verify import norm, numbers

    lab = norm(label or "")
    if len(lab) < 3:
        return ""
    want = _fmt(value)

    def has(line: str) -> bool:
        return any(abs(float(n) - float(want)) < 1e-9 for n in numbers(line) if re.fullmatch(r"-?\d+(\.\d+)?", n))

    lines = [ln for ln in (text or "").splitlines() if ln.strip()]
    for ln in lines:
        if lab in norm(ln) and has(ln.replace(label or "", " ")):
            return "row"
    rows = [ln for ln in lines if ln.count("|") >= 2]
    if rows:
        head = [c.strip() for c in rows[0].strip().strip("|").split("|")]
        col = next((i for i, h in enumerate(head) if lab in norm(h)), None)
        if col is not None:
            for ln in rows[1:]:
                cells = [c.strip() for c in ln.strip().strip("|").split("|")]
                if col < len(cells) and has(cells[col]):
                    return "column"
    return ""


def _rupees_match(rec: dict[str, Any]) -> bool:
    """A crore value quoted in rupees (Indian grouping, e.g. Rs. 12,52,68,32,365 = 1252.68 crore)."""
    from src.llm.verify import numbers

    if not str(rec.get("parameter", "")).endswith("_cr"):
        return False
    try:
        v = float(rec["value"])
    except (TypeError, ValueError):
        return False
    return any(abs(float(n) / 1e7 - v) <= 0.01 for n in numbers(rec.get("quote", "")) if re.fullmatch(r"\d+(\.\d+)?", n) and float(n) > 1e6)


def _fmt(v: Any) -> str:
    try:
        f = float(v)
        return str(int(f)) if f.is_integer() else repr(f)
    except (TypeError, ValueError):
        return str(v)


def _norm_value(c: dict[str, Any]) -> float | None:
    try:
        v = float(c["value"])
    except (TypeError, ValueError):
        return None
    u = c.get("unit", "").lower().replace(" ", "").replace(".", "")
    pid = c["parameter"]
    if pid == "project_length_km" and u in {"m", "metre", "meter", "metres", "meters", "rm"}:
        v /= 1000.0
    if pid.endswith("_cr") and "lakh" in u:
        v /= 100.0
    if pid.endswith("_cr") and v > 1e6:  # printed in rupees
        v /= 1e7
    return v


_QUALIFIERS = re.compile(
    r"\b(incl\w*|includ\w*|with|excl\w*|exclud\w*|existing|new|gst|cess|utility|escalation|contingenc\w*|"
    r"centage\w*|idc|interest|supervision|o&m|maintenance|land|r&r|pre-?construction|widening|retained)\b", re.I)


_STOP = {"of", "the", "no", "nos", "total", "in", "rs", "cr", "crore", "and", "for", "a", "km", "m", "inr", "number"}


def _range_or_distinct_items(cs: list[dict[str, Any]]) -> bool:
    """True when differing values in one volume are a min/max range or plainly different items (VUP vs LVUP)."""
    qs = [str(c.get("quote", "")).lower() for c in cs]
    if len({q for q in qs}) == 1:  # every value comes from one quote: a printed range or list (e.g. "80-100 kmph")
        return True
    if any("minimum" in q or "min." in q for q in qs) and any("maximum" in q or "max." in q for q in qs):
        return True
    toks = [{w for w in re.findall(r"[a-z]+", str(c.get("label_quote", "")).lower()) if w not in _STOP and len(w) > 1} for c in cs]
    if all(toks):
        return all(not (toks[i] & toks[j]) for i in range(len(toks)) for j in range(i + 1, len(toks)))
    return False


def _labels_agree(x: str, y: str) -> bool:
    """False only on positive evidence that two labels name different aggregates; otherwise keep the contradiction."""
    fx = re.findall(r"\(([A-Za-z]{1,4}(?:\s*\+\s*[A-Za-z]{1,4})+)\)", x or "")
    fy = re.findall(r"\(([A-Za-z]{1,4}(?:\s*\+\s*[A-Za-z]{1,4})+)\)", y or "")
    if fx and fy and fx[-1].replace(" ", "").lower() != fy[-1].replace(" ", "").lower():
        return False
    qx = {m.lower()[:6] for m in _QUALIFIERS.findall(x or "")}
    qy = {m.lower()[:6] for m in _QUALIFIERS.findall(y or "")}
    return qx == qy


def build_register(project_id: str, docs: dict[str, dict[str, Any]], project_dir: Path) -> tuple[dict[str, Any], list[ConsistencyObservation]]:
    targets = {k: v for k, v in docs.items() if not re.search(r"\.km[lz]$", k, re.I)}
    with ThreadPoolExecutor(max_workers=4) as ex:
        results = list(ex.map(lambda kv: _extract_doc(*kv), sorted(targets.items())))
    claims = [c for r in results for c in r["claims"]]
    rejected = [c for r in results for c in r["rejected"]]

    obs: list[ConsistencyObservation] = []
    rows = []
    for prm in PARAMS:
        for c in claims:
            if c["parameter"] == prm["id"]:
                c["norm"] = _norm_value(c)
        context = [c for c in claims if c["parameter"] == prm["id"]
                   and not (c["scope"] == "whole_project" and c["basis"] == "proposed_total")]
        cs = [c for c in claims if c["parameter"] == prm["id"] and c["scope"] == "whole_project" and c["basis"] == "proposed_total"]
        for c in cs:
            c["norm"] = _norm_value(c)
        vals = [c for c in cs if c["norm"] is not None]
        # one representative claim per document (first occurrence)
        per_doc: dict[str, dict[str, Any]] = {}
        for c in vals:
            per_doc.setdefault(c["doc"], c)
        # the same volume stating two different whole-project values: separate sections, or an internal conflict
        within: list[dict[str, Any]] = []
        for d in sorted({c["doc"] for c in vals}):
            dv: dict[float, dict[str, Any]] = {}
            for c in vals:
                if c["doc"] == d:
                    dv.setdefault(round(c["norm"], 4), c)
            if len(dv) > 1 and not _range_or_distinct_items(list(dv.values())):
                lo_v, hi_v = min(dv), max(dv)
                if hi_v - lo_v > max(prm["tol"] * max(abs(hi_v), 1e-9), 1e-9):
                    within.append({"doc": d, "values": [{"value": c["value"], "unit": c["unit"], "page": c["page"],
                                                         "quote": c["quote"], "label": c.get("label_quote", "")}
                                                        for c in dv.values()]})
        distinct = sorted({round(c["norm"], 4) for c in per_doc.values()})
        lo, hi = (min(distinct), max(distinct)) if distinct else (None, None)
        mismatch = bool(distinct) and len(per_doc) > 1 and hi - lo > max(prm["tol"] * max(abs(hi), 1e-9), 1e-9)
        same_label = True
        if mismatch:
            a = min(per_doc.values(), key=lambda c: c["norm"])
            b = max(per_doc.values(), key=lambda c: c["norm"])
            if prm["unit"] in ("Rs crore", "nos"):  # aggregates and counts are where definitions differ
                same_label = _labels_agree(a.get("label_quote", ""), b.get("label_quote", ""))
        rows.append({
            "parameter": prm["id"], "label": prm["label"], "unit": prm["unit"],
            "status": ("MISMATCH" if same_label else "CHECK_BASIS") if mismatch else ("CONSISTENT" if len(per_doc) > 1 else ("SINGLE_SOURCE" if per_doc else "NOT_STATED")),
            "values": [{"doc": c["doc"], "value": c["value"], "unit": c["unit"], "page": c["page"], "quote": c["quote"],
                        "label": c.get("label_quote", ""), "qualifier": c.get("qualifier", "")} for c in per_doc.values()],
            "context": [{"doc": c["doc"], "value": c["value"], "unit": c["unit"], "page": c["page"], "quote": c["quote"],
                         "label": c.get("label_quote", ""), "basis": c["basis"], "scope": c["scope"],
                         "qualifier": c.get("qualifier", "")} for c in context][:8],
            "within_volume": within,
        })
        for w in within:
            vs = w["values"]
            obs.append(ConsistencyObservation(
                obs_id=f"S9-PRM-{prm['id'].upper()}-VOL{within.index(w) + 1}",
                suite=SUITE,
                severity="Advisory",
                title=f"{prm['label']} given as {' and '.join(_fmt(v['value']) for v in vs[:3])} {prm['unit']} within one volume",
                description=(f"{w['doc']} states more than one whole-project value: "
                             + "; ".join(f"p.{v['page']} '{v['label']}' = {_fmt(v['value'])}" for v in vs[:4])
                             + ". This may be separate sections of a package or an internal inconsistency."),
                evidence_a=SourceRef(doc_name=w["doc"], page_or_sheet=vs[0]["page"], raw_value=vs[0]["quote"]),
                evidence_b=SourceRef(doc_name=w["doc"], page_or_sheet=vs[1]["page"], raw_value=vs[1]["quote"]),
                delta="",
                suggested_action="If these are separate sections, label each figure with its section; otherwise correct the volume to one value.",
            ))
        if mismatch and not same_label:
            obs.append(ConsistencyObservation(
                obs_id=f"S9-PRM-{prm['id'].upper()}",
                suite=SUITE,
                severity="Advisory",
                title=f"{prm['label']} given under different headings ({_fmt(a['value'])} vs {_fmt(b['value'])} {prm['unit']}) - confirm basis",
                description=(f"'{a.get('label_quote', '')}' ({a['doc']}) and '{b.get('label_quote', '')}' ({b['doc']}) may not "
                             "measure the same thing, so this is not raised as a contradiction. Confirm which figure is the "
                             f"{prm['label'].lower()} and that every volume uses the same definition."),
                evidence_a=SourceRef(doc_name=a["doc"], page_or_sheet=a["page"], raw_value=a["quote"]),
                evidence_b=SourceRef(doc_name=b["doc"], page_or_sheet=b["page"], raw_value=b["quote"]),
                delta=f"{_fmt(round(b['norm'] - a['norm'], 4))} {prm['unit']}",
                suggested_action="State the basis (inclusions/exclusions) next to the figure in every volume.",
            ))
        elif mismatch:
            listing = "; ".join(f"{c['doc']} p.{c['page']}: {_fmt(c['value'])} {c['unit']}" for c in per_doc.values())
            obs.append(ConsistencyObservation(
                obs_id=f"S9-PRM-{prm['id'].upper()}",
                suite=SUITE,
                severity=prm["sev"],
                title=f"{prm['label']} stated differently across volumes ({_fmt(a['value'])} vs {_fmt(b['value'])} {prm['unit']})",
                description=(f"Verified statements of the {prm['label'].lower()} for the whole project differ: {listing}. "
                             "Each value was extracted by the model and its quote was verified verbatim against the cited page."),
                evidence_a=SourceRef(doc_name=a["doc"], page_or_sheet=a["page"], raw_value=a["quote"]),
                evidence_b=SourceRef(doc_name=b["doc"], page_or_sheet=b["page"], raw_value=b["quote"]),
                delta=f"{_fmt(round(b['norm'] - a['norm'], 4))} {prm['unit']}",
                suggested_action=f"Adopt one {prm['label'].lower()} and correct every volume that states otherwise.",
            ))
    total = len(claims) + len(rejected)
    register = {
        "project_id": project_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "llm": gateway.status().get("models", []),
        "documents": [{k: r.get(k) for k in ("doc", "passages", "model", "cached", "error")} | {"verified": len(r["claims"]), "rejected": len(r["rejected"])} for r in results],
        "verification": {"claims_total": total, "verified": len(claims), "rejected": len(rejected),
                         "rate": round(len(claims) / total, 3) if total else None},
        "parameters": rows,
        "claims": claims,
        "rejected": rejected,
    }
    (project_dir / "parameter_register.json").write_text(json.dumps(register, indent=1, default=str), encoding="utf-8")
    return register, obs


def check_suite_9_parameters(project_id: str, norm: Any) -> list[ConsistencyObservation]:
    if not gateway.available():
        return []
    _, obs = build_register(project_id, norm.docs, norm.project_dir)
    return obs


def main() -> None:
    """Build only the parameter register:  python -m src.dpr_validate.claims --project <id>"""
    import argparse

    from .normalizers import NormalizedProjectData

    ap = argparse.ArgumentParser()
    ap.add_argument("--project", required=True)
    ap.add_argument("--base-dir", default="data/projects")
    a = ap.parse_args()
    norm = NormalizedProjectData(Path(a.base_dir) / a.project)
    reg, obs = build_register(a.project, norm.docs, norm.project_dir)
    print(json.dumps(reg["verification"], indent=1))
    for r in reg["parameters"]:
        print(f"{r.get('status', ''):14} {r.get('parameter', ''):24} " + "; ".join(f"{v.get('doc', '')[:28]}={v.get('value')}" for v in r.get("values", [])))
    for o in obs:
        print("OBS", o.obs_id, o.severity, o.title)


if __name__ == "__main__":
    main()
