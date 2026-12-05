from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path

from .checks import (
    check_suite_1_scope_and_codes,
    check_suite_2_chainage_and_math,
    check_suite_3_tcs_reconciliation,
    check_suite_4_structures,
    check_suite_5_speed_deviations,
    check_suite_6_cost_and_errors,
)
from .claims import check_suite_9_parameters
from .completeness import check_suite_8_completeness
from .llm_scope import check_semantic_scope_with_ai
from .models import ConsistencyObservation, ConsistencyReport
from .normalizers import NormalizedProjectData
from .standards_check import check_suite_7_standards


def _render_markdown(report: ConsistencyReport) -> str:
    lines = [
        f"# Cross-Document & Schedule Consistency Report — `{report.project_id}`",
        "",
        f"- **Generated:** {report.generated_at}",
        f"- **Documents Checked ({len(report.documents_checked)}):** {', '.join(report.documents_checked)}",
        f"- **Total Findings:** {len(report.observations)} ({', '.join(f'{k}: {v}' for k, v in report.severity_counts.items())})",
        "",
        "---",
        "",
    ]
    for obs in report.observations:
        lines.append(f"### [{obs.severity}] `{obs.obs_id}` — {obs.title}")
        lines.append(f"- **Suite:** {obs.suite}")
        lines.append(f"- **Details:** {obs.description}")
        lines.append(
            f"- **Evidence A:** `{obs.evidence_a.doc_name}` (Page/Sheet `{obs.evidence_a.page_or_sheet}`"
            + (f", Row {obs.evidence_a.row_idx}" if obs.evidence_a.row_idx else "")
            + f"): `{obs.evidence_a.raw_value}`"
        )
        if obs.evidence_b:
            lines.append(
                f"- **Evidence B:** `{obs.evidence_b.doc_name}` (Page/Sheet `{obs.evidence_b.page_or_sheet}`"
                + (f", Row {obs.evidence_b.row_idx}" if obs.evidence_b.row_idx else "")
                + f"): `{obs.evidence_b.raw_value}`"
            )
        if obs.delta:
            lines.append(f"- **Delta:** `{obs.delta}`")
        lines.append(f"- **Suggested Action:** {obs.suggested_action}")
        lines.append(f"- **Status:** `{obs.review_status}`")
        lines.append("")
    return "\n".join(lines)


def run_consistency(
    project_id: str,
    base_dir: str | Path = "data/projects",
    use_ai: bool = True,
) -> ConsistencyReport:
    project_dir = Path(base_dir) / project_id
    norm = NormalizedProjectData(project_dir)

    observations: list[ConsistencyObservation] = []
    observations.extend(check_suite_1_scope_and_codes(norm))
    if use_ai:
        # keep an AI scope finding only if no deterministic Suite 1 rule already raised the same identifier/manual
        det = " ".join(f"{o.title} {o.evidence_a.raw_value if o.evidence_a else ''}" for o in observations
                       if o.obs_id.startswith("S1-DET")).lower()
        for a in check_semantic_scope_with_ai(project_id, norm.docs):
            text = f"{a.title} {a.description} {a.evidence_a.raw_value if a.evidence_a else ''}".lower()
            ids = set(re.findall(r"\bnh[- ]?\d+[a-z]?\b", text)) - {"nh-753b", "nh 753b", "nh753b"}
            manual = bool(re.search(r"manual|laning|sp:7|sp:84", text)) and "laning manual" in det
            if (ids and all(i.replace(" ", "-") in det for i in ids)) or (not ids and manual):
                continue
            observations.append(a)
    observations.extend(check_suite_2_chainage_and_math(norm))
    observations.extend(check_suite_3_tcs_reconciliation(norm))
    observations.extend(check_suite_4_structures(norm))
    observations.extend(check_suite_5_speed_deviations(norm))
    observations.extend(check_suite_6_cost_and_errors(norm))
    observations.extend(check_suite_7_standards(project_id, norm, use_ai=use_ai))
    completeness_matrix, comp_obs = check_suite_8_completeness(norm)
    observations.extend(comp_obs)
    if use_ai:
        observations.extend(check_suite_9_parameters(project_id, norm))

    sev_counts = dict(Counter(o.severity for o in observations))
    suite_counts = dict(Counter(o.suite for o in observations))

    report = ConsistencyReport(
        project_id=project_id,
        documents_checked=sorted(norm.docs.keys()),
        severity_counts=sev_counts,
        suite_counts=suite_counts,
        completeness_matrix=completeness_matrix,
        observations=observations,
    )

    out_json = project_dir / "consistency_report.json"
    out_md = project_dir / "consistency_report.md"
    out_json.write_text(report.model_dump_json(indent=2), encoding="utf-8")
    out_md.write_text(_render_markdown(report), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run Cross-Document & Schedule Consistency Engine on an ingested DPR project."
    )
    parser.add_argument("--project", required=True, help="Project ID (e.g. NH-753B)")
    parser.add_argument("--base-dir", default="data/projects")
    parser.add_argument("--no-ai", action="store_true", help="Run deterministic checks only")
    args = parser.parse_args()

    report = run_consistency(
        project_id=args.project,
        base_dir=args.base_dir,
        use_ai=not args.no_ai,
    )
    print(f"project_id: {report.project_id}")
    print(f"documents_checked: {len(report.documents_checked)} -> {report.documents_checked}")
    print(f"total_observations: {len(report.observations)}")
    print(f"severity_counts: {report.severity_counts}")
    print(f"suite_counts: {report.suite_counts}")


if __name__ == "__main__":
    main()
