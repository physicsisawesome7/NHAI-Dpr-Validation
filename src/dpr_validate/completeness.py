from __future__ import annotations

import re
from typing import Any

from .models import ConsistencyObservation, SourceRef
from .normalizers import NormalizedProjectData

SUITE_NAME = "Suite 8: DPR Completeness & Deliverable Gate"

# Mandatory NHAI DPR Appraisal deliverables per MoRTH / NHAI DPR RFP & SOPs
_REQUIRED_DELIVERABLES: list[dict[str, Any]] = [
    {
        "id": "MAIN_DPR",
        "label": "Main DPR / Feasibility Report",
        "severity": "Critical",
        "doc_rx": r"draft\s*dpr|main\s*report|feasibility|dpr\s*report",
        "content_rx": r"executive\s+summary|salient\s+features",
        "ref": "MoRTH DPR Consultancy RFP / SOP",
    },
    {
        "id": "SCHEDULE_A",
        "label": "Schedule A — Site of Project Highway",
        "severity": "Critical",
        "doc_rx": r"schedule[\s_-]*a\b",
        "content_rx": r"schedule\s*[-\s]*a\b|site\s+of\s+the\s+project",
        "ref": "NHAI Model Concession Agreement",
    },
    {
        "id": "SCHEDULE_B",
        "label": "Schedule B — Development of Project Highway",
        "severity": "Critical",
        "doc_rx": r"schedule[\s_-]*b\b",
        "content_rx": r"schedule\s*[-\s]*b\b|development\s+of\s+the\s+project\s+highway",
        "ref": "NHAI Model Concession Agreement",
    },
    {
        "id": "SCHEDULE_C",
        "label": "Schedule C — Project Facilities",
        "severity": "Critical",
        "doc_rx": r"schedule[\s_-]*c\b",
        "content_rx": r"schedule\s*[-\s]*c\b|project\s+facilities",
        "ref": "NHAI Model Concession Agreement",
    },
    {
        "id": "SCHEDULE_D",
        "label": "Schedule D — Specifications & Standards",
        "severity": "Critical",
        "doc_rx": r"schedule[\s_-]*d\b",
        "content_rx": r"schedule\s*[-\s]*d\b|specifications\s+and\s+standards",
        "ref": "NHAI Model Concession Agreement",
    },
    {
        "id": "COST_BOQ",
        "label": "Cost Estimate & Abstract / BOQ (.xlsx)",
        "severity": "Critical",
        "doc_rx": r"cost\s*estimate|boq|estimate|recap",
        "content_rx": r"sub\s*estimate\s*no|total\s+civil\s+cost",
        "ref": "NHAI PATSC / Cost Estimate Checklist",
    },
    {
        "id": "PATSC_PPT",
        "label": "PATSC Appraisal Presentation (.pptx)",
        "severity": "Major",
        "doc_rx": r"patsc|\.pptx$",
        "content_rx": r"abstract\s+of\s+civil\s+cost|salient\s+features",
        "ref": "NHAI PATSC Appraisal SOP",
    },
    {
        "id": "PAVEMENT_REPORT",
        "label": "Pavement Design Report (CBR / MSA / Crust)",
        "severity": "Critical",
        "doc_rx": r"pavement\s*design",
        "content_rx": r"\bcbr\b.*\bmsa\b|design\s+traffic.*msa",
        "ref": "IRC:37-2018 / MoRTH DPR Checklist",
    },
    {
        "id": "TRAFFIC_REPORT",
        "label": "Traffic Survey & Forecast Report (AADT / PCU)",
        "severity": "Major",
        "doc_rx": r"traffic\s*survey|traffic\s*report",
        "content_rx": r"\baadt\b|\bpcu\b|classified\s+volume",
        "ref": "IRC:SP:19-2020 / MoRTH Checklist",
    },
    {
        "id": "PLAN_PROFILE",
        "label": "Plan & Profile CAD Drawings",
        "severity": "Critical",
        "doc_rx": r"plan\s*(&|and)\s*profile",
        "content_rx": r"pro\.\s*frl|erl/egl",
        "ref": "IRC:SP:19-2020 / Datalake DPR SOP",
    },
    {
        "id": "TCS_DRAWINGS",
        "label": "Typical Cross Sections (TCS Drawings & Schedule)",
        "severity": "Critical",
        "doc_rx": r"\btcs\b|typical\s+cross",
        "content_rx": r"tcs[-\s]*\d+|paved\s+shoulder",
        "ref": "IRC:SP:84-2019 / Schedule B §2.10",
    },
    {
        "id": "CURVE_DATA",
        "label": "Curve & Horizontal Alignment Report / KMZ",
        "severity": "Major",
        "doc_rx": r"curve\s*report|alignment|\.kmz$|\.kml$",
        "content_rx": r"design\s+speed|horizontal\s+curve",
        "ref": "MoRTH Alignment Approval OM",
    },
    {
        "id": "ROAD_FURNITURE",
        "label": "Road Furniture, Signage & Marking Drawings",
        "severity": "Major",
        "doc_rx": r"road\s*furniture|signage",
        "content_rx": r"crash\s+barrier|gantry|delineator",
        "ref": "IRC:67-2022 / IRC:119-2015",
    },
    {
        "id": "GAD_STRUCTURES",
        "label": "Bridge / VUP / Culvert / ROB GAD Drawings",
        "severity": "Critical",
        "doc_rx": r"\bgad\b|general\s*arrangement|bridge\s*drawing|rob|rub",
        "content_rx": r"general\s+arrangement\s+drawing|bridge\s+gad|pier\s+cap|abutment",
        "ref": "Datalake DPR Deliverables SOP / NHAI 7.3.6",
    },
    {
        "id": "GEOTECH_REPORT",
        "label": "Geotechnical & Soil Investigation Report",
        "severity": "Major",
        "doc_rx": r"geotech|soil\s*investigation|bore\s*log",
        "content_rx": r"bore\s*hole|\bsbc\b|standard\s+penetration|soil\s+investigation",
        "ref": "IRC:78-2024 / MoRTH DPR RFP",
    },
    {
        "id": "HYDROLOGY_REPORT",
        "label": "Hydrology & Hydraulic Design Report",
        "severity": "Major",
        "doc_rx": r"hydrology|hydraulic",
        "content_rx": r"design\s+discharge|\bhfl\b|catchment\s+area|scour\s+depth",
        "ref": "IRC:SP:13-2022 / IRC:5-2024",
    },
    {
        "id": "ROAD_SAFETY_AUDIT",
        "label": "Stage Road Safety Audit (RSA) Report",
        "severity": "Major",
        "doc_rx": r"safety\s*audit|\brsa\b",
        "content_rx": r"road\s+safety\s+audit|audit\s+observation|rsa\s+stage",
        "ref": "IRC:SP:88-2019 / MoRTH Safety Circular",
    },
]


def check_suite_8_completeness(
    norm: NormalizedProjectData,
) -> tuple[list[dict[str, Any]], list[ConsistencyObservation]]:
    """Build DPR submission completeness matrix & emit observations for missing/partial deliverables."""
    matrix: list[dict[str, Any]] = []
    obs: list[ConsistencyObservation] = []

    doc_names = sorted(norm.docs.keys())
    doc_blobs: dict[str, str] = {}
    for dn, data in norm.docs.items():
        sample = " ".join(
            [ch.get("section_path", "") + " " + ch.get("text", "")[:500] for ch in data.get("chunks", [])[:35]]
        )
        doc_blobs[dn] = sample

    for idx, req in enumerate(_REQUIRED_DELIVERABLES, start=1):
        doc_rx = re.compile(req["doc_rx"], re.I)
        cnt_rx = re.compile(req["content_rx"], re.I)

        matched_files = [dn for dn in doc_names if doc_rx.search(dn)]
        if matched_files:
            matrix.append(
                {
                    "id": req["id"],
                    "deliverable": req["label"],
                    "status": "PRESENT",
                    "matched_docs": matched_files,
                    "standard_ref": req["ref"],
                    "note": f"Dedicated submission present ({', '.join(matched_files)})",
                }
            )
            continue

        embedded_docs = [dn for dn, blob in doc_blobs.items() if cnt_rx.search(blob)]
        if embedded_docs:
            matrix.append(
                {
                    "id": req["id"],
                    "deliverable": req["label"],
                    "status": "PARTIAL",
                    "matched_docs": embedded_docs[:3],
                    "standard_ref": req["ref"],
                    "note": f"Standalone file not uploaded; related content detected inside {', '.join(embedded_docs[:2])}.",
                }
            )
            obs.append(
                ConsistencyObservation(
                    obs_id=f"S8-PART-{idx:02d}",
                    suite=SUITE_NAME,
                    severity="Minor" if req["severity"] != "Critical" else "Major",
                    title=f"Standalone '{req['label']}' file not uploaded (section references only)",
                    description=(
                        f"No dedicated document matching '{req['label']}' was uploaded, though related keywords appear inside {', '.join(embedded_docs[:2])}."
                    ),
                    evidence_a=SourceRef(doc_name=embedded_docs[0], raw_value=f"Partial section references found; standalone {req['label']} missing"),
                    evidence_b=SourceRef(doc_name=req["ref"], raw_value=f"Mandatory NHAI DPR submission: {req['label']}"),
                    delta="Standalone deliverable missing",
                    suggested_action=f"Upload dedicated {req['label']} for full verification (or confirm embedded annexure completeness).",
                )
            )
        else:
            matrix.append(
                {
                    "id": req["id"],
                    "deliverable": req["label"],
                    "status": "MISSING",
                    "matched_docs": [],
                    "standard_ref": req["ref"],
                    "note": "Not found in uploaded filenames or extracted chapters.",
                }
            )
            obs.append(
                ConsistencyObservation(
                    obs_id=f"S8-MISS-{idx:02d}",
                    suite=SUITE_NAME,
                    severity=req["severity"],
                    title=f"Missing mandatory DPR deliverable: {req['label']}",
                    description=(
                        f"Project submission ({len(doc_names)} document(s)) does not contain '{req['label']}' or matching technical sections."
                    ),
                    evidence_a=SourceRef(doc_name="Uploaded DPR Bundle", raw_value=f"{len(doc_names)} file(s) checked — absent"),
                    evidence_b=SourceRef(doc_name=req["ref"], raw_value=f"Required deliverable: {req['label']}"),
                    delta="Missing deliverable",
                    suggested_action=f"Obtain and upload {req['label']} prior to PATSC / appraisal clearance.",
                )
            )

    return matrix, obs
