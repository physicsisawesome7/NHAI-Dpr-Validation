"""Appraisal Desk API: the workflow layer behind ``web/desk``.

Adds what the officer workflow needs on top of the validation engine:
project particulars, review decisions with an audit trail (bulk, severity
re-classification, referral to a domain expert), archived revisions of the
consistency report so a resubmission can be compared with the last one, and
carry-forward of officer decisions when the audit is re-run.
"""
from __future__ import annotations

import json
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from src.api import server as srv

router = APIRouter(prefix="/api/desk", tags=["desk"])

REVIEW_STATUSES = {
    "PENDING_OFFICER_REVIEW",
    "CONFIRMED_BY_OFFICER",
    "DISMISSED_BY_OFFICER",
    "REFERRED_TO_EXPERT",
}
SEVERITIES = {"Critical", "Major", "Minor", "Advisory"}
META_FIELDS = {
    "nh_number", "section", "state", "length_km", "lanes", "mode", "stage",
    "revision", "consultant", "piu", "ro", "notes",
    "decision", "decision_note", "decision_by", "decision_at",
}


def _proj_dir(pid: str) -> Path:
    d = srv.PROJECTS_DIR / srv.slugify_project_id(pid)
    if not d.exists():
        raise HTTPException(status_code=404, detail=f"Project '{pid}' not found")
    return d


def _read_json(p: Path, default: Any) -> Any:
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return default


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _summary(rep: dict[str, Any]) -> dict[str, Any]:
    obs = rep.get("observations", [])
    sev: dict[str, int] = {k: 0 for k in SEVERITIES}
    status: dict[str, int] = {k: 0 for k in REVIEW_STATUSES}
    for o in obs:
        s = o.get("officer_severity") or o.get("severity")
        sev[s] = sev.get(s, 0) + 1
        st = o.get("review_status", "PENDING_OFFICER_REVIEW")
        status[st] = status.get(st, 0) + 1
    comp = rep.get("completeness_matrix", [])
    return {
        "generated_at": rep.get("generated_at", ""),
        "total": len(obs),
        "severity": sev,
        "review": status,
        "documents": len(rep.get("documents_checked", [])),
        "completeness": {
            k: sum(1 for c in comp if c.get("status") == k.upper()) for k in ("present", "partial", "missing")
        }
        | {"total": len(comp)},
    }


def _revisions(d: Path) -> list[dict[str, Any]]:
    out = []
    rdir = d / "revisions"
    if rdir.exists():
        for f in sorted(rdir.glob("*.json"), reverse=True):
            rep = _read_json(f, {})
            out.append({"rev_id": f.stem, **_summary(rep)})
    return out


# ---------------------------------------------------------------- hooks used by server.py
def archive_report(project_id: str) -> dict[str, Any] | None:
    """Copy the current consistency report into revisions/ before it is regenerated."""
    d = srv.PROJECTS_DIR / project_id
    cur = d / "consistency_report.json"
    if not cur.exists():
        return None
    prev = _read_json(cur, None)
    rdir = d / "revisions"
    rdir.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    shutil.copyfile(cur, rdir / f"{stamp}.json")
    return prev


def carry_forward_reviews(project_id: str, prev: dict[str, Any] | None) -> int:
    """Re-apply officer decisions from the previous run to findings that persist unchanged."""
    if not prev:
        return 0
    cur_path = srv.PROJECTS_DIR / project_id / "consistency_report.json"
    cur = _read_json(cur_path, None)
    if not cur:
        return 0
    old = {
        (o.get("obs_id"), o.get("title")): o
        for o in prev.get("observations", [])
        if o.get("review_status", "PENDING_OFFICER_REVIEW") != "PENDING_OFFICER_REVIEW" or o.get("officer_note")
    }
    n = 0
    for o in cur.get("observations", []):
        hit = old.get((o.get("obs_id"), o.get("title")))
        if hit:
            for k in ("review_status", "officer_note", "officer_severity", "reviewed_by", "reviewed_at"):
                if hit.get(k):
                    o[k] = hit[k]
            o["carried_forward"] = True
            n += 1
    if n:
        cur_path.write_text(json.dumps(cur, indent=2), encoding="utf-8")
    return n


# ---------------------------------------------------------------- routes
@router.get("/projects")
def desk_projects() -> dict[str, Any]:
    items = []
    for pid in srv._list_projects():
        d = srv.PROJECTS_DIR / pid
        rep = _read_json(d / "consistency_report.json", None)
        job = srv._latest_project_job(pid)
        items.append(
            {
                "project_id": pid,
                "meta": _read_json(d / "desk_meta.json", {}),
                "summary": _summary(rep) if rep else None,
                "files": srv._project_file_statuses(pid),
                "active_job": {k: v for k, v in job.items() if k != "report"} if job else None,
                "revisions": len(list((d / "revisions").glob("*.json"))) if (d / "revisions").exists() else 0,
            }
        )
    return {"projects": items}


@router.get("/projects/{pid}")
def desk_project(pid: str) -> dict[str, Any]:
    d = _proj_dir(pid)
    pid = d.name
    rep = _read_json(d / "consistency_report.json", None)
    log_path = d / "review_log.jsonl"
    log: list[dict[str, Any]] = []
    if log_path.exists():
        for line in log_path.read_text(encoding="utf-8").splitlines()[-300:]:
            try:
                log.append(json.loads(line))
            except Exception:
                pass
    job = srv._latest_project_job(pid)
    return {
        "project_id": pid,
        "meta": _read_json(d / "desk_meta.json", {}),
        "report": rep,
        "files": srv._project_file_statuses(pid),
        "active_job": {k: v for k, v in job.items() if k != "report"} if job else None,
        "revisions": _revisions(d),
        "review_log": list(reversed(log)),
    }


@router.put("/projects/{pid}/meta")
def desk_save_meta(pid: str, payload: dict[str, Any]) -> dict[str, Any]:
    pid_clean = srv.slugify_project_id(pid)
    d = srv.PROJECTS_DIR / pid_clean
    d.mkdir(parents=True, exist_ok=True)
    cur = _read_json(d / "desk_meta.json", {})
    for k, v in payload.items():
        if k in META_FIELDS:
            cur[k] = v
    cur["updated_at"] = _now()
    (d / "desk_meta.json").write_text(json.dumps(cur, indent=2), encoding="utf-8")
    return {"ok": True, "project_id": pid_clean, "meta": cur}


@router.post("/projects/{pid}/review")
def desk_review(pid: str, payload: dict[str, Any]) -> dict[str, Any]:
    d = _proj_dir(pid)
    ids = payload.get("obs_ids") or ([payload["obs_id"]] if payload.get("obs_id") else [])
    ids = {str(i) for i in ids}
    if not ids:
        raise HTTPException(status_code=400, detail="obs_id or obs_ids required")
    status = payload.get("review_status")
    if status is not None and status not in REVIEW_STATUSES:
        raise HTTPException(status_code=400, detail="Invalid review_status")
    sev = payload.get("officer_severity")
    if sev not in (None, "") and sev not in SEVERITIES:
        raise HTTPException(status_code=400, detail="Invalid officer_severity")
    reviewer = str(payload.get("reviewer") or "Appraisal Officer")[:80]

    rep_path = d / "consistency_report.json"
    rep = _read_json(rep_path, None)
    if not rep:
        raise HTTPException(status_code=404, detail="Consistency report not found")
    ts = _now()
    changed = []
    for o in rep.get("observations", []):
        if o.get("obs_id") not in ids:
            continue
        before = {k: o.get(k) for k in ("review_status", "officer_note", "officer_severity")}
        if status is not None:
            o["review_status"] = status
        if "officer_note" in payload:
            o["officer_note"] = str(payload.get("officer_note") or "")
        if sev is not None:
            if sev:
                o["officer_severity"] = sev
            else:
                o.pop("officer_severity", None)
        o["reviewed_by"] = reviewer
        o["reviewed_at"] = ts
        changed.append({"obs_id": o["obs_id"], "before": before,
                        "after": {k: o.get(k) for k in ("review_status", "officer_note", "officer_severity")}})
    if not changed:
        raise HTTPException(status_code=404, detail="No matching observations")
    rep_path.write_text(json.dumps(rep, indent=2), encoding="utf-8")
    with (d / "review_log.jsonl").open("a", encoding="utf-8") as fh:
        for c in changed:
            fh.write(json.dumps({"ts": ts, "reviewer": reviewer, **c}) + "\n")
    # keep the classic UI's cache in step
    by_id = {c["obs_id"]: c["after"] for c in changed}
    for cached in srv._VALIDATION_HISTORY.get(d.name, []):
        for f in cached.get("findings", []):
            if f.get("obs_id") in by_id:
                f.update({k: v for k, v in by_id[f["obs_id"]].items() if v is not None})
    return {"ok": True, "updated": len(changed), "ts": ts, "summary": _summary(rep)}


@router.get("/projects/{pid}/revisions/{rev_id}")
def desk_revision(pid: str, rev_id: str) -> dict[str, Any]:
    d = _proj_dir(pid)
    f = (d / "revisions" / f"{Path(rev_id).name}.json")
    if not f.exists():
        raise HTTPException(status_code=404, detail="Revision not found")
    return _read_json(f, {})


@router.get("/health")
def desk_health() -> dict[str, Any]:
    return {"ok": True, "time": time.time(), "projects": len(srv._list_projects())}


@router.get("/llm")
def desk_llm() -> dict[str, Any]:
    """Which model is answering, how it authenticates, and recent calls (latency, tokens, cache hits)."""
    from src.llm import gateway
    from src.dpr_validate.kb_client import StandardsKBClient

    st = gateway.status()
    kb = StandardsKBClient()
    st["standards_kb"] = kb.health()
    return st


@router.get("/projects/{pid}/parameters")
def desk_parameters(pid: str) -> dict[str, Any]:
    d = _proj_dir(pid)
    reg = _read_json(d / "parameter_register.json", None)
    if not reg:
        raise HTTPException(status_code=404, detail="No parameter register yet (runs with the audit when the LLM is available)")
    return reg


@router.post("/standards/ask")
def desk_standards_ask(payload: dict[str, Any]) -> dict[str, Any]:
    """Answer a codal question from the IRC/MoRTH/NHAI knowledge base; the answer is shown only if its quote verifies."""
    from src.dpr_validate.kb_client import StandardsKBClient
    from src.llm import gateway
    from src.llm.grounded import grounded_answer

    q = str(payload.get("question") or "").strip()
    if not q:
        raise HTTPException(status_code=400, detail="question required")
    passages = StandardsKBClient().search(q, top_k=int(payload.get("top_k") or 8))
    if not passages:
        raise HTTPException(status_code=503, detail="Standards knowledge base not reachable")
    if not gateway.available():
        return {"question": q, "answer": None, "passages": passages, "note": "LLM unavailable: showing retrieved clauses only"}
    ans = grounded_answer(q, passages)
    return {"question": q, **ans,
            "passages": [{k: p.get(k) for k in ("document", "pdf_page", "clause", "text")} for p in passages]}
