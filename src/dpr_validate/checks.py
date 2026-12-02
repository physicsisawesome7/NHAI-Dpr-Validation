from __future__ import annotations

from collections import Counter, defaultdict
import re
from typing import Any

from .models import ConsistencyObservation, SourceRef
from .normalizers import NormalizedProjectData, parse_float

_NH_RE = re.compile(r"(?<![A-Za-z/])NH\s*[-–]?\s*(\d{1,3}[A-Z]?)\b", re.IGNORECASE)


def _fmt_ch(m: int | None) -> str:
    if m is None:
        return "?"
    km, rem = divmod(m, 1000)
    return f"{km}+{rem:03d}"


def check_suite_1_scope_and_codes(norm: NormalizedProjectData) -> list[ConsistencyObservation]:
    obs: list[ConsistencyObservation] = []

    # 1A. Internal IRC 2-lane vs 4-lane contradiction inside Schedule D or across docs
    for doc_name, data in norm.docs.items():
        full_text = "\n".join(c.get("text", "") for c in data.get("chunks", []))
        has_sp73 = bool(re.search(r"IRC\s*:\s*SP\s*:\s*73", full_text, re.I))
        has_sp84 = bool(re.search(r"IRC\s*:\s*SP\s*:\s*84", full_text, re.I))
        if has_sp73 and has_sp84:
            p_73 = next(
                (c.get("page_or_sheet") for c in data.get("chunks", []) if re.search(r"IRC\s*:\s*SP\s*:\s*73", c.get("text", ""), re.I)),
                "?",
            )
            p_84 = next(
                (c.get("page_or_sheet") for c in data.get("chunks", []) if re.search(r"IRC\s*:\s*SP\s*:\s*84", c.get("text", ""), re.I)),
                "?",
            )
            obs.append(
                ConsistencyObservation(
                    obs_id="S1-DET-01",
                    suite="Suite 1: Scope & Code Consistency",
                    severity="Critical",
                    title="Conflicting IRC Laning Manuals cited within the same document",
                    description=(
                        f"{doc_name} cites IRC:SP:73 (Two-Laning with Paved Shoulder) on page {p_73}, "
                        f"but specifies IRC:SP:84 (Four-Laning) on page {p_84}."
                    ),
                    evidence_a=SourceRef(doc_name=doc_name, page_or_sheet=p_73, raw_value="IRC:SP:73 (Two-Laning)"),
                    evidence_b=SourceRef(doc_name=doc_name, page_or_sheet=p_84, raw_value="IRC:SP:84 (Four-Laning)"),
                    suggested_action="Correct Clause 2(a) to reference IRC:SP:84-2019 consistently for this 4-lane project.",
                )
            )

    # 1B. Check for foreign NH numbers in cover/title/header lines only (avoid spur/junction prose & RW/NH- e-files)
    nh_counts: Counter[str] = Counter()
    nh_first_ref: dict[str, SourceRef] = {}
    for doc_name, data in norm.docs.items():
        for ch in data.get("chunks", [])[:3]:
            txt = ch.get("text", "")
            for line in txt.splitlines()[:4]:
                low = line.lower()
                if any(w in low for w in ("spur", "junction with", "connects to", "meets nh")):
                    continue
                for m in _NH_RE.findall(line):
                    code = f"NH-{m.upper()}"
                    nh_counts[code] += 1
                    if code not in nh_first_ref:
                        nh_first_ref[code] = SourceRef(
                            doc_name=doc_name,
                            page_or_sheet=ch.get("page_or_sheet", ""),
                            raw_value=line[:200],
                        )
    if len(nh_counts) > 1:
        primary, _ = nh_counts.most_common(1)[0]
        for other, cnt in nh_counts.items():
            if other != primary and cnt <= 2:
                obs.append(
                    ConsistencyObservation(
                        obs_id=f"S1-DET-NH-{other}",
                        suite="Suite 1: Scope & Code Consistency",
                        severity="Critical",
                        title=f"Foreign highway identifier ({other}) found in {primary} DPR",
                        description=f"Intro/cover text references {other} instead of the primary project highway {primary}.",
                        evidence_a=nh_first_ref[primary],
                        evidence_b=nh_first_ref[other],
                        delta=f"{other} != {primary}",
                        suggested_action=f"Remove leftover copy-paste reference to {other} and replace with {primary}.",
                    )
                )
    return obs


def check_suite_2_chainage_and_math(norm: NormalizedProjectData) -> list[ConsistencyObservation]:
    obs: list[ConsistencyObservation] = []
    idx = 0

    # 2A. Row-level math: (to_m - from_m) vs declared_length_m
    by_table: dict[tuple[str, str], list] = defaultdict(list)
    for iv in norm.intervals:
        if iv.kind == "curve_speed":
            continue
        by_table[(iv.source.doc_name, str(iv.source.page_or_sheet))].append(iv)
        if iv.from_m is not None and iv.to_m is not None and iv.declared_length_m is not None:
            computed = abs(iv.to_m - iv.from_m)
            diff = abs(computed - iv.declared_length_m)
            if diff > 2.0:
                idx += 1
                obs.append(
                    ConsistencyObservation(
                        obs_id=f"S2-ROW-{idx:02d}",
                        suite="Suite 2: Chainage Math & Continuity",
                        severity="Minor" if diff < 20 else "Major",
                        title="Interval row length does not match (To - From) chainage",
                        description=f"{iv.source.doc_name} ({iv.source.page_or_sheet}): {_fmt_ch(iv.from_m)} to {_fmt_ch(iv.to_m)} = {computed} m, declared {iv.declared_length_m} m.",
                        evidence_a=iv.source,
                        delta=f"{computed - iv.declared_length_m:+.1f} m",
                        suggested_action="Correct the row length or From/To chainage value.",
                    )
                )

    # 2B. Table total check (e.g., Schedule D Annexure-II 24756 vs 24760)
    speed_devs = [iv for iv in norm.intervals if iv.kind == "speed_deviation"]
    for tot in norm.declared_totals:
        if tot["kind"] == "schedule_d_speed_dev_total_m" and speed_devs:
            computed_sum = sum(iv.declared_length_m or 0.0 for iv in speed_devs)
            diff = computed_sum - float(tot["value"])
            if abs(diff) > 0.5:
                idx += 1
                obs.append(
                    ConsistencyObservation(
                        obs_id=f"S2-TOT-{idx:02d}",
                        suite="Suite 2: Chainage Math & Continuity",
                        severity="Minor",
                        title="Schedule-D speed-deviation table sum mismatch",
                        description=(
                            f"The 14 speed-deviation stretches sum to {computed_sum:.0f} m, "
                            f"but the printed Total Length cell states {tot['value']:.0f} m."
                        ),
                        evidence_a=tot["source"],
                        evidence_b=SourceRef(
                            doc_name=speed_devs[0].source.doc_name,
                            page_or_sheet=speed_devs[0].source.page_or_sheet,
                            raw_value=f"Sum of {len(speed_devs)} rows = {computed_sum:.0f} m",
                        ),
                        delta=f"{diff:+.0f} m",
                        suggested_action="Update Total Length in Schedule-D Annexure-II from 24,760 m to 24,756 m (or verify row 7: 2,016 m).",
                    )
                )

    # 2C. Internal overlap check for Schedule D speed deviations & Schedule A sections
    for kind_check in ("speed_deviation", "highway_section", "tcs"):
        grp = [iv for iv in norm.intervals if iv.kind == kind_check and iv.from_m is not None and iv.to_m is not None]
        grp.sort(key=lambda x: (x.from_m or 0, x.to_m or 0))
        for a, b in zip(grp, grp[1:]):
            if a.source.doc_name == b.source.doc_name and (a.to_m or 0) > (b.from_m or 0):
                idx += 1
                obs.append(
                    ConsistencyObservation(
                        obs_id=f"S2-OVL-{idx:02d}",
                        suite="Suite 2: Chainage Math & Continuity",
                        severity="Major",
                        title=f"Overlapping chainage intervals in {kind_check}",
                        description=f"{_fmt_ch(a.from_m)}-{_fmt_ch(a.to_m)} overlaps with {_fmt_ch(b.from_m)}-{_fmt_ch(b.to_m)}.",
                        evidence_a=a.source,
                        evidence_b=b.source,
                        delta=f"Overlap {(a.to_m or 0) - (b.from_m or 0)} m",
                        suggested_action="Fix overlapping chainage boundaries.",
                    )
                )

    # 2D. KMZ alignment span vs declared DPR design length (delta > 150 m)
    ref_len = next((t for t in norm.declared_totals if t.get("kind") == "lane_config_total_m"), None)
    if ref_len and norm.kmz_alignments:
        ref_m = float(ref_len["value"])
        for k_idx, ka in enumerate(norm.kmz_alignments, start=1):
            kmz_m = float(ka["length_m"])
            diff = kmz_m - ref_m
            if abs(diff) > 150.0:
                obs.append(
                    ConsistencyObservation(
                        obs_id=f"S2-KMZ-{k_idx:02d}",
                        suite="Suite 2: Chainage Math & Continuity",
                        severity="Major" if abs(diff) > 500.0 else "Minor",
                        title="KMZ alignment length diverges from Cost Estimate design length",
                        description=(
                            f"KMZ alignment marker span in {ka['doc_name']} is {kmz_m / 1000:.3f} km "
                            f"({kmz_m:.0f} m), vs. declared design length {ref_m / 1000:.3f} km ({ref_m:.0f} m)."
                        ),
                        evidence_a=ka["source"],
                        evidence_b=ref_len["source"],
                        delta=f"{diff:+.0f} m",
                        suggested_action="Reconcile KMZ centerline endpoints with final Schedule-B/TCS design chainage limits.",
                    )
                )

    return obs


def check_suite_3_tcs_reconciliation(norm: NormalizedProjectData) -> list[ConsistencyObservation]:
    obs: list[ConsistencyObservation] = []
    by_label: dict[str, list] = defaultdict(list)
    for item in norm.tcs_summaries:
        by_label[item.label].append(item)

    idx = 0
    for label, entries in sorted(by_label.items()):
        if len(entries) < 2:
            continue
        base = entries[0]
        for other in entries[1:]:
            if base.declared_length_m is not None and other.declared_length_m is not None:
                diff = abs(base.declared_length_m - other.declared_length_m)
                if diff > 1.0:
                    idx += 1
                    obs.append(
                        ConsistencyObservation(
                            obs_id=f"S3-TCS-{idx:02d}",
                            suite="Suite 3: TCS Reconciliation",
                            severity="Major",
                            title=f"{label} total length mismatch across documents",
                            description=f"{label} total length differs between {base.source.doc_name} ({base.declared_length_m} m) and {other.source.doc_name} ({other.declared_length_m} m).",
                            evidence_a=base.source,
                            evidence_b=other.source,
                            delta=f"{other.declared_length_m - base.declared_length_m:+.2f} m",
                            suggested_action=f"Reconcile {label} chainage intervals across Cost Estimate, TCS Drawings, and Schedule B.",
                        )
                    )
    return obs


def _compare_structure_pair(
    prefix: str,
    doc_a_name: str,
    list_a: list,
    doc_b_name: str,
    list_b: list,
    exclude_cats: set[str] | None = None,
) -> list[ConsistencyObservation]:
    obs: list[ConsistencyObservation] = []
    skip = exclude_cats or set()
    la = [s for s in list_a if s.category not in skip]
    lb = [s for s in list_b if s.category not in skip]
    if not la or not lb:
        return obs

    # A. Category counts comparison
    counts_a = Counter(s.category for s in la)
    counts_b = Counter(s.category for s in lb)
    for cat in sorted(set(counts_a) | set(counts_b)):
        if counts_a[cat] != counts_b[cat]:
            obs.append(
                ConsistencyObservation(
                    obs_id=f"{prefix}-CNT-{cat}",
                    suite="Suite 4: Structure Reconciliation",
                    severity="Critical",
                    title=f"{cat} structure count mismatch ({doc_a_name} vs {doc_b_name})",
                    description=f"{doc_a_name} lists {counts_a[cat]} {cat} structure(s), whereas {doc_b_name} lists {counts_b[cat]}.",
                    evidence_a=SourceRef(doc_name=doc_a_name, raw_value=f"{cat} count = {counts_a[cat]}"),
                    evidence_b=SourceRef(doc_name=doc_b_name, raw_value=f"{cat} count = {counts_b[cat]}"),
                    delta=f"{counts_b[cat] - counts_a[cat]:+d}",
                    suggested_action=f"Reconcile total {cat} inventory between {doc_a_name} and {doc_b_name}.",
                )
            )

    # B. Match individual structures within +-50 m tolerance (same category first, fallback any category within +-25 m)
    used_b: set[int] = set()
    idx = 0
    for sa in la:
        if sa.design_chainage_m is None:
            continue
        best_j: int | None = None
        best_dist = 999999
        for j, sb in enumerate(lb):
            if j in used_b or sb.design_chainage_m is None:
                continue
            dist = abs(sa.design_chainage_m - sb.design_chainage_m)
            if sb.category == sa.category and dist <= 50 and dist < best_dist:
                best_dist = dist
                best_j = j
        if best_j is None:
            for j, sb in enumerate(lb):
                if j in used_b or sb.design_chainage_m is None:
                    continue
                dist = abs(sa.design_chainage_m - sb.design_chainage_m)
                if dist <= 25 and dist < best_dist:
                    best_dist = dist
                    best_j = j

        if best_j is None:
            idx += 1
            obs.append(
                ConsistencyObservation(
                    obs_id=f"{prefix}-MIS-{idx:02d}",
                    suite="Suite 4: Structure Reconciliation",
                    severity="Critical",
                    title=f"{sa.category} at Ch. {_fmt_ch(sa.design_chainage_m)} missing in {doc_b_name}",
                    description=f"{sa.category} ({sa.span_raw}) at design chainage {_fmt_ch(sa.design_chainage_m)} in {doc_a_name} has no matching structure within ±50 m in {doc_b_name}.",
                    evidence_a=sa.source,
                    evidence_b=SourceRef(doc_name=doc_b_name, raw_value="No matching structure within ±50 m"),
                    suggested_action="Verify whether this structure was omitted, shifted >50 m, or reclassified.",
                )
            )
            continue

        used_b.add(best_j)
        sb = lb[best_j]

        if sa.category != sb.category:
            idx += 1
            obs.append(
                ConsistencyObservation(
                    obs_id=f"{prefix}-TYP-{idx:02d}",
                    suite="Suite 4: Structure Reconciliation",
                    severity="Major",
                    title=f"Structure type mismatch at Ch. {_fmt_ch(sa.design_chainage_m)}",
                    description=f"Listed as {sa.category} in {doc_a_name} vs. {sb.category} in {doc_b_name}.",
                    evidence_a=sa.source,
                    evidence_b=sb.source,
                    delta=f"{sa.category} != {sb.category}",
                    suggested_action="Align structure classification across Cost Estimate, Schedule B, and PATSC PPT.",
                )
            )

        if best_dist > 0:
            idx += 1
            obs.append(
                ConsistencyObservation(
                    obs_id=f"{prefix}-SHF-{idx:02d}",
                    suite="Suite 4: Structure Reconciliation",
                    severity="Major" if best_dist >= 10 else "Minor",
                    title=f"Structure chainage shift ({best_dist} m) for {sa.category}",
                    description=f"Same {sa.category} appears at {_fmt_ch(sa.design_chainage_m)} in {doc_a_name} vs. {_fmt_ch(sb.design_chainage_m)} in {doc_b_name}.",
                    evidence_a=sa.source,
                    evidence_b=sb.source,
                    delta=f"{(sb.design_chainage_m or 0) - (sa.design_chainage_m or 0):+d} m",
                    suggested_action="Standardize exact design chainage across Cost Estimate, Schedule B, and PPT.",
                )
            )

        if sa.total_length_m is not None and sb.total_length_m is not None:
            span_diff = abs(sa.total_length_m - sb.total_length_m)
            if span_diff > 0.2:
                idx += 1
                obs.append(
                    ConsistencyObservation(
                        obs_id=f"{prefix}-SPN-{idx:02d}",
                        suite="Suite 4: Structure Reconciliation",
                        severity="Critical",
                        title=f"Span / length mismatch for {sa.category} at Ch. {_fmt_ch(sa.design_chainage_m)}",
                        description=f"{doc_a_name} specifies '{sa.span_raw}' ({sa.total_length_m} m), whereas {doc_b_name} specifies '{sb.span_raw}' ({sb.total_length_m} m).",
                        evidence_a=sa.source,
                        evidence_b=sb.source,
                        delta=f"{sb.total_length_m - sa.total_length_m:+.2f} m",
                        suggested_action="Update span arrangement and associated BOQ/slab area so Cost Estimate matches Schedule B & PATSC PPT.",
                    )
                )

        if sa.proposal and sb.proposal:
            pa = "new" if "new" in sa.proposal.lower() else ("reconst" if "reconst" in sa.proposal.lower() else sa.proposal.lower())
            pb = "new" if "new" in sb.proposal.lower() else ("reconst" if "reconst" in sb.proposal.lower() else sb.proposal.lower())
            if pa != pb and pa in {"new", "reconst"} and pb in {"new", "reconst"}:
                idx += 1
                obs.append(
                    ConsistencyObservation(
                        obs_id=f"{prefix}-PRP-{idx:02d}",
                        suite="Suite 4: Structure Reconciliation",
                        severity="Major",
                        title=f"Proposal type contradiction ({sa.proposal} vs {sb.proposal}) at Ch. {_fmt_ch(sa.design_chainage_m)}",
                        description=f"{sa.category} at {_fmt_ch(sa.design_chainage_m)} is marked '{sa.proposal}' in {doc_a_name} but '{sb.proposal}' in {doc_b_name}.",
                        evidence_a=sa.source,
                        evidence_b=sb.source,
                        delta=f"{sa.proposal} != {sb.proposal}",
                        suggested_action="Clarify whether structure is Reconstruction or New Construction consistently.",
                    )
                )

    for j, sb in enumerate(lb):
        if j not in used_b and sb.design_chainage_m is not None:
            idx += 1
            obs.append(
                ConsistencyObservation(
                    obs_id=f"{prefix}-EXT-{idx:02d}",
                    suite="Suite 4: Structure Reconciliation",
                    severity="Critical",
                    title=f"{sb.category} at Ch. {_fmt_ch(sb.design_chainage_m)} missing in {doc_a_name}",
                    description=f"{sb.category} ({sb.span_raw}) at design chainage {_fmt_ch(sb.design_chainage_m)} in {doc_b_name} has no matching entry in {doc_a_name}.",
                    evidence_a=sb.source,
                    evidence_b=SourceRef(doc_name=doc_a_name, raw_value="No matching structure within ±50 m"),
                    suggested_action="Add missing structure to Cost Estimate or remove from PATSC/Schedule.",
                )
            )
    return obs


def check_suite_4_structures(norm: NormalizedProjectData) -> list[ConsistencyObservation]:
    obs: list[ConsistencyObservation] = []
    by_doc: dict[str, list] = defaultdict(list)
    for st in norm.structures:
        by_doc[st.source.doc_name].append(st)

    if len(by_doc) < 2:
        return obs

    excel_doc = next((d for d in by_doc if d.lower().endswith((".xlsx", ".xlsm"))), None)
    ppt_doc = next((d for d in by_doc if d.lower().endswith(".pptx")), None)
    sched_b_doc = next((d for d in by_doc if "schedule b" in d.lower()), None)

    if excel_doc and ppt_doc:
        obs.extend(_compare_structure_pair("S4", excel_doc, by_doc[excel_doc], ppt_doc, by_doc[ppt_doc]))
    if sched_b_doc and excel_doc:
        obs.extend(
            _compare_structure_pair(
                "S4-SB",
                sched_b_doc,
                by_doc[sched_b_doc],
                excel_doc,
                by_doc[excel_doc],
                exclude_cats={"Box/Slab Culvert", "Pipe Culvert", "FOB"},
            )
        )
    if not (excel_doc and ppt_doc) and not (sched_b_doc and excel_doc):
        doc_names = sorted(by_doc.keys())
        obs.extend(_compare_structure_pair("S4", doc_names[0], by_doc[doc_names[0]], doc_names[1], by_doc[doc_names[1]]))

    # Schedule C Project Facilities vs Cost Estimate (Bus Bays, Bus Shelters, Truck Lay-byes)
    fac_by_doc: dict[str, dict[str, Any]] = defaultdict(dict)
    for fac in norm.facilities:
        fac_by_doc[fac["doc_name"]][fac["kind"]] = fac
    sched_c_doc = next((d for d in fac_by_doc if "schedule c" in d.lower()), None)
    ce_fac_doc = next((d for d in fac_by_doc if d != sched_c_doc and d.lower().endswith((".xlsx", ".xlsm"))), None)
    if sched_c_doc and ce_fac_doc:
        labels = {
            "bus_bay": "Bus Bay / Bus Lay-Bye locations",
            "bus_shelter": "Bus Shelter count",
            "truck_lay_bye": "Truck Lay-Bye count",
        }
        for kind, label in labels.items():
            fa = fac_by_doc[sched_c_doc].get(kind)
            fb = fac_by_doc[ce_fac_doc].get(kind)
            if fa and fb and fa["count"] != fb["count"]:
                obs.append(
                    ConsistencyObservation(
                        obs_id=f"S4-FAC-{kind.upper()}",
                        suite="Suite 4: Structure Reconciliation",
                        severity="Major",
                        title=f"Schedule C vs Cost Estimate {label} mismatch ({fa['count']} vs {fb['count']})",
                        description=(
                            f"{sched_c_doc} specifies {fa['count']} {label}, "
                            f"whereas {ce_fac_doc} provisions {fb['count']}."
                        ),
                        evidence_a=fa["source"],
                        evidence_b=fb["source"],
                        delta=f"{fb['count'] - fa['count']:+d}",
                        suggested_action=f"Align Schedule C facility count with Cost Estimate BOQ quantities for {label}.",
                    )
                )
            elif fa and not fb and kind == "truck_lay_bye":
                obs.append(
                    ConsistencyObservation(
                        obs_id=f"S4-FAC-{kind.upper()}",
                        suite="Suite 4: Structure Reconciliation",
                        severity="Major",
                        title=f"Schedule C {label} ({fa['count']}) has no matching civil BOQ line in Cost Estimate Bus/Lay-Bye sheet",
                        description=(
                            f"{sched_c_doc} specifies {fa['count']} Truck Lay-Bye locations, "
                            f"but no corresponding civil lay-bye quantity row was found in {ce_fac_doc} Abs-Bus Bay."
                        ),
                        evidence_a=fa["source"],
                        evidence_b=SourceRef(doc_name=ce_fac_doc, page_or_sheet="Abs-Bus Bay", raw_value="Truck Lay-Bye count = 0"),
                        delta=f"-{fa['count']}",
                        suggested_action="Verify whether Truck Lay-Bye civil pavement works are costed in Main Carriageway or omitted from Cost Estimate.",
                    )
                )

    return obs


def check_suite_5_speed_deviations(norm: NormalizedProjectData) -> list[ConsistencyObservation]:
    """Check whether any <100 km/h curve segments in Curve Reports lie outside Schedule-D Annexure-II."""
    obs: list[ConsistencyObservation] = []
    approved = [
        (iv.from_m, iv.to_m)
        for iv in norm.intervals
        if iv.kind == "speed_deviation" and iv.from_m is not None and iv.to_m is not None
    ]
    curves = [iv for iv in norm.intervals if iv.kind == "curve_speed"]
    if not approved or not curves:
        return obs

    outside: list = []
    for cv in curves:
        spd = cv.extra.get("speed_kmph")
        if spd is None or spd >= 100:
            continue
        f_m, t_m = cv.from_m or 0, cv.to_m or 0
        # Check if curve interval overlaps any approved deviation zone (tolerance 20 m)
        covered = any(af - 20 <= f_m and t_m <= at + 20 for af, at in approved)
        if not covered:
            outside.append(cv)

    for idx, cv in enumerate(outside[:15], start=1):
        obs.append(
            ConsistencyObservation(
                obs_id=f"S5-SPD-{idx:02d}",
                suite="Suite 5: Alignment vs. Schedule-D Deviations",
                severity="Critical",
                title=f"Reduced-speed alignment element ({int(cv.extra['speed_kmph'])} km/h) outside Schedule-D Annexure-II",
                description=(
                    f"HCR element {cv.extra.get('entity_type')} from {_fmt_ch(cv.from_m)} to {_fmt_ch(cv.to_m)} "
                    f"uses {int(cv.extra['speed_kmph'])} km/h, which is not fully covered by any approved 80 km/h stretch in Schedule-D Annexure-II."
                ),
                evidence_a=cv.source,
                evidence_b=SourceRef(doc_name="Schedule D (NH-753B).pdf", page_or_sheet=11, raw_value="Annexure-II 14 approved stretches"),
                suggested_action="Either include this chainage stretch in Schedule-D Annexure-II or upgrade geometry to 100 km/h.",
            )
        )
    if len(outside) > 15:
        obs.append(
            ConsistencyObservation(
                obs_id="S5-SPD-MORE",
                suite="Suite 5: Alignment vs. Schedule-D Deviations",
                severity="Critical",
                title=f"{len(outside) - 15} additional reduced-speed alignment elements outside Schedule-D Annexure-II",
                description=f"Total {len(outside)} HCR elements with <100 km/h design speed fell outside Schedule-D Annexure-II bounds.",
                evidence_a=outside[15].source,
                suggested_action="Audit full Curve Reports HCR table against Schedule-D Annexure-II.",
            )
        )
    return obs


def _match_sub_estimate_key(desc: str) -> str | None:
    d = desc.lower()
    mapping = [
        ("main carriageway", "main_carriageway"),
        ("service road", "service_road"),
        ("drain", "drain"),
        ("miscellaneous", "misc"),
        ("traffic signs", "traffic_signs"),
        ("reinforced earth", "re_wall"),
        ("grade separated", "grade_sep"),
        ("major bridge", "major_bridges"),
        ("minor bridge", "minor_bridges"),
        ("culvert", "culverts"),
        ("protection work", "protection"),
        ("bus bay", "bus_bay"),
        ("junction", "junction"),
        ("toll plaza", "toll_plaza"),
        ("highway lighting", "lighting"),
        ("utility shifting", "utility"),
        ("total civil construction cost", "total_civil"),
    ]
    for kw, key in mapping:
        if kw in d:
            return key
    return None


def check_suite_6_cost_and_errors(norm: NormalizedProjectData) -> list[ConsistencyObservation]:
    obs: list[ConsistencyObservation] = []

    # 6A. Broken Excel cells (#REF!, #N/A, #VALUE!)
    for idx, err in enumerate(norm.excel_errors, start=1):
        obs.append(
            ConsistencyObservation(
                obs_id=f"S6-ERR-{idx:02d}",
                suite="Suite 6: Cost & Excel Integrity",
                severity="Major",
                title=f"Excel formula errors (#REF! / #N/A / #VALUE!) in '{err['sheet']}'",
                description=f"Sheet '{err['sheet']}' in {err['doc_name']} contains {err['error_count']} broken formula error cell(s).",
                evidence_a=SourceRef(
                    doc_name=err["doc_name"],
                    page_or_sheet=err["sheet"],
                    table_id=err["table_id"],
                    raw_value=f"{err['error_count']} error cells",
                ),
                suggested_action=f"Fix broken cell references in '{err['sheet']}' before finalizing cost/quantity estimate.",
            )
        )

    # 6B. Cost Estimate RECAP (HAM) vs PATSC PPT Abstract of Civil Cost
    by_doc: dict[str, dict[str, Any]] = defaultdict(dict)
    for cl in norm.cost_lines:
        key = _match_sub_estimate_key(cl.description)
        if key and cl.amount_cr is not None:
            by_doc[cl.source.doc_name][key] = cl

    doc_names = sorted(by_doc.keys())
    if len(doc_names) >= 2:
        da, db = doc_names[0], doc_names[1]
        idx = 0
        for key in sorted(set(by_doc[da]) & set(by_doc[db])):
            ca = by_doc[da][key]
            cb = by_doc[db][key]
            diff = abs((ca.amount_cr or 0) - (cb.amount_cr or 0))
            if diff > 0.05:
                idx += 1
                obs.append(
                    ConsistencyObservation(
                        obs_id=f"S6-CST-{idx:02d}",
                        suite="Suite 6: Cost & Excel Integrity",
                        severity="Critical" if diff > 1.0 else "Minor",
                        title=f"Cost mismatch for '{key}' ({ca.amount_cr:.2f} Cr vs {cb.amount_cr:.2f} Cr)",
                        description=f"{da} reports Rs. {ca.amount_cr:.2f} Cr, while {db} reports Rs. {cb.amount_cr:.2f} Cr.",
                        evidence_a=ca.source,
                        evidence_b=cb.source,
                        delta=f"{(cb.amount_cr or 0) - (ca.amount_cr or 0):+.2f} Cr",
                        suggested_action="Synchronize PATSC PPT Abstract of Civil Cost with the latest Cost Estimate RECAP (HAM) sheet.",
                    )
                )

    # 6C. RECAP (HAM) Sub-Estimate Sum vs Total Civil Cost
    recap_lines = [
        cl for cl in norm.cost_lines
        if "recap (ham)" in str(cl.source.page_or_sheet).lower()
    ]
    sub_est_lines = [cl for cl in recap_lines if "sub estimate no." in cl.description.lower() and cl.amount_rs is not None]
    tot_civil_line = next(
        (cl for cl in recap_lines if re.search(r"^\s*total\s+civil\s+cost", cl.description, re.I) and cl.amount_rs is not None),
        None,
    )
    if sub_est_lines and tot_civil_line is not None and tot_civil_line.amount_rs:
        calc_sum = round(sum(cl.amount_rs or 0.0 for cl in sub_est_lines), 2)
        decl_tot = round(tot_civil_line.amount_rs, 2)
        if abs(calc_sum - decl_tot) > 5000.0:
            obs.append(
                ConsistencyObservation(
                    obs_id="S6-SUM-RECAP",
                    suite="Suite 6: Cost & Excel Integrity",
                    severity="Critical",
                    title="RECAP (HAM) Sub-Estimate sum does not match Total Civil Cost",
                    description=(
                        f"Sum of {len(sub_est_lines)} Sub Estimates in RECAP (HAM) is Rs. {calc_sum/1e7:.4f} Cr, "
                        f"whereas declared Total Civil Cost is Rs. {decl_tot/1e7:.4f} Cr."
                    ),
                    evidence_a=SourceRef(
                        doc_name=tot_civil_line.source.doc_name,
                        page_or_sheet="RECAP (HAM)",
                        raw_value=f"Sum of {len(sub_est_lines)} sub-estimates = Rs. {calc_sum:,.2f}",
                    ),
                    evidence_b=tot_civil_line.source,
                    delta=f"Rs. {(calc_sum - decl_tot)/1e7:+.4f} Cr",
                    suggested_action="Audit RECAP (HAM) summation range to ensure all sub-estimates are included cleanly.",
                )
            )

    # 6D. BOQ Row Arithmetic (Qty x Rate = Amount) & Duplicate Items across Excel & structured BOQ tables
    arith_idx = 0
    dup_idx = 0
    for doc_name, data in sorted(norm.docs.items()):
        for tbl in data.get("tables", []):
            sheet = str(tbl.get("page_or_sheet") or "")
            headers = tbl.get("headers", [])
            rows = tbl.get("rows", [])
            hl = [h.lower().strip() for h in headers]
            qty_i = next((i for i, h in enumerate(hl) if h == "quantity" or h.startswith("qty")), None)
            rate_i = next((i for i, h in enumerate(hl) if h == "rate"), None)
            amt_i = next((i for i, h in enumerate(hl) if h == "amount"), None)
            desc_i = next((i for i, h in enumerate(hl) if "description" in h), None)
            ref_i = next((i for i, h in enumerate(hl) if "reference" in h), None)
            if qty_i is None or rate_i is None or amt_i is None or desc_i is None:
                continue

            seen_items: dict[tuple[str, str, float], tuple[int, str]] = {}
            for r_idx, row in enumerate(rows, start=1):
                if r_idx == 1 and row == ["1", "2", "3", "4", "5", "7", "8"][: len(row)]:
                    continue
                desc = row[desc_i].strip() if desc_i < len(row) else ""
                if not desc or desc.lower().startswith("total"):
                    continue
                qty = parse_float(row[qty_i]) if qty_i < len(row) else None
                rate = parse_float(row[rate_i]) if rate_i < len(row) else None
                amt = parse_float(row[amt_i]) if amt_i < len(row) else None

                if qty is not None and rate is not None and amt is not None and qty > 0 and rate > 0:
                    expected = qty * rate
                    tol = max(10.0, 0.005 * max(amt, expected))
                    if abs(expected - amt) > tol and arith_idx < 10:
                        arith_idx += 1
                        obs.append(
                            ConsistencyObservation(
                                obs_id=f"S6-ARITH-{arith_idx:02d}",
                                suite="Suite 6: Cost & Excel Integrity",
                                severity="Critical",
                                title=f"BOQ arithmetic mismatch (Qty x Rate != Amount) in '{sheet}'",
                                description=(
                                    f"Row {r_idx} ('{desc[:70]}'): Qty ({qty}) x Rate ({rate:,.2f}) = {expected:,.2f}, "
                                    f"but Amount is {amt:,.2f}."
                                ),
                                evidence_a=SourceRef(
                                    doc_name=doc_name,
                                    page_or_sheet=sheet,
                                    row_idx=r_idx,
                                    raw_value=f"Qty={qty} x Rate={rate} = {expected:,.2f}",
                                ),
                                evidence_b=SourceRef(
                                    doc_name=doc_name,
                                    page_or_sheet=sheet,
                                    row_idx=r_idx,
                                    raw_value=f"Declared Amount = {amt:,.2f}",
                                ),
                                delta=f"Rs. {amt - expected:+,.2f}",
                                suggested_action=f"Check unit conversion / formula in sheet '{sheet}' row {r_idx}.",
                            )
                        )

                    ref_val = (row[ref_i].strip().lower() if ref_i is not None and ref_i < len(row) else "")
                    norm_desc = re.sub(r"\s+", " ", desc.lower())[:90]
                    dup_key = (ref_val, norm_desc, round(rate, 2))
                    if dup_key in seen_items and dup_idx < 10:
                        first_r, first_val = seen_items[dup_key]
                        dup_idx += 1
                        obs.append(
                            ConsistencyObservation(
                                obs_id=f"S6-DUP-{dup_idx:02d}",
                                suite="Suite 6: Cost & Excel Integrity",
                                severity="Major",
                                title=f"Possible duplicate BOQ item in '{sheet}'",
                                description=f"Identical item & rate (Rs. {rate:,.2f}) appears at row {first_r} and row {r_idx} in '{sheet}'.",
                                evidence_a=SourceRef(doc_name=doc_name, page_or_sheet=sheet, row_idx=first_r, raw_value=first_val),
                                evidence_b=SourceRef(doc_name=doc_name, page_or_sheet=sheet, row_idx=r_idx, raw_value=f"{desc[:80]} | Qty={qty} | Rate={rate}"),
                                delta="Duplicate BOQ line",
                                suggested_action=f"Verify rows {first_r} and {r_idx} in '{sheet}' are distinct locations/items rather than double-counted.",
                            )
                        )
                    else:
                        seen_items[dup_key] = (r_idx, f"{desc[:80]} | Qty={qty} | Rate={rate}")

    return obs
