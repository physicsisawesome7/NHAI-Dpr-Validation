from __future__ import annotations

import json
import os
from pathlib import Path
import re
from typing import Any

from dotenv import load_dotenv
import httpx

from src.dpr_ingest.project_store import ProjectWorkspace
from src.dpr_ingest.qdrant_store import ProjectQdrantStore

from .kb_client import StandardsKBClient
from .models import ConsistencyObservation, SourceRef
from .normalizers import NormalizedProjectData

SUITE_NAME = "Suite 7: IRC / MoRTH / NHAI Standards Compliance"

# IRC:SP:84-2019 / IRC:73-2023 Ruling and Absolute Minimum Radii (plain/rolling terrain)
_MIN_RADIUS_BY_SPEED: dict[int, tuple[float, float]] = {
    100: (400.0, 250.0),
    80: (250.0, 155.0),
    65: (155.0, 95.0),
    50: (90.0, 60.0),
    40: (60.0, 30.0),
}

# Topic-paired retrieval plan: matches specific DPR technical claims against top IRC/MoRTH/NHAI clauses
_KB_AUDIT_TOPICS: list[dict[str, Any]] = [
    {
        "topic": "Typical Cross Section Geometry (Paved/Earthen Shoulders, Median, PROW)",
        "proj_q": "TCS paved shoulder earthen shoulder median PROW carriageway width",
        "kb_q": "Width of Shoulder paved earthen open country built up four lane",
        "pref_docs": ["IRC:SP:84-2019", "NHAI-11.105", "MoRTH-Shoulder"],
    },
    {
        "topic": "Pavement Design, Bitumen Grade, CBR, MSA & Crust Composition",
        "proj_q": "pavement crust CBR MSA bitumen grade VG-40 VG-30 CRMB BC DBM",
        "kb_q": "bitumen grade VG-40 VG-30 CBR MSA IRC:37-2018",
        "pref_docs": ["IRC:37-2018", "MoRTH-Bitumen-Grade", "MoRTH"],
    },
    {
        "topic": "Road Safety, Crash Barriers, Gantries, Signage & Lighting (Schedule C)",
        "proj_q": "crash barrier W-beam end terminal gantry signage IRC 67 IRC 119 highway lighting",
        "kb_q": "crash barrier W-beam end terminals IRC:119 signage IRC:67",
        "pref_docs": ["IRC:119-2015", "IRC:67-2022", "MoRTH-Highway-Signage"],
    },
    {
        "topic": "RS / RE Walls, Precast Concrete, Reinforcing Steel & Proof Checking",
        "proj_q": "Reinforced Soil Wall RS Wall RE Wall precast concrete reinforcing steel",
        "kb_q": "RS wall reinforced soil precast concrete NHAI-13.28 NHAI-18.140 IS 1786",
        "pref_docs": ["MoRTH RW/NH-35083", "NHAI-13.28", "NHAI-18.140", "IS 1786"],
    },
    {
        "topic": "Structures, Bridges, Underpass Clearances & Design Loading",
        "proj_q": "VUP LVUP PUP Flyover vertical clearance horizontal clearance roadway width skew",
        "kb_q": "Vertical horizontal clearance VUP LVUP 5.5 m 20 m IRC:SP:84 IRC:6-2017",
        "pref_docs": ["IRC:SP:84-2019", "IRC:SP:90-2023", "IRC:6-2017"],
    },
    {
        "topic": "Alignment Design Speed, Curve Radius & Service/Slip Roads",
        "proj_q": "design speed curve radius superelevation service road slip road deviation",
        "kb_q": "high speed NH design speed radius superelevation service road",
        "pref_docs": ["NHAI-10.2.51", "MoRTH-Service", "IRC:73-2023", "IRC:SP:84-2019"],
    },
]


def _kb_source_ref(hits: list[dict[str, Any]], fallback_doc: str) -> SourceRef:
    if not hits:
        return SourceRef(doc_name=fallback_doc, page_or_sheet="-", raw_value="Standard reference (KB unavailable)")
    top = hits[0]
    snippet = re.sub(r"\s+", " ", str(top.get("text") or "")).strip()[:220]
    return SourceRef(
        doc_name=str(top.get("document") or fallback_doc),
        page_or_sheet=f"p.{top.get('pdf_page')}" if top.get("pdf_page") is not None else "-",
        raw_value=snippet,
    )


def _check_tcs_against_kb(
    norm: NormalizedProjectData, kb: StandardsKBClient
) -> list[ConsistencyObservation]:
    obs: list[ConsistencyObservation] = []
    tcs_entries: list[tuple[str, Any, dict[str, Any]]] = []
    seen_tcs: set[str] = set()
    for doc_name, data in sorted(norm.docs.items()):
        for ch in data.get("chunks", []):
            meta = ch.get("metadata", {}) or {}
            ve = meta.get("vision_extracted") or meta.get("tcs_cad_geometry")
            if isinstance(ve, dict) and ve.get("image_type") == "TCS_DRAWING":
                tid = str(ve.get("tcs_id") or "")
                # Group by tcs_id so duplicate sheets only trigger one clean finding per TCS variant
                if tid and tid in seen_tcs:
                    continue
                if tid:
                    seen_tcs.add(tid)
                tcs_entries.append((doc_name, ch.get("page_or_sheet", ""), ve))

    if not tcs_entries:
        return obs

    shoulder_hits = kb.search(
        "Width of Shoulder paved earthen open country built up",
        top_k=3,
        preferred_docs=["IRC:SP:84-2019", "NHAI-11.105", "MoRTH-Shoulder"],
    )
    median_hits = kb.search(
        "median width four lane raised depressed crash barrier",
        top_k=3,
        preferred_docs=["IRC:SP:84-2019", "IRC:73-2023"],
    )
    prow_hits = kb.search(
        "Recommended Right-of-Way for Highways",
        top_k=3,
        preferred_docs=["IRC:73-2023", "IRC:SP:84-2019"],
    )

    shld_flagged: list[tuple[str, Any, dict[str, Any]]] = []
    med_flagged: list[tuple[str, Any, dict[str, Any]]] = []
    prow_flagged: list[tuple[str, Any, dict[str, Any]]] = []
    for doc_name, pno, ve in tcs_entries:
        paved = ve.get("paved_shoulder_m")
        median = ve.get("median_width_m")
        prow = ve.get("prow_m")
        if paved is not None and float(paved) < 2.0:
            shld_flagged.append((doc_name, pno, ve))
        if median is not None and float(median) < 4.5:
            med_flagged.append((doc_name, pno, ve))
        if prow is not None and float(prow) < 45.0:
            prow_flagged.append((doc_name, pno, ve))

    if shld_flagged:
        doc_name, pno, ve = shld_flagged[0]
        tcs_list = ", ".join(str(x[2].get("tcs_id") or "TCS") for x in shld_flagged[:6])
        paved = ve.get("paved_shoulder_m")
        earthen = ve.get("earthen_shoulder_m")
        obs.append(
            ConsistencyObservation(
                obs_id=f"S7-TCS-SHLD-{ve.get('tcs_id') or 'TCS'}",
                suite=SUITE_NAME,
                severity="Major",
                title=f"{len(shld_flagged)} TCS variant(s) ({tcs_list}) have paved/earthen shoulder width vs IRC:SP:84 & MoRTH Circular",
                description=(
                    f"{ve.get('tcs_id')} specifies paved shoulder = {paved} m and earthen shoulder = {earthen} m. "
                    "MoRTH/NHAI shoulder circulars and IRC:SP:84 open-country standards prescribe wider shoulders (up to 2.0 m paved / 2.0 m earthen in open terrain) unless justified as constrained/built-up or approved in Schedule-D."
                ),
                evidence_a=SourceRef(
                    doc_name=doc_name,
                    page_or_sheet=pno,
                    raw_value=f"{tcs_list}: Paved shoulder={paved} m, Earthen shoulder={earthen} m",
                ),
                evidence_b=_kb_source_ref(shoulder_hits, "IRC:SP:84-2019 / MoRTH Shoulder Circular"),
                delta=f"Paved: {paved} m (check 1.5m constrained vs 2.0m standard); Earthen: {earthen} m",
                suggested_action="Confirm terrain classification (open vs built-up/widening) and record any shoulder relaxation in Schedule-D Annexure.",
            )
        )

    if med_flagged:
        doc_name, pno, ve = med_flagged[0]
        tcs_list = ", ".join(str(x[2].get("tcs_id") or "TCS") for x in med_flagged[:6])
        median = ve.get("median_width_m")
        obs.append(
            ConsistencyObservation(
                obs_id=f"S7-TCS-MED-{ve.get('tcs_id') or 'TCS'}",
                suite=SUITE_NAME,
                severity="Advisory",
                title=f"{len(med_flagged)} TCS variant(s) ({tcs_list}) use narrow median ({median} m < 4.5 m) with NJ crash barrier",
                description=(
                    f"{ve.get('tcs_id')} adopts a {median} m median with rigid crash barrier instead of standard 4.5–5.0 m open-country depressed median under IRC:SP:84-2019."
                ),
                evidence_a=SourceRef(
                    doc_name=doc_name,
                    page_or_sheet=pno,
                    raw_value=f"{tcs_list}: Median={median} m",
                ),
                evidence_b=_kb_source_ref(median_hits, "IRC:SP:84-2019"),
                delta=f"{round(4.5 - float(median), 2)} m narrower than 4.5 m depressed median",
                suggested_action="Verify NJ crash barrier design & sight-distance clearance on curves along narrow median.",
            )
        )

    if prow_flagged:
        doc_name, pno, ve = prow_flagged[0]
        tcs_list = ", ".join(str(x[2].get("tcs_id") or "TCS") for x in prow_flagged[:6])
        prow = ve.get("prow_m")
        obs.append(
            ConsistencyObservation(
                obs_id=f"S7-TCS-ROW-{ve.get('tcs_id') or 'TCS'}",
                suite=SUITE_NAME,
                severity="Major",
                title=f"{len(prow_flagged)} TCS variant(s) ({tcs_list}) show PROW {prow} m (< 45–60 m 4-lane reference)",
                description=(
                    f"{ve.get('tcs_id')} shows minimum PROW = {prow} m (requiring retaining/toe walls to contain embankment within PROW). Verify Schedule-D/land acquisition adequacy for 4-laning."
                ),
                evidence_a=SourceRef(
                    doc_name=doc_name,
                    page_or_sheet=pno,
                    raw_value=f"{tcs_list}: Minimum PROW = {prow} m",
                ),
                evidence_b=_kb_source_ref(prow_hits, "IRC:SP:84-2019"),
                delta=f"{round(45.0 - float(prow), 1)} m below 45 m reference ROW",
                suggested_action="Verify toe/retaining wall chainages in Schedule-B/Cost Estimate cover all constrained 30 m ROW stretches.",
            )
        )

    return obs


def _check_curves_against_kb(
    norm: NormalizedProjectData, kb: StandardsKBClient
) -> list[ConsistencyObservation]:
    obs: list[ConsistencyObservation] = []
    curves = [iv for iv in norm.intervals if iv.kind == "curve_speed"]
    if not curves:
        return obs

    radius_hits = kb.search(
        "Minimum Curve Radius design speed ruling absolute",
        top_k=3,
        preferred_docs=["IRC:73-2023", "IRC:SP:84-2019", "IRC:38-1988"],
    )

    sub_abs: list[tuple[Any, float, float, float]] = []
    sub_ruling: list[tuple[Any, float, float, float]] = []
    for iv in curves:
        spd = iv.extra.get("speed_kmph")
        rad = iv.extra.get("radius_m")
        if spd is None or rad is None:
            continue
        spd_i = int(round(float(spd)))
        if spd_i not in _MIN_RADIUS_BY_SPEED:
            continue
        ruling_r, abs_r = _MIN_RADIUS_BY_SPEED[spd_i]
        if float(rad) < abs_r:
            sub_abs.append((iv, float(rad), ruling_r, abs_r))
        elif float(rad) < ruling_r:
            sub_ruling.append((iv, float(rad), ruling_r, abs_r))

    if sub_abs:
        iv, rad, ruling_r, abs_r = sub_abs[0]
        obs.append(
            ConsistencyObservation(
                obs_id="S7-CRV-ABS-01",
                suite=SUITE_NAME,
                severity="Critical",
                title=f"{len(sub_abs)} horizontal curve(s) fall below IRC absolute minimum radius for stated speed",
                description=(
                    f"Example: {iv.source.raw_value} has R={rad} m, below absolute minimum {abs_r} m "
                    f"(ruling {ruling_r} m) for {int(iv.extra['speed_kmph'])} km/h."
                ),
                evidence_a=iv.source,
                evidence_b=_kb_source_ref(radius_hits, "IRC:SP:84-2019 / IRC:73-2023"),
                delta=f"R={rad} m < {abs_r} m absolute min ({len(sub_abs)} stretch(es))",
                suggested_action="Correct posted design speed, increase curve radius, or include explicit speed-deviation entry in Schedule-D Annexure-II.",
            )
        )
    elif sub_ruling:
        iv, rad, ruling_r, abs_r = sub_ruling[0]
        obs.append(
            ConsistencyObservation(
                obs_id="S7-CRV-RUL-01",
                suite=SUITE_NAME,
                severity="Minor",
                title=f"{len(sub_ruling)} curve(s) between absolute and ruling minimum radius",
                description=(
                    f"Example: {iv.source.raw_value} has R={rad} m, below ruling minimum {ruling_r} m "
                    f"(above absolute min {abs_r} m) for {int(iv.extra['speed_kmph'])} km/h."
                ),
                evidence_a=iv.source,
                evidence_b=_kb_source_ref(radius_hits, "IRC:SP:84-2019 / IRC:73-2023"),
                delta=f"{len(sub_ruling)} curve(s) below ruling minimum radius",
                suggested_action="Confirm superelevation and transition length satisfy IRC:73-2023 / IRC:SP:84-2019.",
            )
        )
    return obs


def _check_structures_and_specs_kb(
    norm: NormalizedProjectData, kb: StandardsKBClient
) -> list[ConsistencyObservation]:
    obs: list[ConsistencyObservation] = []

    underpasses = [st for st in norm.structures if st.category in {"VUP", "LVUP", "SVUP", "PUP"}]
    if underpasses:
        vup_hits = kb.search(
            "Vertical and horizontal clearance Vehicular Underpass VUP 5.5 m 20 m",
            top_k=3,
            preferred_docs=["IRC:SP:84-2019", "IRC:SP:90-2023"],
        )
        low_vups = []
        for st in underpasses:
            m = re.search(r"x\s*(\d+(?:\.\d+)?)\s*(?:m)?$", st.span_raw or "", re.I)
            if st.category == "VUP" and m and float(m.group(1)) < 5.5 and float(m.group(1)) >= 2.5:
                low_vups.append((st, float(m.group(1))))
        if low_vups:
            st, clr = low_vups[0]
            obs.append(
                ConsistencyObservation(
                    obs_id="S7-STR-VUP-CLR",
                    suite=SUITE_NAME,
                    severity="Critical",
                    title=f"VUP clearance ({clr} m) below IRC:SP:84 minimum 5.5 m",
                    description=f"{st.category} at {st.source.chainage or st.source.raw_value} lists clearance/height {clr} m (< 5.5 m IRC:SP:84 Cl. 2.10.2 minimum).",
                    evidence_a=st.source,
                    evidence_b=_kb_source_ref(vup_hits, "IRC:SP:84-2019"),
                    delta=f"{round(5.5 - clr, 2)} m below 5.5 m VUP vertical clearance",
                    suggested_action="Increase VUP vertical clearance to >= 5.5 m or reclassify structure with Schedule-D approval.",
                )
            )

    if norm.underpass_clearances:
        vup_hits = kb.search(
            "Vertical and horizontal clearance Vehicular Underpass VUP 5.5 m 20 m",
            top_k=3,
            preferred_docs=["IRC:SP:84-2019", "IRC:SP:90-2023"],
        )
        req_min = {"VUP": (5.5, 20.0), "LVUP": (4.0, 12.0), "SVUP": (4.0, 7.0)}
        for uc in norm.underpass_clearances:
            cat = uc["category"]
            if cat in req_min:
                min_v, min_h = req_min[cat]
                if uc["vertical_m"] < min_v or (uc.get("horizontal_m") is not None and uc["horizontal_m"] < min_h):
                    obs.append(
                        ConsistencyObservation(
                            obs_id=f"S7-SB-CLR-{cat}",
                            suite=SUITE_NAME,
                            severity="Critical",
                            title=f"Schedule B {cat} clearance ({uc['vertical_m']}m x {uc.get('horizontal_m')}m) below IRC:SP:84 minimum",
                            description=f"{uc['doc_name']} §2.6 declares {cat} clearance {uc['vertical_m']} m (V) x {uc.get('horizontal_m')} m (H), below IRC:SP:84 ({min_v} m x {min_h} m).",
                            evidence_a=SourceRef(doc_name=uc["doc_name"], page_or_sheet=uc["page"], raw_value=uc["raw"]),
                            evidence_b=_kb_source_ref(vup_hits, "IRC:SP:84-2019"),
                            delta=f"Required: {min_v}m V x {min_h}m H",
                            suggested_action=f"Update Schedule B §2.6 {cat} clearance to satisfy IRC:SP:84 Cl. 2.10.2.",
                        )
                    )

    bc_sb = [c for c in norm.pavement_crusts if c["layer"].strip().upper() == "BC"]
    if bc_sb:
        sb_bc_mm = bc_sb[0]["thickness_mm"]
        for dn, d in norm.docs.items():
            if "tcs" not in dn.lower() or "schedule" in dn.lower():
                continue
            for ch in d.get("chunks", []):
                m_bc = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*BC\b", ch.get("text", ""), re.I)
                if m_bc and abs(float(m_bc.group(1)) - sb_bc_mm) >= 1.0:
                    tcs_bc_mm = float(m_bc.group(1))
                    pav_hits = kb.search("Bituminous Concrete BC DBM minimum crust IRC:37", top_k=3, preferred_docs=["IRC:37-2018", "IRC:SP:84-2019"])
                    obs.append(
                        ConsistencyObservation(
                            obs_id="S7-CRUST-BC-MISMATCH",
                            suite=SUITE_NAME,
                            severity="Critical",
                            title=f"Bituminous Concrete (BC) thickness mismatch: Schedule B ({sb_bc_mm:.0f} mm) vs TCS Drawing ({tcs_bc_mm:.0f} mm)",
                            description=(
                                f"{bc_sb[0]['doc_name']} §5.3.1 mandates minimum {sb_bc_mm:.0f} mm BC, whereas {dn} (p.{ch.get('page_or_sheet')}) shows {tcs_bc_mm:.0f} mm BC."
                            ),
                            evidence_a=SourceRef(doc_name=bc_sb[0]["doc_name"], page_or_sheet=bc_sb[0]["page"], raw_value=f"5.3.1 Minimum BC = {sb_bc_mm:.0f} mm"),
                            evidence_b=SourceRef(doc_name=dn, page_or_sheet=ch.get("page_or_sheet"), raw_value=f"TCS Drawing specifies {tcs_bc_mm:.0f} mm BC (vs {_kb_source_ref(pav_hits, 'IRC:37-2018').doc_name})"),
                            delta=f"{tcs_bc_mm - sb_bc_mm:+.0f} mm BC",
                            suggested_action="Align TCS drawing crust thickness with Schedule B §5.3.1 and Pavement Design Report (IRC:37-2018).",
                        )
                    )
                    break
            break

    morth5_hits: list[SourceRef] = []
    for doc_name, data in norm.docs.items():
        for ch in data.get("chunks", []):
            txt = ch.get("text", "")
            if re.search(r"MoRTH[^.\n]{0,40}5th\s+Revision|Fifth\s+Revision", txt, re.I):
                morth5_hits.append(
                    SourceRef(
                        doc_name=doc_name,
                        page_or_sheet=ch.get("page_or_sheet"),
                        raw_value=txt[:180].strip(),
                    )
                )
                break
    if morth5_hits:
        trans_hits = kb.search(
            "Specifications for Road and Bridge Works 5th Revision Sixth Revision",
            top_k=3,
            preferred_docs=["MoRTH"],
        )
        obs.append(
            ConsistencyObservation(
                obs_id="S7-SPEC-MORTH5",
                suite=SUITE_NAME,
                severity="Advisory",
                title="MoRTH 5th Revision cited — verify applicability against 6th Revision / latest circulars",
                description=(
                    f"{morth5_hits[0].doc_name} specifies MoRTH 5th Revision. Confirm tender cut-off date and update referenced clauses if MoRTH 6th Revision or 2024–2026 circulars govern."
                ),
                evidence_a=morth5_hits[0],
                evidence_b=_kb_source_ref(trans_hits, "MoRTH Specifications / Transition Circular"),
                delta="5th Revision vs current MoRTH/NHAI circulars",
                suggested_action="Cross-check bid/RFP date against MoRTH circular applicability in Schedule-D.",
            )
        )
    return obs


def _check_standards_with_ai(
    project_id: str,
    norm: NormalizedProjectData,
    kb: StandardsKBClient,
) -> list[ConsistencyObservation]:
    """Topic-paired Dual-Qdrant compliance check: pairs top Project Qdrant chunks directly against top Standards KB clauses."""
    from src.llm import gateway as _gw

    if not _gw.available():
        return []

    ws = ProjectWorkspace(project_id, base_dir=norm.project_dir.parent)
    topic_pairs: list[dict[str, Any]] = []
    store = ProjectQdrantStore(ws)
    try:
        for spec in _KB_AUDIT_TOPICS:
            p_hits = store.search(spec["proj_q"], top_k=2)
            k_hits = kb.search(spec["kb_q"], top_k=2, preferred_docs=spec["pref_docs"])
            if not p_hits or not k_hits:
                continue
            topic_pairs.append(
                {
                    "topic": spec["topic"],
                    "project_evidence": [
                        {
                            "doc": h.get("doc_name", ""),
                            "page_or_sheet": h.get("page_or_sheet", ""),
                            "excerpt": str(h.get("text") or "")[:450],
                        }
                        for h in p_hits
                    ],
                    "standard_clauses": [
                        {
                            "document": kh.get("document", ""),
                            "pdf_page": kh.get("pdf_page", ""),
                            "excerpt": str(kh.get("text") or "")[:450],
                        }
                        for kh in k_hits
                    ],
                }
            )
    finally:
        store.close()

    if not topic_pairs:
        return []

    from src.llm import gateway
    from src.llm.verify import find_quote

    schema = {
        "type": "object",
        "properties": {"findings": {"type": "array", "items": {"type": "object", "properties": {
            "severity": {"type": "string", "enum": ["Critical", "Major", "Minor", "Advisory"]},
            "title": {"type": "string"}, "description": {"type": "string"},
            "dpr_doc": {"type": "string"}, "dpr_page": {"type": "string"}, "dpr_quote": {"type": "string"},
            "std_doc": {"type": "string"}, "std_page": {"type": "string"}, "std_quote": {"type": "string"},
            "delta": {"type": "string"}, "suggested_action": {"type": "string"}},
            "required": ["severity", "title", "description", "dpr_doc", "dpr_page", "dpr_quote", "std_doc",
                         "std_page", "std_quote", "delta", "suggested_action"]}}},
        "required": ["findings"],
    }
    prompt = (
        "You are assisting an NHAI DPR appraisal officer. For each TOPIC_PAIR compare `project_evidence` with "
        "`standard_clauses` (IRC / MoRTH / NHAI). Report ONLY concrete non-compliances or parameter mismatches that "
        "the excerpts themselves demonstrate. Skip anything that needs information not shown. Do not repeat curve "
        "radius or 50 mm vs 40 mm BC checks. dpr_quote and std_quote must be copied verbatim from the excerpts.\n\n"
        f"TOPIC_PAIRS:\n{json.dumps(topic_pairs, ensure_ascii=False)}"
    )
    try:
        res = gateway.generate(prompt, schema=schema, max_tokens=4000, task="suite7:standards")
    except gateway.LLMUnavailable:
        return []
    proj_text = "\n".join(e["excerpt"] for tp in topic_pairs for e in tp["project_evidence"])
    std_text = "\n".join(e["excerpt"] for tp in topic_pairs for e in tp["standard_clauses"])
    obs: list[ConsistencyObservation] = []
    for item in (res.data or {}).get("findings", []):
        if not (find_quote(item.get("dpr_quote", ""), proj_text)[0] and find_quote(item.get("std_quote", ""), std_text)[0]):
            continue
        sev = item.get("severity", "Major")
        sev = sev if sev in {"Critical", "Major", "Minor", "Advisory"} else "Minor"
        # The quotes are verbatim, but reading a figure out of them is still the model's interpretation:
        # cap AI compliance findings at Minor, and at Advisory when the DPR quote is a bare row of numbers.
        words = re.findall(r"[A-Za-z]{3,}", str(item.get("dpr_quote") or ""))
        if len(words) < 2:
            sev = "Advisory"
        elif sev in {"Critical", "Major"}:
            sev = "Minor"
        obs.append(
            ConsistencyObservation(
                obs_id=f"S7-AI-{len(obs) + 1:02d}",
                suite=SUITE_NAME,
                severity=sev,
                title=item.get("title", "Standards compliance finding"),
                description=item.get("description", "") + f" [AI-assisted ({res.model}); DPR and code quotes verified verbatim; "
                            "the reading of the figures is the model's and needs an engineer's confirmation]",
                evidence_a=SourceRef(doc_name=str(item.get("dpr_doc") or "Project DPR"), page_or_sheet=str(item.get("dpr_page") or "-"),
                                     raw_value=str(item.get("dpr_quote") or "")),
                evidence_b=SourceRef(doc_name=str(item.get("std_doc") or "IRC / MoRTH KB"), page_or_sheet=str(item.get("std_page") or "-"),
                                     raw_value=str(item.get("std_quote") or "")),
                delta=item.get("delta") or "",
                suggested_action=item.get("suggested_action", "Verify compliance with governing IRC/MoRTH standard."),
            )
        )
    return obs


def check_suite_7_standards(
    project_id: str,
    norm: NormalizedProjectData,
    use_ai: bool = True,
    kb: StandardsKBClient | None = None,
) -> list[ConsistencyObservation]:
    """Validate project DPR parameters against nh753b_reference_docling_v1 standards KB."""
    client = kb or StandardsKBClient()
    health = client.health()
    if not health.get("ok"):
        return [
            ConsistencyObservation(
                obs_id="S7-KB-OFFLINE",
                suite=SUITE_NAME,
                severity="Advisory",
                title="Standards Knowledge Base unavailable during run",
                description=f"Could not connect to {client.url} ({client.collection_name}): {health.get('error', 'unreachable')}.",
                evidence_a=SourceRef(doc_name=project_id, raw_value="DPR Consistency Audit"),
                evidence_b=SourceRef(doc_name=client.collection_name, raw_value=client.url),
                suggested_action="Ensure Qdrant is running on 127.0.0.1:6333 to enable IRC/MoRTH standards validation.",
            )
        ]

    obs: list[ConsistencyObservation] = []
    obs.extend(_check_tcs_against_kb(norm, client))
    obs.extend(_check_curves_against_kb(norm, client))
    obs.extend(_check_structures_and_specs_kb(norm, client))
    if use_ai:
        # drop AI findings on a topic a deterministic Suite 7 rule has already raised
        topics = {
            "shoulder": r"shoulder", "median": r"median", "row": r"\b(row|prow|right of way)\b",
            "radius": r"radius|curve", "bc": r"\bbc\b|bituminous concrete", "morth": r"morth",
        }
        covered = {k for k, rx in topics.items() for o in obs if re.search(rx, o.title, re.I)}
        for a in _check_standards_with_ai(project_id, norm, client):
            hit = {k for k, rx in topics.items() if re.search(rx, a.title, re.I)}
            if hit and hit <= covered:
                continue
            obs.append(a)
    return obs
