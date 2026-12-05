"""Build the offline demo fixture for the Appraisal Desk UI.

Reads the officer-exported register ``docs/NHAI_DPR_Consistency_project-one.xlsx``
(produced by ``GET /api/validation/export.xlsx``) and writes
``web/desk/demo/project-one.json`` in the same shape as
``data/projects/<id>/consistency_report.json`` so the desk renders the demo
and live projects through one code path.

    python -m scripts.build_demo_fixture
"""
from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "docs" / "NHAI_DPR_Consistency_project-one.xlsx"
OUT = ROOT / "web" / "desk" / "demo" / "project-one.json"

# The export was written through a lossy code page: restore the characters
# that the register uses, by context.
_FIXES = [
    (re.compile(r"within �(\d)"), r"within ±\1"),
    (re.compile(r"(\d)�(\d)"), r"\1–\2"),
    (re.compile(r"(\d)�"), r"\1°"),
    (re.compile(r"�(?=\d+\.\d)"), "§"),
    (re.compile(r"\s�\s"), " — "),
    (re.compile(r"�"), "–"),
]


def _clean(v: object) -> str:
    s = "" if v is None else str(v)
    for pat, rep in _FIXES:
        s = pat.sub(rep, s)
    return s.strip()


def _ref(cell: object) -> dict | None:
    s = _clean(cell)
    if not s:
        return None
    parts = [p.strip() for p in s.split(" | ")]
    doc = parts[0] if parts else ""
    page = parts[1] if len(parts) > 1 else ""
    raw = " | ".join(parts[2:]) if len(parts) > 2 else ""
    page_val: str | int = int(page) if page.isdigit() else page
    return {"doc_name": doc, "page_or_sheet": page_val, "table_id": None, "row_idx": None, "raw_value": raw}


def main() -> None:
    wb = openpyxl.load_workbook(SRC, read_only=True, data_only=True)
    summary = {(_clean(r[0])): _clean(r[1]) for r in wb["Summary"].iter_rows(values_only=True) if r and r[0]}

    observations = []
    for r in wb["Observations"].iter_rows(min_row=2, values_only=True):
        if not r or not r[0]:
            continue
        observations.append(
            {
                "obs_id": _clean(r[0]),
                "severity": _clean(r[1]),
                "suite": _clean(r[2]),
                "title": _clean(r[3]),
                "description": _clean(r[4]),
                "evidence_a": _ref(r[5]) or {"doc_name": "", "page_or_sheet": "", "raw_value": ""},
                "evidence_b": _ref(r[6]),
                "delta": _clean(r[7]),
                "suggested_action": _clean(r[8]),
                "review_status": _clean(r[9]) or "PENDING_OFFICER_REVIEW",
                "officer_note": _clean(r[10]),
            }
        )

    completeness = []
    for r in wb["Completeness Matrix"].iter_rows(min_row=2, values_only=True):
        if not r or not r[0]:
            continue
        completeness.append(
            {
                "deliverable_id": _clean(r[0]),
                "deliverable": _clean(r[1]),
                "status": _clean(r[2]),
                "matched_files": [f.strip() for f in _clean(r[3]).split(",") if f.strip()],
                "standard_ref": _clean(r[4]),
                "notes": _clean(r[5]),
            }
        )

    docs = [d.strip() for d in summary.get("Documents Checked", "").split(",") if d.strip()]
    report = {
        "project_id": "project-one",
        "generated_at": summary.get("Generated At", ""),
        "documents_checked": docs,
        "severity_counts": dict(Counter(o["severity"] for o in observations)),
        "suite_counts": dict(Counter(o["suite"] for o in observations)),
        "completeness_matrix": completeness,
        "observations": observations,
        "_demo": {
            "source": "docs/NHAI_DPR_Consistency_project-one.xlsx",
            "note": "Offline replay of the verified project-one run (NH-753B). Officer decisions are kept in this browser only.",
        },
        "_meta": {
            "nh_number": "NH-753B",
            "section": "Netrang – Dediapada – Sagbara – GJ/MH Border",
            "state": "Gujarat",
            "length_km": 56.23,
            "lanes": "2-lane to 4-lane",
            "mode": "HAM",
            "stage": "Draft DPR",
            "revision": "R1",
            "consultant": "",
        },
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {OUT.relative_to(ROOT)}: {len(observations)} observations, {len(completeness)} deliverables")


if __name__ == "__main__":
    main()
