from __future__ import annotations

import asyncio
import base64
from collections import Counter, defaultdict
import gc
from io import BytesIO
import json
import os
from pathlib import Path
import re
import shutil
import threading
import time
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import httpx
import openpyxl
from openpyxl.styles import Font, PatternFill

from qdrant_client import QdrantClient

from src.dpr_ingest.ingest import ingest_file
from src.dpr_ingest.project_store import ProjectWorkspace, slugify_project_id
from src.dpr_ingest.qdrant_store import (
    DEFAULT_PROJECT_QDRANT_URL,
    ProjectQdrantStore,
    project_collection_name,
)
from src.dpr_validate.checks import _match_sub_estimate_key
from src.dpr_validate.kb_client import StandardsKBClient
from src.dpr_validate.normalizers import NormalizedProjectData
from src.dpr_validate.run_consistency import run_consistency

load_dotenv(".env")

ROOT_DIR = Path(__file__).resolve().parents[2]
WEB_DIR = ROOT_DIR / "web"
PROJECTS_DIR = ROOT_DIR / "data" / "projects"
DEFAULT_PROJECT = "NH-753B"

app = FastAPI(title="NHAI DPR Validation UI", version="1.1.0")
app.mount("/static", StaticFiles(directory=str(WEB_DIR)), name="static")

_VALIDATION_HISTORY: dict[str, list[dict[str, Any]]] = defaultdict(list)
_INGEST_JOBS: dict[str, dict[str, Any]] = {}
_VALIDATION_JOBS: dict[str, dict[str, Any]] = {}
_PIPELINE_LOCK = threading.Lock()


def _latest_project_job(project_id: str) -> dict[str, Any] | None:
    matching = [j for j in _VALIDATION_JOBS.values() if j.get("project_id") == project_id]
    if not matching:
        return None
    running = [j for j in matching if j.get("status") == "running"]
    pool = running or matching
    latest = max(pool, key=lambda j: float(j.get("started_at") or 0.0))
    return {k: v for k, v in latest.items() if k != "report"}


def _project_file_statuses(project_id: str) -> list[dict[str, Any]]:
    ws = ProjectWorkspace(project_id, base_dir=PROJECTS_DIR)
    manifest = ws.load_manifest()
    up_dir = PROJECTS_DIR / ws.project_id / "uploads"
    up_sizes: dict[str, int] = {}
    if up_dir.exists():
        for p in up_dir.iterdir():
            if p.is_file():
                try:
                    up_sizes[p.name] = p.stat().st_size
                except OSError:
                    up_sizes[p.name] = 0

    job = _latest_project_job(ws.project_id)
    is_running = bool(job and job.get("status") == "running")
    cur_file = str(job.get("current_file") or "") if is_running else ""
    queued_set = set(job.get("queued_files") or []) if is_running else set()
    done_set = set(job.get("completed_files") or []) if is_running else set()

    all_names = sorted(set(manifest.files.keys()) | set(up_sizes.keys()) | queued_set | ({cur_file} if cur_file else set()))
    out: list[dict[str, Any]] = []
    for fname in all_names:
        if not fname:
            continue
        entry = manifest.files.get(fname)
        slug = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(fname).stem)
        if is_running and fname == cur_file:
            status = "processing"
        elif is_running and fname in queued_set and fname not in done_set:
            status = "queued"
        elif entry is not None:
            status = "indexed"
        else:
            status = "not_extracted"
        out.append(
            {
                "filename": fname,
                "book_slug": slug,
                "status": status,
                "size_bytes": up_sizes.get(fname, 0),
                "chunks_count": entry.chunk_count if entry else 0,
                "tables_count": entry.table_count if entry else 0,
            }
        )
    order = {"processing": 0, "queued": 1, "not_extracted": 2, "indexed": 3}
    out.sort(key=lambda x: (order.get(x["status"], 9), x["filename"].lower()))
    return out


def _list_projects() -> list[str]:
    if not PROJECTS_DIR.exists():
        return []
    return sorted(p.name for p in PROJECTS_DIR.iterdir() if p.is_dir())


def _active_project(project_id: str | None = None) -> str:
    if project_id:
        cleaned = slugify_project_id(project_id)
        if (PROJECTS_DIR / cleaned).exists():
            return cleaned
    projs = _list_projects()
    return DEFAULT_PROJECT if DEFAULT_PROJECT in projs else (projs[0] if projs else DEFAULT_PROJECT)


def _fmt_ch(m: int | None) -> str:
    if m is None:
        return "?"
    km, rem = divmod(m, 1000)
    return f"{km}+{rem:03d}"


def _load_manifest_books(project_id: str) -> list[dict[str, Any]]:
    ws = ProjectWorkspace(project_id, base_dir=PROJECTS_DIR)
    manifest = ws.load_manifest()
    books: list[dict[str, Any]] = []
    for doc_name, entry in manifest.files.items():
        slug = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(doc_name).stem)
        ext_path = Path(entry.extracted_json)
        if not ext_path.is_absolute():
            ext_path = ROOT_DIR / ext_path
        pages = 0
        drawings = 0
        if ext_path.exists():
            try:
                raw = json.loads(ext_path.read_text(encoding="utf-8"))
                pages = raw.get("total_pages_or_sheets", 0)
                drawings = sum(1 for c in raw.get("chunks", []) if c.get("chunk_type") == "drawing_summary")
            except Exception:
                pass
        books.append(
            {
                "book_slug": slug,
                "book_title": doc_name,
                "collection_name": project_collection_name(project_id),
                "source_group": "uploaded",
                "status": "indexed",
                "indexed_pages": pages,
                "indexed_drawings": drawings,
                "formulas_count": 0,
                "tables_count": entry.table_count,
                "chunks_count": entry.chunk_count,
                "source_pdf_path": entry.source_file,
                "doc_type": entry.doc_type,
            }
        )
    return books


def _qdrant_info(project_id: str) -> tuple[int, str, str, bool]:
    ws = ProjectWorkspace(project_id, base_dir=PROJECTS_DIR)
    store = ProjectQdrantStore(ws)
    try:
        return store.count(), store.collection_name, store.location, store.is_remote
    finally:
        store.close()


def _build_dynamic_reconciliation(
    norm: NormalizedProjectData, obs: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, str]], dict[str, Any]]:
    rec_rows: list[dict[str, Any]] = []

    # 1. Dynamic cost rows across Cost Estimate vs PATSC PPT
    cost_by_key: dict[str, dict[str, float]] = defaultdict(dict)
    label_by_key: dict[str, str] = {}
    for cl in norm.cost_lines:
        key = _match_sub_estimate_key(cl.description)
        if not key or cl.amount_cr is None:
            continue
        src = "excel" if cl.source.doc_name.lower().endswith((".xlsx", ".xlsm")) else (
            "ppt" if cl.source.doc_name.lower().endswith(".pptx") else "schedule"
        )
        cost_by_key[key][src] = round(cl.amount_cr, 2)
        if key not in label_by_key:
            label_by_key[key] = cl.description.split(":")[-1].strip() or key

    for key in ["main_carriageway", "major_bridges", "minor_bridges", "grade_sep", "culverts", "re_wall", "drain", "total_civil"]:
        vals = cost_by_key.get(key)
        if not vals:
            continue
        ex = vals.get("excel")
        pp = vals.get("ppt")
        if ex is not None and pp is not None:
            status = "MATCH" if abs(ex - pp) <= 0.05 else "MISMATCH"
        else:
            status = "SINGLE_SOURCE"
        rec_rows.append(
            {
                "label": label_by_key.get(key, key),
                "unit": "Rs Cr",
                "schedule": vals.get("schedule"),
                "curve_tcs": None,
                "excel": ex,
                "ppt": pp,
                "status": status,
            }
        )

    # 2. Dynamic TCS summary rows
    tcs_by_label: dict[str, dict[str, float]] = defaultdict(dict)
    for t in norm.tcs_summaries:
        if t.declared_length_m is None:
            continue
        dn_low = t.source.doc_name.lower()
        if dn_low.endswith((".xlsx", ".xlsm")):
            src = "excel"
        elif "schedule" in dn_low and "tcs" not in dn_low:
            src = "schedule"
        else:
            src = "curve_tcs"
        tcs_by_label[t.label][src] = t.declared_length_m
    for lbl, vals in sorted(tcs_by_label.items()):
        ex = vals.get("excel")
        ct = vals.get("curve_tcs")
        sc = vals.get("schedule")
        present = [v for v in (sc, ct, ex) if v is not None]
        status = (
            "MATCH" if len(present) >= 2 and max(present) - min(present) <= 1.0
            else ("MISMATCH" if len(present) >= 2 else "SINGLE_SOURCE")
        )
        rec_rows.append(
            {
                "label": f"{lbl} Length",
                "unit": "m",
                "schedule": sc,
                "curve_tcs": ct,
                "excel": ex,
                "ppt": None,
                "status": status,
            }
        )

    # 3. Dynamic Structure Count comparison across sources
    str_by_doc: dict[str, Counter[str]] = defaultdict(Counter)
    for st in norm.structures:
        str_by_doc[st.source.doc_name][st.category] += 1
    if len(str_by_doc) >= 2:
        all_cats = sorted({c for cnt in str_by_doc.values() for c in cnt})
        for cat in all_cats:
            ex_val = next((cnt[cat] for dn, cnt in str_by_doc.items() if dn.lower().endswith((".xlsx", ".xlsm"))), None)
            pp_val = next((cnt[cat] for dn, cnt in str_by_doc.items() if dn.lower().endswith(".pptx")), None)
            sc_val = next((cnt[cat] for dn, cnt in str_by_doc.items() if "schedule b" in dn.lower()), None)
            cad_val = next((cnt[cat] for dn, cnt in str_by_doc.items() if "plan" in dn.lower() and dn.lower().endswith(".pdf")), None)
            present = [v for v in (sc_val, ex_val, pp_val) if v is not None]
            status = "MATCH" if len(set(present)) <= 1 and len(present) >= 2 else ("MISMATCH" if len(present) >= 2 else "SINGLE_SOURCE")
            rec_rows.append(
                {
                    "label": f"Structure Count — {cat}",
                    "unit": "Nos",
                    "schedule": sc_val,
                    "curve_tcs": cad_val,
                    "excel": ex_val,
                    "ppt": pp_val,
                    "status": status,
                }
            )

    # 4. Dynamic Speed Deviation sum check
    speed_devs = [iv for iv in norm.intervals if iv.kind == "speed_deviation"]
    for tot in norm.declared_totals:
        if tot["kind"] == "schedule_d_speed_dev_total_m" and speed_devs:
            calc = round(sum(iv.declared_length_m or 0.0 for iv in speed_devs), 1)
            printed = float(tot["value"])
            rec_rows.append(
                {
                    "label": "Schedule-D Speed Deviations",
                    "unit": "m",
                    "schedule": f"{printed:.0f} (printed)",
                    "curve_tcs": f"{calc:.0f} ({len(speed_devs)} rows)",
                    "excel": None,
                    "ppt": None,
                    "status": "MATCH" if abs(calc - printed) <= 0.5 else "MISMATCH",
                }
            )

    # Dynamic Engineering Parameters
    design_chs = [st.design_chainage_m for st in norm.structures if st.design_chainage_m is not None]
    existing_ivs = [iv for iv in norm.intervals if iv.kind == "highway_section" and iv.from_m is not None and iv.to_m is not None]
    params: list[dict[str, str]] = [
        {"name": "Documents Audited", "values": str(len(norm.docs))},
        {"name": "Normalized Structures", "values": str(len(norm.structures))},
    ]
    if design_chs:
        params.append({"name": "Structure Chainage Span", "values": f"{_fmt_ch(min(design_chs))} to {_fmt_ch(max(design_chs))}"})
    if existing_ivs:
        params.append(
            {
                "name": "Existing Highway Span",
                "values": f"{_fmt_ch(min(iv.from_m for iv in existing_ivs))} to {_fmt_ch(max(iv.to_m for iv in existing_ivs))}",
            }
        )

    excel_docs = [d for dn, d in norm.docs.items() if dn.lower().endswith((".xlsx", ".xlsm"))]
    excel_audit = {
        "sheets_count": sum(d.get("total_pages_or_sheets", 0) for d in excel_docs),
        "row_count": sum(len(t.get("rows", [])) for d in excel_docs for t in d.get("tables", [])),
        "formula_errors": [o["title"] for o in obs if str(o.get("obs_id", "")).startswith("S6-ERR")],
    }
    return rec_rows, params, excel_audit


def _consistency_to_validation_report(project_id: str) -> dict[str, Any]:
    proj_dir = PROJECTS_DIR / project_id
    rep_path = proj_dir / "consistency_report.json"
    if not rep_path.exists():
        run_consistency(project_id, base_dir=PROJECTS_DIR, use_ai=False)
    rep = json.loads(rep_path.read_text(encoding="utf-8"))
    obs = rep.get("observations", [])
    sev_counts = rep.get("severity_counts", {})
    crit = sev_counts.get("Critical", 0)
    maj = sev_counts.get("Major", 0)
    minor = sev_counts.get("Minor", 0)
    advisory = sev_counts.get("Advisory", 0)
    total = len(obs)
    score = max(15, 100 - crit * 2 - maj) if total else 100
    verdict = "FAIL" if crit > 0 else ("CONDITIONAL" if maj > 0 else "PASS")

    findings = []
    for o in obs:
        ev_a = o.get("evidence_a") or {}
        ev_b = o.get("evidence_b") or {}
        findings.append(
            {
                "obs_id": o.get("obs_id", ""),
                "suite": o.get("suite", ""),
                "criterion": o.get("title", ""),
                "standard_ref": o.get("suite", ""),
                "status": "FAIL" if o.get("severity") == "Critical" else ("ADVISORY" if o.get("severity") == "Advisory" else "PARTIAL"),
                "severity": o.get("severity", "Major"),
                "description": o.get("description", ""),
                "evidence_a": ev_a,
                "evidence_b": ev_b if ev_b else None,
                "delta": o.get("delta", ""),
                "document_evidence": f"{ev_a.get('doc_name', '')} ({ev_a.get('page_or_sheet', '')}): {ev_a.get('raw_value', '')}",
                "standard_requirement": o.get("description", ""),
                "recommendation": o.get("suggested_action", ""),
                "review_status": o.get("review_status", "PENDING_OFFICER_REVIEW"),
                "officer_note": o.get("officer_note", ""),
                "citations": [],
            }
        )

    norm = NormalizedProjectData(proj_dir)
    rec_rows, dyn_params, excel_audit = _build_dynamic_reconciliation(norm, obs)
    books = _load_manifest_books(project_id)

    def _ev_summary(ev: dict[str, Any] | None) -> dict[str, str] | None:
        if not ev or (not ev.get("doc_name") and not ev.get("raw_value")):
            return None
        doc = str(ev.get("doc_name") or "")
        pg = ev.get("page_or_sheet")
        row_idx = ev.get("row_idx")
        ch = ev.get("chainage")
        locs: list[str] = []
        if pg not in (None, ""):
            pg_s = str(pg).strip()
            if pg_s.isdigit():
                locs.append(f"Slide {pg_s}" if doc.lower().endswith(".pptx") else f"p. {pg_s}")
            else:
                locs.append(pg_s if pg_s.lower().startswith("slide ") else f"Sheet '{pg_s}'")
        if row_idx:
            locs.append(f"Row {row_idx}")
        if ch:
            locs.append(str(ch))
        raw = re.sub(r"\s+", " ", str(ev.get("raw_value") or "")).strip()
        if len(raw) > 160:
            raw = raw[:157] + "..."
        return {"doc_name": doc, "location": " · ".join(locs), "raw_value": raw}

    critical_gaps = [
        {
            "obs_id": o.get("obs_id", ""),
            "title": o.get("title", ""),
            "delta": o.get("delta", ""),
            "source_a": _ev_summary(o.get("evidence_a")),
            "source_b": _ev_summary(o.get("evidence_b")),
        }
        for o in obs
        if o.get("severity") == "Critical"
    ][:6]

    s7_findings = [
        {
            **f,
            "standard_ref": (
                f"{(f.get('evidence_b') or {}).get('doc_name', '')}"
                + (f" ({(f.get('evidence_b') or {}).get('page_or_sheet', '')})" if (f.get("evidence_b") or {}).get("page_or_sheet") else "")
            ).strip() or f["standard_ref"],
            "detail": f.get("description", ""),
        }
        for f in findings
        if str(f.get("obs_id", "")).startswith("S7-")
    ]
    rule_findings = (s7_findings + [f for f in findings if not str(f.get("obs_id", "")).startswith("S7-")])[:8]

    return {
        "report_id": f"val-{project_id}-{int(time.time())}",
        "project_id": project_id,
        "domain": "highways",
        "domain_name": "Highways & Bridges (NHAI)",
        "authority": "NHAI / IRC / MoRTH",
        "collection_prefix": project_collection_name(project_id),
        "doc_type": "nhai_technical_schedules",
        "doc_type_label": f"NHAI DPR Consistency & Schedule Audit ({project_id})",
        "doc_subsection": "schedule_a",
        "doc_subsection_label": f"{len(rep.get('documents_checked', []))} Project Documents",
        "document_title": f"{project_id} — Cross-Document & Schedule Consistency Report",
        "overall_verdict": verdict,
        "compliance_score": score,
        "corpus_status": "ready" if books else "empty",
        "corpus_books_count": len(books),
        "severity_counts": {"Critical": crit, "Major": maj, "Minor": minor, "Advisory": advisory},
        "suite_counts": rep.get("suite_counts", {}),
        "retrieval_mode": "deterministic+qdrant",
        "model": os.environ.get("OPENCODE_VISION_MODEL", "deepseek-v4.1-flash"),
        "timings_ms": {"total": 120},
        "executive_summary": (
            f"Audited {len(rep.get('documents_checked', []))} ingested documents for project {project_id}. "
            f"Found {total} machine-generated observations ({crit} Critical, {maj} Major, {minor} Minor) "
            f"requiring NHAI Appraisal Officer review."
        ),
        "critical_gaps": critical_gaps,
        "missing_sections": [],
        "signals": {
            "codes_referenced": ["IRC:SP:84-2019", "MoRTH 5th Rev", "Schedule-D Deviations", "NHAI Policy Circulars"],
            "parameters": [{"name": "Project ID", "values": project_id}, *dyn_params],
        },
        "dpr_audit": {
            "completeness_matrix": rep.get("completeness_matrix", []),
            "reconciliation": {"status": "MISMATCH" if any(r["status"] == "MISMATCH" for r in rec_rows) else "MATCH", "rows": rec_rows},
            "rule_findings": rule_findings,
            "excel_audit": excel_audit,
            "circular_sources": [
                {"ref": "IRC:SP:84-2019", "title": "Four Laning Manual"},
                {"ref": "Schedule-D Annex-II", "title": "Approved Speed Deviations"},
                {"ref": "MoRTH 5th Rev", "title": "Road & Bridge Works Specifications"},
            ],
        },
        "findings": findings,
        "passages": [],
        "created_at": time.time(),
    }


def _llm_available() -> bool:
    from src.llm import gateway

    return gateway.available()


@app.get("/")
def root_index() -> FileResponse:
    return FileResponse(WEB_DIR / "desk" / "index.html")


@app.get("/classic")
def classic_index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/api/projects")
def list_projects() -> dict[str, Any]:
    projs = _list_projects()
    items: list[dict[str, Any]] = []
    for p in projs:
        ws = ProjectWorkspace(p, base_dir=PROJECTS_DIR)
        manifest = ws.load_manifest()
        docs_cnt = len(manifest.files)
        up_dir = PROJECTS_DIR / p / "uploads"
        uploads_cnt = sum(1 for f in up_dir.iterdir() if f.is_file()) if up_dir.exists() else 0
        chunks_cnt = sum(e.chunk_count for e in manifest.files.values())
        tables_cnt = sum(e.table_count for e in manifest.files.values())
        rep_path = PROJECTS_DIR / p / "consistency_report.json"
        verdict = "PENDING"
        score: int | None = None
        sev: dict[str, int] = {}
        total_obs = 0
        comp_stats = {"present": 0, "partial": 0, "missing": 0, "total": 0}
        generated_at = ""
        if rep_path.exists():
            try:
                rep = json.loads(rep_path.read_text(encoding="utf-8"))
                sev = rep.get("severity_counts", {})
                crit = sev.get("Critical", 0)
                maj = sev.get("Major", 0)
                total_obs = len(rep.get("observations", []))
                verdict = "FAIL" if crit > 0 else ("CONDITIONAL" if maj > 0 else "PASS")
                score = max(15, 100 - crit * 2 - maj) if total_obs else 100
                comp = rep.get("completeness_matrix", [])
                comp_stats = {
                    "present": sum(1 for c in comp if c.get("status") == "PRESENT"),
                    "partial": sum(1 for c in comp if c.get("status") == "PARTIAL"),
                    "missing": sum(1 for c in comp if c.get("status") == "MISSING"),
                    "total": len(comp),
                }
                generated_at = str(rep.get("generated_at", ""))
            except Exception:
                pass
        job_info = _latest_project_job(p)
        active_job = None
        if job_info and job_info.get("status") == "running":
            active_job = job_info
            verdict = "PROCESSING"
        elif job_info and job_info.get("status") == "error" and not rep_path.exists():
            active_job = job_info
            verdict = "ERROR"
        items.append(
            {
                "project_id": p,
                "docs_count": docs_cnt,
                "uploads_count": uploads_cnt,
                "chunks_count": chunks_cnt,
                "tables_count": tables_cnt,
                "overall_verdict": verdict,
                "compliance_score": score,
                "total_observations": total_obs,
                "severity_counts": sev,
                "completeness": comp_stats,
                "generated_at": generated_at,
                "active_job": active_job,
                "files": _project_file_statuses(p),
            }
        )
    return {"projects": projs or [DEFAULT_PROJECT], "active_project": _active_project(), "items": items}


@app.get("/api/whoami")
def whoami() -> dict[str, Any]:
    return {
        "demo": False,
        "bridge_kb": True,
        "tenant": {"id": "nhai", "name": "NHAI · DPR Appraisal Desk (Hackathon 8.0)"},
        "user": {
            "id": "nhai_ro",
            "name": "NHAI Appraisal Officer",
            "title": "DPR Review & Validation",
            "roles": ["reviewer", "curate", "audit"],
            "clearance": "internal",
            "divisions": ["Tech-HQ", "PATSC"],
            "projects": _list_projects() or [DEFAULT_PROJECT],
            "unmask": [],
            "grants": ["ask", "upload", "curate", "audit", "administer"],
        },
        "directory": [
            {"id": "nhai_ro", "name": "NHAI Appraisal Officer", "title": "DPR Review & Validation"},
        ],
    }


@app.get("/api/domains")
def domains(project: str | None = None) -> dict[str, Any]:
    proj = _active_project(project)
    books = _load_manifest_books(proj)
    chunks, q_col, _q_loc, _is_remote = _qdrant_info(proj)
    return {
        "domains": [
            {
                "id": "highways",
                "name": "Highways & Bridges (NHAI)",
                "short_label": "Highways",
                "collection_prefix": q_col,
                "ask_eyebrow": f"NHAI Project {proj} · Qdrant Hybrid Search",
                "ask_headline": f"Query {proj} DPR Documents & Extracted Drawings",
                "ask_lede": f"Hybrid Dense + BM25 search across {len(books)} ingested DPR documents ({chunks} vectors).",
                "stats": {"books_indexed": len(books), "chunks_indexed": chunks},
            }
        ]
    }


@app.get("/api/stats")
def stats(project: str | None = None) -> dict[str, Any]:
    proj = _active_project(project)
    books = _load_manifest_books(proj)
    chunks, q_col, q_loc, _is_remote = _qdrant_info(proj)
    kb_h = StandardsKBClient().health()
    return {
        "project_id": proj,
        "documents_visible": len(books),
        "documents_total": len(books),
        "chunks_indexed": chunks,
        "kb_points": kb_h.get("points_count", 0),
        "models": {
            "embedder": "BAAI/bge-small-en-v1.5 + Qdrant/bm25",
            "vector_backend": f"Qdrant ({q_col} @ {q_loc}) + KB ({kb_h.get('points_count', 0)})",
            "routes": {"chat": os.environ.get("OPENCODE_VISION_MODEL", "deepseek-v4.1-flash") + " @ opencode.ai"},
        },
        "domains": {"highways": {"enabled": True, "books_indexed": len(books), "chunks_indexed": chunks}},
    }


@app.get("/api/models/config")
def models_config() -> dict[str, Any]:
    from src.llm import gateway

    st = gateway.status()
    prov = st["provider"]
    return {
        "provider": "vertex_adc" if prov == "vertex" else ("openai_compat" if prov == "opencode" else "offline"),
        "status": "ok" if prov != "offline" else "built-in",
        "can_edit": False,
        "active_route": (f"Gemini {', '.join(st.get('models', []))} on Vertex AI (ADC)" if prov == "vertex"
                         else "OpenCode" if prov == "opencode" else "extractive offline"),
    }


@app.get("/api/alerts")
def alerts() -> list[Any]:
    return []


@app.get("/api/jobs")
def jobs(limit: int = 30) -> dict[str, Any]:
    all_jobs = list(_VALIDATION_JOBS.values()) + list(_INGEST_JOBS.values())
    all_jobs.sort(key=lambda j: j.get("started_at", 0), reverse=True)
    return {
        "jobs": [
            {k: v for k, v in j.items() if k != "report"}
            for j in all_jobs[:limit]
        ]
    }


@app.get("/api/bridge/health")
def bridge_health(domain: str = "highways", project: str | None = None) -> dict[str, Any]:
    proj = _active_project(project)
    books = _load_manifest_books(proj)
    chunks, q_col, q_loc, _is_remote = _qdrant_info(proj)
    return {
        "enabled": True,
        "ok": True,
        "status": "ready",
        "domain_name": "Highways & Bridges (NHAI)",
        "collection_prefix": q_col,
        "qdrant_url": q_loc,
        "qdrant_collections": 1,
        "qdrant_offline": False,
        "sqlite_ok": True,
        "qdrant_ok": True,
        "adc_ok": True,
        "books_indexed": len(books),
        "chunks_indexed": chunks,
        "entities_indexed": 0,
        "pending_qdrant_sync": 0,
        "models": {"embed": "BAAI/bge-small-en-v1.5 + BM25", "embed_dim": 384, "embed_location": "local"},
    }


@app.get("/api/bridge/books")
def bridge_books(domain: str = "highways", project: str | None = None) -> dict[str, Any]:
    proj = _active_project(project)
    projs = _list_projects() or [proj]
    books = _load_manifest_books(proj)
    return {
        "project_id": proj,
        "projects": projs,
        "books": books,
        "project_files": _project_file_statuses(proj),
        "active_job": _latest_project_job(proj),
        "sections": None,
    }


@app.get("/api/bridge/books/{book_slug}")
def bridge_book_detail(book_slug: str, domain: str = "highways", project: str | None = None) -> dict[str, Any]:
    proj = _active_project(project)
    books = _load_manifest_books(proj)
    match = next((b for b in books if b["book_slug"] == book_slug), None)
    if not match:
        raise HTTPException(status_code=404, detail="Document not found")
    ext_path = PROJECTS_DIR / proj / "extracted" / f"{book_slug}.json"
    samples: list[dict[str, Any]] = []
    if ext_path.exists():
        raw = json.loads(ext_path.read_text(encoding="utf-8"))
        for idx, c in enumerate(raw.get("chunks", [])[:8], start=1):
            samples.append(
                {
                    "page_number": c.get("page_or_sheet", 1),
                    "item_key": c.get("section_path", ""),
                    "item_type": c.get("chunk_type", "text"),
                    "point_id": c.get("chunk_id", str(idx)),
                    "snippet": c.get("text", "")[:500],
                }
            )
    return {"book": match, "entities": [], "related_books": [], "samples": samples}


def _chunk_text_blocks(lines: list[str], limit: int = 760) -> list[str]:
    """Pack text lines into blocks strictly under bridge_chat's 850-char prompt slice."""
    blocks: list[str] = []
    cur: list[str] = []
    cur_len = 0
    for line in lines:
        add_len = len(line) + (1 if cur else 0)
        if cur and cur_len + add_len > limit:
            blocks.append("\n".join(cur))
            cur = [line]
            cur_len = len(line)
        else:
            cur.append(line)
            cur_len += add_len
    if cur:
        blocks.append("\n".join(cur))
    return blocks


def _audit_chat_passages(proj: str, query: str) -> list[dict[str, Any]]:
    """Build concise, grounded audit-report passages (completeness + findings) for bridge_chat."""
    proj_dir = PROJECTS_DIR / proj
    rep_path = proj_dir / "consistency_report.json"
    if not rep_path.exists():
        return []
    try:
        rep = json.loads(rep_path.read_text(encoding="utf-8"))
    except Exception:
        return []

    meta: dict[str, Any] = {}
    meta_path = proj_dir / "desk_meta.json"
    if meta_path.exists():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except Exception:
            meta = {}

    def _pkg(title: str, key: str, pid: str, txt: str) -> dict[str, Any]:
        return {
            "book_slug": f"audit_{pid}",
            "book_title": title,
            "page_number": "Audit",
            "item_type": "audit_report",
            "item_key": key,
            "dense_score": 1.0,
            "collection_name": f"{proj}/consistency_report.json",
            "point_id": pid,
            "text": txt,
        }

    out: list[dict[str, Any]] = []
    comp = rep.get("completeness_matrix") or []
    if comp:
        present = [c for c in comp if c.get("status") == "PRESENT"]
        partial = [c for c in comp if c.get("status") == "PARTIAL"]
        missing = [c for c in comp if c.get("status") == "MISSING"]
        lines = [
            f"Suite 8 Completeness Gate ({proj}): {len(present)}/{len(comp)} PRESENT, {len(partial)} PARTIAL, {len(missing)} MISSING.",
            *(["MISSING deliverables:"] + [
                f"- {c.get('deliverable', '')} ({c.get('standard_ref', '')})" for c in missing
            ] if missing else ["MISSING deliverables: None (all submitted)."]),
            *(["PARTIAL deliverables:"] + [
                f"- {c.get('deliverable', '')}: {c.get('note') or c.get('standard_ref', '')}" for c in partial
            ] if partial else []),
            *(["PRESENT deliverables: " + ", ".join(c.get("deliverable", "") for c in present)] if present else []),
        ]
        blocks = _chunk_text_blocks(lines)
        for idx, blk in enumerate(blocks, start=1):
            suffix = f" ({idx}/{len(blocks)})" if len(blocks) > 1 else ""
            out.append(_pkg(f"[Audit Report] Suite 8 Completeness Gate{suffix}", "completeness_matrix", f"comp_{idx}", blk))

    obs = rep.get("observations") or []
    sev_rank = {"Critical": 0, "Major": 1, "Minor": 2, "Advisory": 3}
    sev_counts = {"Critical": 0, "Major": 0, "Minor": 0, "Advisory": 0}
    rev_counts = {"PENDING_OFFICER_REVIEW": 0, "CONFIRMED_BY_OFFICER": 0, "DISMISSED_BY_OFFICER": 0, "REFERRED_TO_EXPERT": 0}
    for o in obs:
        sv = o.get("officer_severity") or o.get("severity") or "Major"
        sev_counts[sv] = sev_counts.get(sv, 0) + 1
        rv = o.get("review_status") or "PENDING_OFFICER_REVIEW"
        rev_counts[rv] = rev_counts.get(rv, 0) + 1

    q_terms = {t for t in re.findall(r"[a-z0-9]{3,}", query.lower())}
    scored_obs: list[tuple[int, int, dict[str, Any]]] = []
    for o in obs:
        sv = o.get("officer_severity") or o.get("severity") or "Major"
        hay = f"{o.get('obs_id', '')} {sv} {o.get('suite', '')} {o.get('title', '')} {o.get('description', '')} {o.get('delta', '')}".lower()
        hits = sum(1 for t in q_terms if t in hay)
        scored_obs.append((-hits, sev_rank.get(sv, 9), o))
    scored_obs.sort(key=lambda x: (x[0], x[1]))

    proj_lbl = meta.get("nh_number") or proj
    obs_lines = [
        f"DPR Audit Summary ({proj_lbl}): {len(rep.get('documents_checked') or [])} docs checked, {len(obs)} observations — "
        f"Critical={sev_counts['Critical']}, Major={sev_counts['Major']}, Minor={sev_counts['Minor']}, Advisory={sev_counts['Advisory']}. "
        f"Review: Confirmed={rev_counts['CONFIRMED_BY_OFFICER']}, Pending={rev_counts['PENDING_OFFICER_REVIEW']}, "
        f"Dismissed={rev_counts['DISMISSED_BY_OFFICER']}, Referred={rev_counts['REFERRED_TO_EXPERT']}.",
    ]
    for _, _, o in scored_obs[:16]:
        sv = o.get("officer_severity") or o.get("severity") or ""
        rv = o.get("review_status") or "PENDING_OFFICER_REVIEW"
        delta = f" [Δ {o['delta']}]" if o.get("delta") else ""
        obs_lines.append(f"- [{o.get('obs_id', '')}] {sv} ({rv}) | {o.get('suite', '')}: {o.get('title', '')}{delta}")

    obs_blocks = _chunk_text_blocks(obs_lines)[:2]
    for idx, blk in enumerate(obs_blocks, start=1):
        suffix = f" ({idx}/{len(obs_blocks)})" if len(obs_blocks) > 1 else ""
        out.append(_pkg(f"[Audit Report] Findings Summary{suffix}", "observations", f"obs_{idx}", blk))
    return out


@app.post("/api/bridge/chat")
async def bridge_chat(
    query: str = Form(""),
    question: str = Form(""),
    domain: str = Form("highways"),
    book_slugs: str = Form(""),
    project: str = Form(""),
    image: UploadFile | None = File(default=None),
) -> dict[str, Any]:
    t0 = time.time()
    q = (query or question).strip()
    img_bytes = await image.read() if image and image.filename else b""
    img_mime = (image.content_type or "image/png") if image and img_bytes else ""
    if not q and not img_bytes:
        raise HTTPException(status_code=400, detail="Question or image is required")
    effective_q = q or "Typical Cross Section structure clearances highway standard dimensions"
    proj = _active_project(project or None)
    books = _load_manifest_books(proj)
    doc_name = None
    only_standards = book_slugs == "__standards__"
    if book_slugs and not only_standards:
        found = next((b for b in books if b["book_slug"] == book_slugs), None)
        if found:
            doc_name = found["book_title"]

    passages: list[dict[str, Any]] = []
    if not only_standards and (PROJECTS_DIR / proj).exists():
        ws = ProjectWorkspace(proj, base_dir=PROJECTS_DIR)
        store = ProjectQdrantStore(ws)
        q_col = store.collection_name
        try:
            hits = store.search(query=effective_q, top_k=6 if doc_name else 5, doc_name=doc_name)
        finally:
            store.close()
        for h in hits:
            passages.append(
                {
                    "n": len(passages) + 1,
                    "book_slug": re.sub(r"[^A-Za-z0-9._-]+", "_", Path(h.get("doc_name", "")).stem),
                    "book_title": h.get("doc_name", ""),
                    "page_number": h.get("page_or_sheet", ""),
                    "item_type": h.get("chunk_type", "text"),
                    "item_key": h.get("section_path", ""),
                    "dense_score": round(float(h.get("score", 0.0)), 4),
                    "collection_name": q_col,
                    "point_id": h.get("chunk_id", ""),
                    "text": h.get("text", ""),
                }
            )

    if not doc_name:
        kb = StandardsKBClient()
        kb_hits = kb.search(query=effective_q, top_k=6 if only_standards else 4)
        for kh in kb_hits:
            passages.append(
                {
                    "n": len(passages) + 1,
                    "book_slug": re.sub(r"[^A-Za-z0-9._-]+", "_", str(kh.get("document", "std"))),
                    "book_title": f"[Standards KB] {kh.get('document', '')}",
                    "page_number": kh.get("pdf_page", ""),
                    "item_type": kh.get("kind", "clause"),
                    "item_key": kh.get("source_path", ""),
                    "dense_score": round(float(kh.get("score", 0.0)), 4),
                    "collection_name": kb.collection_name,
                    "point_id": kh.get("point_id", ""),
                    "text": kh.get("text", ""),
                }
            )

    if not only_standards and not doc_name:
        for ap in _audit_chat_passages(proj, effective_q):
            ap["n"] = len(passages) + 1
            passages.append(ap)

    def _extractive_fallback() -> str:
        audit_hits = [p for p in passages if p.get("item_type") == "audit_report"]
        other_hits = [p for p in passages if p.get("item_type") != "audit_report"]
        wants_comp = bool(re.search(r"\b(missing|deliverable|complete)\b", effective_q.lower()))
        wants_audit = wants_comp or bool(re.search(r"\b(discrepanc|finding|observation|critical|major|audit|summary)\b", effective_q.lower()))
        if not wants_comp:
            audit_hits.sort(key=lambda p: 0 if str(p.get("point_id", "")).startswith("obs_") else 1)
        shown = (audit_hits[:3] + other_hits[:2]) if (wants_audit and audit_hits) else (other_hits[:4] + audit_hits[:2])
        lines = [f"Top grounded matches from `{proj}` & Standards KB:\n"]
        for p in shown:
            snippet = re.sub(r"\s+", " ", p.get("text", "")).strip()[:360]
            lines.append(f"- [{p['n']}] **{p['book_title']}** (p.{p['page_number']}): {snippet}")
        return "\n".join(lines)

    answer = "No matching records found in the project documents or Standards Knowledge Base."
    from src.llm import gateway as _gw
    from src.llm.verify import find_quote as _fq

    model_name = "extractive-offline"
    verification: dict[str, Any] = {}
    if (passages or img_bytes) and _gw.available():
        ctx = "\n\n".join(
            f"[{p['n']}] ({p['book_title']} | p.{p['page_number']}):\n{p['text'][:1200]}" for p in passages
        ) or "No text passages matched; use only the attached engineering image."
        schema = {
            "type": "object",
            "properties": {
                "abstain": {"type": "boolean"},
                "sentences": {"type": "array", "items": {"type": "object", "properties": {
                    "text": {"type": "string"},
                    "source": {"type": "integer", "description": "passage number, 0 for the attached image"},
                    "quote": {"type": "string", "description": "verbatim supporting text from that passage"}},
                    "required": ["text", "source", "quote"]}},
            },
            "required": ["abstain", "sentences"],
        }
        prompt_txt = (
            "Answer the question using ONLY the numbered passages (project DPR, Audit Report findings/completeness, and IRC/MoRTH/NHAI standards) "
            "and the attached image if any. Write short sentences; give each one its passage number and a verbatim "
            "supporting quote from that passage. Say which statements are project data, Audit Report findings/completeness, and code requirements. "
            "If the passages do not answer the question, set abstain=true.\n\n"
            f"Question: {q or 'Extract key dimensions, chainages or standards deviations shown in this image.'}\n\nPassages:\n{ctx}"
        )
        try:
            res = _gw.generate(prompt_txt, schema=schema, images=[(img_bytes, img_mime)] if img_bytes else None,
                               max_tokens=2000, task="ask")
            model_name = f"{res.model} (Vertex AI)" if res.provider == "vertex" else res.model
            by_n = {p["n"]: p for p in passages}
            kept, dropped = [], 0
            for snt in (res.data or {}).get("sentences", []):
                n = int(snt.get("source") or 0)
                if n == 0 and img_bytes:
                    kept.append(f"{snt.get('text', '').strip()} [image]")
                    continue
                src = by_n.get(n)
                if src and _fq(snt.get("quote", ""), src["text"])[0]:
                    kept.append(f"{snt.get('text', '').strip()} [{n}]")
                else:
                    dropped += 1
            verification = {"sentences": len(kept) + dropped, "verified": len(kept), "dropped_unsupported": dropped}
            if kept and not (res.data or {}).get("abstain"):
                answer = " ".join(kept)
            elif passages:
                answer = "The retrieved passages do not support a verified answer. Closest passages:\n" + _extractive_fallback()
        except _gw.LLMUnavailable:
            answer = _extractive_fallback() if passages else answer
    elif passages:
        answer = _extractive_fallback()

    total_ms = round((time.time() - t0) * 1000)
    return {
        "trace_id": f"ask-{proj}-{int(time.time())}",
        "project_id": proj,
        "answer": answer,
        "abstained": len(passages) == 0,
        "passages": passages,
        "route": "dual_qdrant+gemini_vertex_adc",
        "verification": verification,
        "embed_model": "BAAI/bge-small-en-v1.5 + BM25 + KB MatchText",
        "model": model_name,
        "timings_ms": {"total": total_ms},
        "retrieval": {
            "retrieval_mode": "hybrid_project+standards_kb",
            "searched_collections": 2 if not doc_name else 1,
            "seed_hits": len(passages),
            "kg_expanded_hits": 0,
            "max_dense_score": max((p["dense_score"] for p in passages), default=0.0),
            "dense_threshold": 0.0,
        },
    }


@app.get("/api/bridge/ingest/pending")
def bridge_pending(domain: str = "highways", project: str | None = None, refresh: bool = False) -> dict[str, Any]:
    proj = _active_project(project)
    kb_h = StandardsKBClient().health()
    return {
        "project_id": proj,
        "qdrant_online": True,
        "qdrant_url": f"local:{PROJECTS_DIR / proj / 'qdrant_db'} | KB:{kb_h.get('collection')} ({kb_h.get('points_count', 0)} pts)",
        "kb_health": kb_h,
        "pending": [],
    }


@app.post("/api/bridge/ingest/upload")
async def bridge_upload(
    files: list[UploadFile] = File(...),
    domain: str = Form("highways"),
    book_title: str = Form(""),
    project_id: str = Form(""),
) -> dict[str, Any]:
    proj = slugify_project_id(project_id.strip()) if project_id.strip() else _active_project(None)
    up_dir = PROJECTS_DIR / proj / "uploads"
    up_dir.mkdir(parents=True, exist_ok=True)
    results = []
    names = []
    for uf in files:
        fname = uf.filename or "upload.pdf"
        names.append(fname)
        dest = up_dir / fname
        dest.write_bytes(await uf.read())
        res = ingest_file(project_id=proj, file_path=dest, base_dir=PROJECTS_DIR)
        results.append(
            {
                "book_title": res["doc_name"],
                "items_indexed": res["chunks_upserted"],
                "status": "indexed",
                "qdrant_url": f"{res.get('qdrant_url', '')} ({res.get('qdrant_collection', '')})",
            }
        )
    # Refresh consistency & Suite 7 report after ingesting new project documents
    run_consistency(proj, base_dir=PROJECTS_DIR, use_ai=_llm_available())
    _VALIDATION_HISTORY[proj].clear()
    job_id = f"job-{proj}-{int(time.time())}"
    job = {
        "job_id": job_id,
        "project_id": proj,
        "status": "done",
        "stage": "indexed & validated",
        "progress_current": len(results),
        "progress_total": max(1, len(results)),
        "filenames": names,
        "results": results,
    }
    _INGEST_JOBS[job_id] = job
    return job


@app.get("/api/bridge/ingest/jobs/{job_id}")
def bridge_ingest_job(job_id: str, domain: str = "highways") -> dict[str, Any]:
    if job_id in _INGEST_JOBS:
        return _INGEST_JOBS[job_id]
    raise HTTPException(status_code=404, detail="Ingest job not found")


def _delete_project_file(project_id: str, target_name: str) -> dict[str, Any]:
    ws = ProjectWorkspace(project_id, base_dir=PROJECTS_DIR)
    manifest = ws.load_manifest()
    deleted_any = False

    if target_name in manifest.files:
        entry = manifest.files.pop(target_name)
        ws.save_manifest(manifest)
        ext_p = Path(entry.extracted_json)
        if not ext_p.is_absolute():
            ext_p = ROOT_DIR / ext_p
        if ext_p.exists():
            ext_p.unlink()
        store = ProjectQdrantStore(ws)
        try:
            store.delete_document(target_name)
        finally:
            store.close()
        deleted_any = True

    up_file = PROJECTS_DIR / ws.project_id / "uploads" / Path(target_name).name
    if up_file.exists() and up_file.is_file():
        up_file.unlink()
        deleted_any = True

    if not deleted_any:
        raise HTTPException(status_code=404, detail=f"File '{target_name}' not found in {project_id}")

    _VALIDATION_HISTORY[ws.project_id].clear()
    return {"ok": True, "project_id": ws.project_id, "deleted": target_name}


@app.delete("/api/projects/{project_id}")
def delete_project(project_id: str) -> dict[str, Any]:
    proj = slugify_project_id(project_id)
    proj_dir = (PROJECTS_DIR / proj).resolve()
    if proj_dir.parent != PROJECTS_DIR.resolve():
        raise HTTPException(status_code=400, detail="Invalid project_id")

    for j in _VALIDATION_JOBS.values():
        if j.get("project_id") == proj and j.get("status") == "running":
            if j.get("waiting_for_lock"):
                j["cancel_requested"] = True
                j["status"] = "cancelled"
                j["stage"] = "Cancelled (project deleted)"
                j["current_file"] = ""
                j["queued_files"] = []
                j["finished_at"] = time.time()
            else:
                raise HTTPException(
                    status_code=409,
                    detail=f"Project '{proj}' has a file actively extracting. Click Stop first before deleting.",
                )

    col = project_collection_name(proj)
    col_deleted = False
    mode = os.environ.get("QDRANT_PROJECT_MODE", "").strip().lower()
    if mode != "local" and DEFAULT_PROJECT_QDRANT_URL:
        try:
            qc = QdrantClient(url=DEFAULT_PROJECT_QDRANT_URL, timeout=10.0)
            try:
                if any(c.name == col for c in qc.get_collections().collections):
                    qc.delete_collection(col)
                    col_deleted = True
            finally:
                qc.close()
        except Exception:
            pass

    if not proj_dir.exists() and not col_deleted:
        raise HTTPException(status_code=404, detail=f"Project '{proj}' not found")

    if proj_dir.exists():
        shutil.rmtree(proj_dir)

    _VALIDATION_HISTORY.pop(proj, None)
    for k in [k for k, v in _VALIDATION_JOBS.items() if v.get("project_id") == proj]:
        _VALIDATION_JOBS.pop(k, None)
    for k in [k for k, v in _INGEST_JOBS.items() if v.get("project_id") == proj]:
        _INGEST_JOBS.pop(k, None)

    return {"ok": True, "deleted_project": proj, "deleted_collection": col if col_deleted else None}


@app.delete("/api/projects/{project_id}/files")
def delete_project_file(project_id: str, filename: str) -> dict[str, Any]:
    proj = _active_project(project_id)
    return _delete_project_file(proj, filename)


@app.delete("/api/bridge/ingest/books/{book_slug}")
def bridge_delete_book(book_slug: str, domain: str = "highways", project: str | None = None) -> dict[str, Any]:
    proj = _active_project(project)
    ws = ProjectWorkspace(proj, base_dir=PROJECTS_DIR)
    manifest = ws.load_manifest()
    target_name = None
    for doc_name in list(manifest.files.keys()):
        slug = re.sub(r"[^A-Za-z0-9._-]+", "_", Path(doc_name).stem)
        if slug == book_slug or doc_name == book_slug:
            target_name = doc_name
            break
    if not target_name:
        up_dir = PROJECTS_DIR / ws.project_id / "uploads"
        if up_dir.exists():
            for p in up_dir.iterdir():
                if p.is_file() and (p.name == book_slug or re.sub(r"[^A-Za-z0-9._-]+", "_", p.stem) == book_slug):
                    target_name = p.name
                    break
    if not target_name:
        raise HTTPException(status_code=404, detail=f"Document '{book_slug}' not found in {proj}")
    return _delete_project_file(proj, target_name)


@app.get("/api/validation/checklists")
def validation_checklists(project: str | None = None) -> dict[str, Any]:
    proj = _active_project(project)
    projs = _list_projects() or [proj]
    books = _load_manifest_books(proj)
    criteria = [
        {"criterion": "Scope, Highway ID & IRC Manual Consistency", "standard_ref": "Schedule D / PATSC PPT", "severity_on_fail": "critical"},
        {"criterion": "Chainage Continuity & Table Sum Arithmetic", "standard_ref": "Schedule A–D / TCS", "severity_on_fail": "minor"},
        {"criterion": "TCS Cross-Section Lengths & Widths Match", "standard_ref": "Schedule B / TCS / Cost Estimate", "severity_on_fail": "major"},
        {"criterion": "Bridge / VUP / Culvert Counts, Spans & Chainages", "standard_ref": "Schedule B / Cost Estimate / PATSC PPT", "severity_on_fail": "critical"},
        {"criterion": "Reduced-Speed Alignment vs Schedule-D Deviations", "standard_ref": "Curve Reports (HCR) / Schedule D Annex-II", "severity_on_fail": "critical"},
        {"criterion": "Cost Estimate RECAP vs PATSC Abstract & Formula Integrity", "standard_ref": "Cost Estimate / PATSC PPT", "severity_on_fail": "major"},
        {"criterion": "IRC / MoRTH / NHAI Standards & Circular Compliance", "standard_ref": "Standards KB (nh753b_reference_docling_v1)", "severity_on_fail": "major"},
        {"criterion": "Mandatory DPR Submission Completeness & BOQ Arithmetic", "standard_ref": "NHAI DPR RFP / Cost Estimate Abs-*", "severity_on_fail": "critical"},
    ]
    return {
        "projects": projs,
        "active_project": proj,
        "active_job": _latest_project_job(proj),
        "files": _project_file_statuses(proj),
        "sections": [
            {
                "domain": "highways",
                "name": "Highways & Bridges (NHAI)",
                "validation_title": f"NHAI DPR Appraisal & Consistency Validation ({proj})",
                "validation_subtitle": "Automated cross-document reconciliation, schedule verification & IRC/MoRTH/NHAI compliance",
                "standards": ["IRC:SP:84-2019", "IRC:37-2018", "IRC:6-2017", "MoRTH 5th Rev", "NHAI Circulars"],
                "sample_title": f"{proj} — Cross-Document Appraisal Run",
                "sample_text": f"Run full cross-document consistency audit across extracted {proj} schedules, Cost Estimate, Curve Reports, PATSC PPT, and TCS drawings.",
                "stats": {"books_indexed": len(books)},
                "doc_types": [
                    {
                        "id": "nhai_technical_schedules",
                        "label": "Cross-Document & Technical Schedule Audit",
                        "description": "Reconcile Schedules A–D, Cost Estimate, Curve Reports, PATSC PPT, and TCS Drawings",
                        "criteria": criteria,
                        "subsections": [
                            {"id": p, "label": p, "description": f"{len(_load_manifest_books(p))} extracted doc(s)"}
                            for p in projs
                        ],
                    }
                ],
            }
        ],
    }


@app.get("/api/validation/history")
def validation_history(domain: str = "highways", project: str | None = None, limit: int = 10) -> dict[str, Any]:
    proj = _active_project(project)
    if not _VALIDATION_HISTORY[proj] and (PROJECTS_DIR / proj).exists():
        _VALIDATION_HISTORY[proj].append(_consistency_to_validation_report(proj))
    return {"project_id": proj, "reports": _VALIDATION_HISTORY[proj][:limit]}


@app.get("/api/validation/reports/{report_id}")
def validation_report_detail(report_id: str, project: str | None = None) -> dict[str, Any]:
    for proj_reps in _VALIDATION_HISTORY.values():
        for rep in proj_reps:
            if rep["report_id"] == report_id:
                return rep
    return _consistency_to_validation_report(_active_project(project))


class _JobCancelledError(Exception):
    pass


def _execute_validation_pipeline(
    proj: str,
    saved_paths: list[Path],
    document_title: str,
    job: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if job is not None and _PIPELINE_LOCK.locked():
        job["stage"] = "Queued behind active DPR job..."
        job["waiting_for_lock"] = True
    with _PIPELINE_LOCK:
        if job is not None:
            job["waiting_for_lock"] = False
            if job.get("cancel_requested"):
                raise _JobCancelledError("Cancelled before starting.")

        warnings: list[str] = []
        ingested_ok = 0
        total_files = len(saved_paths)
        for idx, dest in enumerate(saved_paths, start=1):
            if job is not None and job.get("cancel_requested"):
                raise _JobCancelledError(f"Stopped before {dest.name} ({ingested_ok}/{total_files} completed).")
            if job is not None:
                job["current_file"] = dest.name
                job["stage"] = f"Extracting & indexing ({idx}/{total_files}): {dest.name}"
            try:
                ingest_file(project_id=proj, file_path=dest, base_dir=PROJECTS_DIR)
                ingested_ok += 1
                if job is not None:
                    job.setdefault("completed_files", []).append(dest.name)
            except Exception as exc:
                warnings.append(f"{dest.name}: {exc}")
            finally:
                gc.collect()
            if job is not None:
                job["files_done"] = idx
                job["queued_files"] = [p.name for p in saved_paths[idx:]]
                if job.get("cancel_requested"):
                    raise _JobCancelledError(
                        f"Stopped after {dest.name} ({ingested_ok}/{total_files} completed; remaining skipped)."
                    )

        if saved_paths and ingested_ok == 0:
            raise RuntimeError("; ".join(warnings) or "All uploaded files failed to ingest.")

        if job is not None and job.get("cancel_requested"):
            raise _JobCancelledError("Stopped before running audit.")

        if job is not None:
            job["current_file"] = ""
            job["queued_files"] = []
            job["warnings"] = warnings
            job["stage"] = "Running Suites 1–8 cross-document & IRC/MoRTH audit..."

        from src.api import desk as _desk

        prev_report = _desk.archive_report(proj)
        run_consistency(proj, base_dir=PROJECTS_DIR, use_ai=_llm_available())
        carried = _desk.carry_forward_reviews(proj, prev_report)
        if job is not None and carried:
            job["carried_forward"] = carried
        rep = _consistency_to_validation_report(proj)
        if document_title.strip():
            rep["document_title"] = document_title.strip()
        if warnings:
            rep.setdefault("missing_sections", [])
            rep["upload_warnings"] = warnings
        _VALIDATION_HISTORY[proj].insert(0, rep)
        return rep


def _validation_worker(
    job_id: str,
    proj: str,
    saved_paths: list[Path],
    document_title: str,
) -> None:
    job = _VALIDATION_JOBS[job_id]
    try:
        rep = _execute_validation_pipeline(proj, saved_paths, document_title, job=job)
        job["report"] = rep
        job["status"] = "done"
        job["stage"] = "Audit complete"
    except _JobCancelledError as exc:
        job["status"] = "cancelled"
        job["stage"] = str(exc) or "Stopped by user"
        job["queued_files"] = []
    except Exception as exc:
        job["status"] = "error"
        job["error"] = str(exc)
        job["stage"] = "Failed"
    finally:
        job["current_file"] = ""
        job["finished_at"] = time.time()


@app.get("/api/validation/jobs/{job_id}")
def validation_job_status(job_id: str) -> dict[str, Any]:
    job = _VALIDATION_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Validation job not found")
    return job


@app.post("/api/validation/jobs/{job_id}/cancel")
def validation_job_cancel(job_id: str) -> dict[str, Any]:
    job = _VALIDATION_JOBS.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Validation job not found")
    if job.get("status") != "running":
        return {"ok": True, "job_id": job_id, "status": job.get("status"), "message": "Job is not running."}
    job["cancel_requested"] = True
    if job.get("waiting_for_lock"):
        job["status"] = "cancelled"
        job["stage"] = "Cancelled while queued"
        job["current_file"] = ""
        job["queued_files"] = []
        job["finished_at"] = time.time()
    else:
        cur = job.get("current_file") or "current step"
        job["stage"] = f"Stopping after {cur} (remaining queued files skipped)…"
    return {"ok": True, "job_id": job_id, "status": job.get("status"), "stage": job.get("stage")}


@app.post("/api/validation/run")
async def validation_run(
    domain: str = Form("highways"),
    project_id: str = Form(""),
    doc_type: str = Form("nhai_technical_schedules"),
    doc_subsection: str = Form(""),
    document_title: str = Form(""),
    document_text: str = Form(""),
    focus_notes: str = Form(""),
    async_job: str = Form("0"),
    files: list[UploadFile] = File(default=[]),
) -> dict[str, Any]:
    chosen = project_id.strip() or doc_subsection.strip() or DEFAULT_PROJECT
    proj = slugify_project_id(chosen)
    ProjectWorkspace(proj, base_dir=PROJECTS_DIR)
    saved_paths: list[Path] = []
    if files:
        up_dir = PROJECTS_DIR / proj / "uploads"
        up_dir.mkdir(parents=True, exist_ok=True)
        for uf in files:
            raw_name = Path(uf.filename or "").name
            if raw_name:
                dest = up_dir / raw_name
                dest.write_bytes(await uf.read())
                saved_paths.append(dest)

    job_id = f"valjob-{proj}-{int(time.time() * 1000)}"
    job: dict[str, Any] = {
        "job_id": job_id,
        "project_id": proj,
        "status": "running",
        "stage": (
            f"Queued {len(saved_paths)} file(s) for extraction..."
            if saved_paths
            else "Running Suites 1–8 cross-document & IRC/MoRTH audit..."
        ),
        "current_file": saved_paths[0].name if saved_paths else "",
        "queued_files": [p.name for p in saved_paths],
        "completed_files": [],
        "files_done": 0,
        "files_total": len(saved_paths),
        "cancel_requested": False,
        "waiting_for_lock": False,
        "warnings": [],
        "error": "",
        "report": None,
        "started_at": time.time(),
        "finished_at": None,
    }
    _VALIDATION_JOBS[job_id] = job

    if async_job.strip().lower() in {"1", "true", "yes"}:
        t = threading.Thread(
            target=_validation_worker,
            args=(job_id, proj, saved_paths, document_title),
            daemon=True,
        )
        t.start()
        return {
            "job_id": job_id,
            "project_id": proj,
            "status": "running",
            "stage": job["stage"],
            "files_total": len(saved_paths),
        }

    try:
        rep = await asyncio.to_thread(
            _execute_validation_pipeline, proj, saved_paths, document_title, job
        )
        job["report"] = rep
        job["status"] = "done"
        job["stage"] = "Audit complete"
        job["current_file"] = ""
        job["finished_at"] = time.time()
        return rep
    except Exception as exc:
        job["status"] = "error"
        job["error"] = str(exc)
        job["stage"] = "Failed"
        job["current_file"] = ""
        job["finished_at"] = time.time()
        if isinstance(exc, RuntimeError):
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        raise


@app.post("/api/validation/review")
def validation_review(payload: dict[str, Any]) -> dict[str, Any]:
    proj = _active_project(payload.get("project_id"))
    obs_id = str(payload.get("obs_id", "")).strip()
    status = str(payload.get("review_status", "PENDING_OFFICER_REVIEW")).strip()
    note = str(payload.get("officer_note", "")).strip()
    if status not in {"PENDING_OFFICER_REVIEW", "CONFIRMED_BY_OFFICER", "DISMISSED_BY_OFFICER"}:
        raise HTTPException(status_code=400, detail="Invalid review_status")

    rep_path = PROJECTS_DIR / proj / "consistency_report.json"
    if not rep_path.exists():
        raise HTTPException(status_code=404, detail="Consistency report not found")
    rep = json.loads(rep_path.read_text(encoding="utf-8"))
    updated = False
    for o in rep.get("observations", []):
        if o.get("obs_id") == obs_id:
            o["review_status"] = status
            o["officer_note"] = note
            updated = True
            break
    if not updated:
        raise HTTPException(status_code=404, detail=f"Observation {obs_id} not found")
    rep_path.write_text(json.dumps(rep, indent=2), encoding="utf-8")

    # Sync in-memory cache
    for cached in _VALIDATION_HISTORY[proj]:
        for f in cached.get("findings", []):
            if f.get("obs_id") == obs_id:
                f["review_status"] = status
                f["officer_note"] = note
    return {"ok": True, "obs_id": obs_id, "review_status": status, "officer_note": note}


@app.get("/api/validation/export.xlsx")
def validation_export_xlsx(project: str | None = None) -> StreamingResponse:
    proj = _active_project(project)
    rep_path = PROJECTS_DIR / proj / "consistency_report.json"
    if not rep_path.exists():
        run_consistency(proj, base_dir=PROJECTS_DIR, use_ai=False)
    rep = json.loads(rep_path.read_text(encoding="utf-8"))

    wb = openpyxl.Workbook()
    ws_sum = wb.active
    ws_sum.title = "Summary"
    ws_sum.append(["NHAI DPR Validation & Consistency Report", proj])
    ws_sum.append(["Generated At", rep.get("generated_at", "")])
    ws_sum.append(["Documents Checked", ", ".join(rep.get("documents_checked", []))])
    ws_sum.append(["Total Observations", len(rep.get("observations", []))])
    for sev, cnt in rep.get("severity_counts", {}).items():
        ws_sum.append([f"Severity: {sev}", cnt])

    ws_obs = wb.create_sheet("Observations")
    headers = [
        "Obs ID", "Severity", "Suite", "Title", "Description",
        "Evidence A (Doc / Page / Value)", "Evidence B (Doc / Page / Value)",
        "Delta", "Suggested Action", "Officer Review Status", "Officer Note",
    ]
    ws_obs.append(headers)
    hdr_fill = PatternFill("solid", fgColor="1E293B")
    hdr_font = Font(color="FFFFFF", bold=True)
    for cell in ws_obs[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font

    for o in rep.get("observations", []):
        ea = o.get("evidence_a") or {}
        eb = o.get("evidence_b") or {}
        ea_str = f"{ea.get('doc_name', '')} | {ea.get('page_or_sheet', '')} | {ea.get('raw_value', '')}" if ea else ""
        eb_str = f"{eb.get('doc_name', '')} | {eb.get('page_or_sheet', '')} | {eb.get('raw_value', '')}" if eb else ""
        ws_obs.append([
            o.get("obs_id", ""),
            o.get("severity", ""),
            o.get("suite", ""),
            o.get("title", ""),
            o.get("description", ""),
            ea_str,
            eb_str,
            o.get("delta", ""),
            o.get("suggested_action", ""),
            o.get("review_status", "PENDING_OFFICER_REVIEW"),
            o.get("officer_note", ""),
        ])

    ws_comp = wb.create_sheet("Completeness Matrix")
    comp_headers = [
        "Deliverable ID", "Mandatory DPR Deliverable", "Status",
        "Matched Submission(s)", "Standard / Circular Reference", "Notes",
    ]
    ws_comp.append(comp_headers)
    for cell in ws_comp[1]:
        cell.fill = hdr_fill
        cell.font = hdr_font
    for item in rep.get("completeness_matrix", []):
        ws_comp.append([
            item.get("id", ""),
            item.get("deliverable", ""),
            item.get("status", ""),
            ", ".join(item.get("matched_docs", [])),
            item.get("standard_ref", ""),
            item.get("note", ""),
        ])

    buf = BytesIO()
    wb.save(buf)
    buf.seek(0)
    return StreamingResponse(
        buf,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="NHAI_DPR_Consistency_{proj}.xlsx"'},
    )


@app.get("/api/connectors/types")
def conn_types() -> list[Any]:
    return []


@app.get("/api/connectors/presets")
def conn_presets() -> list[Any]:
    return []


@app.get("/api/connectors")
def connectors() -> dict[str, Any]:
    return {"connectors": []}


@app.get("/api/agents/catalog")
def agents_catalog() -> dict[str, Any]:
    return {"kinds": [], "categories": {}, "templates": [], "workflow": {"templates": []}}


@app.get("/api/agents")
def agents_list(domain: str = "highways") -> list[Any]:
    return []


@app.get("/api/skills")
def skills() -> list[Any]:
    return []


@app.get("/api/memory")
def memory() -> list[Any]:
    return []


@app.get("/api/policy")
def policy() -> dict[str, Any]:
    return {
        "models": {"routes": {"chat": os.environ.get("OPENCODE_VISION_MODEL", "deepseek-v4.1-flash")}, "providers": {"chat": "OpenCode Go"}, "bundle": "nhai-dpr-v1", "byo_api_fallback": True},
        "pack_layers": ["Project Schedule-D", "NHAI Circulars", "MoRTH Specs", "Base IRC Codes"],
        "guardrails": {"citation_required": True, "human_review_required": True},
        "roles": {"nhai_ro": ["ask", "validate", "curate", "audit"]},
    }


@app.get("/api/audit")
def audit() -> dict[str, Any]:
    return {"records": []}


@app.get("/api/documents")
def documents() -> list[Any]:
    return []


from src.api.desk import router as _desk_router  # noqa: E402  (needs the names above)

app.include_router(_desk_router)
