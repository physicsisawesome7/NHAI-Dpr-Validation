from __future__ import annotations

import json
from pathlib import Path
import re
from typing import Any

from src.dpr_ingest.chainage import extract_chainages_m

from .models import (
    CanonicalCostLine,
    CanonicalInterval,
    CanonicalStructure,
    SourceRef,
)

_SPAN_PART_RE = re.compile(r"(\d+)\s*[xX×]\s*(\d+(?:\.\d+)?)")


def parse_float(val: str | None) -> float | None:
    if val is None:
        return None
    s = str(val).replace(",", "").strip()
    s = re.sub(r"\s*(?:km/h|kmph|km|m|cr\.?|rs\.?|°)\s*$", "", s, flags=re.IGNORECASE)
    if not s or s in {"-", "–", "NA", "N/A", "nil", "#REF!", "#N/A", "#VALUE!"}:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_chainage_val(val: str | None) -> int | None:
    if not val:
        return None
    s = str(val).strip()
    found = extract_chainages_m(s)
    if found:
        return found[0]
    cleaned = s.replace(",", "").strip()
    if re.fullmatch(r"\d{5,6}(?:\.\d+)?", cleaned):
        return int(round(float(cleaned)))
    return None


def parse_span_expr(raw: str) -> tuple[list[tuple[int, float]], float | None]:
    if not raw:
        return [], None
    matches = _SPAN_PART_RE.findall(raw)
    if not matches:
        return [], None
    spans = [(int(cnt), float(ln)) for cnt, ln in matches]
    total = round(sum(cnt * ln for cnt, ln in spans), 3)
    return spans, total


def normalize_structure_category(raw: str, hint: str = "") -> str:
    txt = f"{raw} {hint}".lower()
    if "major" in txt or "mjb" in txt:
        return "MJB"
    if "minor" in txt or "mnb" in txt:
        return "MNB"
    if "flyover" in txt:
        return "Flyover"
    if "lvup" in txt:
        return "LVUP"
    if "svup" in txt:
        return "SVUP"
    if "vup" in txt:
        return "VUP"
    if "pup" in txt:
        return "PUP"
    if "fob" in txt or "foot over" in txt:
        return "FOB"
    if "rob" in txt or "railway" in txt:
        return "ROB"
    if "pipe culvert" in txt:
        return "Pipe Culvert"
    if "box culvert" in txt or "slab culvert" in txt or "culvert" in txt:
        return "Box/Slab Culvert"
    return raw.strip() or "Other"


def _col_idx(headers: list[str], *patterns: str) -> int | None:
    lowered = [h.lower() for h in headers]
    for pat in patterns:
        rx = re.compile(pat, re.IGNORECASE)
        for i, h in enumerate(lowered):
            if rx.search(h):
                return i
    return None


def _get(row: list[str], idx: int | None) -> str:
    if idx is None or idx < 0 or idx >= len(row):
        return ""
    return row[idx].strip()


class NormalizedProjectData:
    """Holds all canonical entities extracted from a project's extracted/*.json files."""

    def __init__(self, project_dir: str | Path) -> None:
        self.project_dir = Path(project_dir)
        self.extracted_dir = self.project_dir / "extracted"
        self.docs: dict[str, dict[str, Any]] = {}
        self.intervals: list[CanonicalInterval] = []
        self.structures: list[CanonicalStructure] = []
        self.cost_lines: list[CanonicalCostLine] = []
        self.tcs_summaries: list[CanonicalInterval] = []
        self.excel_errors: list[dict[str, Any]] = []
        self.declared_totals: list[dict[str, Any]] = []
        self.underpass_clearances: list[dict[str, Any]] = []
        self.pavement_crusts: list[dict[str, Any]] = []
        self._load_all()

    def _load_all(self) -> None:
        for fp in sorted(self.extracted_dir.glob("*.json")):
            data = json.loads(fp.read_text(encoding="utf-8"))
            doc_name = data["doc_name"]
            self.docs[doc_name] = data
            doc_type = data.get("doc_type", "")

            if doc_type == "cost_estimate" or "cost estimate" in doc_name.lower():
                self._normalize_cost_estimate(data)
            elif doc_type == "curve_report" or "curve report" in doc_name.lower():
                self._normalize_curve_report(data)
            elif doc_type == "patsc_ppt" or doc_name.lower().endswith(".pptx"):
                self._normalize_patsc_ppt(data)
            elif doc_type == "schedule_d" or "schedule d" in doc_name.lower():
                self._normalize_schedule_d(data)
            elif doc_type == "schedule_a" or "schedule a" in doc_name.lower():
                self._normalize_schedule_a(data)
            elif doc_type == "schedule_b" or "schedule b" in doc_name.lower():
                self._normalize_schedule_b(data)
            elif doc_type == "tcs_drawing" or "tcs" in doc_name.lower():
                self._normalize_tcs_drawing(data)
            elif "plan & profile" in doc_name.lower() or "plan and profile" in doc_name.lower():
                self._normalize_plan_profile(data)

    def _normalize_cost_estimate(self, data: dict[str, Any]) -> None:
        doc_name = data["doc_name"]
        for tbl in data.get("tables", []):
            sheet = str(tbl["page_or_sheet"])
            headers = tbl.get("headers", [])
            rows = tbl.get("rows", [])
            tid = tbl.get("table_id")

            # Check Excel formula/cell errors recorded in caption or cells
            cap = tbl.get("caption", "")
            m_err = re.search(r"excel_errors=(\d+)", cap)
            if m_err and int(m_err.group(1)) > 0:
                self.excel_errors.append(
                    {
                        "doc_name": doc_name,
                        "sheet": sheet,
                        "table_id": tid,
                        "error_count": int(m_err.group(1)),
                    }
                )

            if sheet == "RECAP (HAM)":
                for r_idx, row in enumerate(rows, start=1):
                    sr = _get(row, 0)
                    desc = _get(row, 1)
                    amt_rs = parse_float(_get(row, 2))
                    amt_cr = parse_float(_get(row, 3))
                    if desc and (amt_rs is not None or amt_cr is not None):
                        sub_m = re.search(r"Sub Estimate No\.?\s*([0-9A-Za-z]+)", desc, re.I)
                        sub_no = sub_m.group(1).upper() if sub_m else sr
                        self.cost_lines.append(
                            CanonicalCostLine(
                                sub_estimate_no=sub_no,
                                description=desc,
                                amount_rs=amt_rs,
                                amount_cr=amt_cr,
                                source=SourceRef(
                                    doc_name=doc_name,
                                    page_or_sheet=sheet,
                                    table_id=tid,
                                    row_idx=r_idx,
                                    raw_value=f"{desc} | {amt_cr} Cr",
                                ),
                            )
                        )

            elif sheet == "Lane Configuration":
                for r_idx, row in enumerate(rows, start=1):
                    label = _get(row, 1)
                    tot_len = parse_float(_get(row, 2))
                    str_len = parse_float(_get(row, 3))
                    net_len = parse_float(_get(row, 4))
                    if label.upper().startswith("TCS") and tot_len is not None:
                        self.tcs_summaries.append(
                            CanonicalInterval(
                                kind="tcs_summary",
                                label=label.upper().replace(" ", ""),
                                declared_length_m=tot_len,
                                extra={"structure_length_m": str_len, "net_length_m": net_len},
                                source=SourceRef(
                                    doc_name=doc_name,
                                    page_or_sheet=sheet,
                                    table_id=tid,
                                    row_idx=r_idx,
                                    raw_value=f"{label}: {tot_len} m",
                                ),
                            )
                        )
                    elif label == "" and _get(row, 0) == "" and tot_len is not None and tot_len > 10000:
                        self.declared_totals.append(
                            {
                                "kind": "lane_config_total_m",
                                "value": tot_len,
                                "source": SourceRef(
                                    doc_name=doc_name,
                                    page_or_sheet=sheet,
                                    table_id=tid,
                                    row_idx=r_idx,
                                    raw_value=f"Total={tot_len}",
                                ),
                            }
                        )

            elif sheet == "Bridge":
                ch_i = _col_idx(headers, r"^chainage")
                st_i = _col_idx(headers, r"^structure")
                sk_i = _col_idx(headers, r"^skew")
                sp_i = _col_idx(headers, r"proposed structure")
                pr_i = _col_idx(headers, r"^proposal")
                dw_i = _col_idx(headers, r"deck width")
                am_i = _col_idx(headers, r"^amount")
                for r_idx, row in enumerate(rows, start=1):
                    ch = parse_chainage_val(_get(row, ch_i))
                    st = _get(row, st_i)
                    if ch is None or not st:
                        continue
                    # Span can be split across 3 cols (No | x | Span)
                    span_parts = [
                        _get(row, sp_i),
                        _get(row, (sp_i + 1) if sp_i is not None else None),
                        _get(row, (sp_i + 2) if sp_i is not None else None),
                    ]
                    span_raw = " ".join(p for p in span_parts if p)
                    spans, total_len = parse_span_expr(span_raw)
                    self.structures.append(
                        CanonicalStructure(
                            category=normalize_structure_category(st),
                            design_chainage_m=ch,
                            span_raw=span_raw,
                            spans=spans,
                            total_length_m=total_len,
                            deck_width_m=parse_float(_get(row, dw_i)),
                            skew_deg=parse_float(_get(row, sk_i)),
                            proposal=_get(row, pr_i),
                            amount_rs=parse_float(_get(row, am_i)),
                            source=SourceRef(
                                doc_name=doc_name,
                                page_or_sheet=sheet,
                                table_id=tid,
                                row_idx=r_idx,
                                raw_value=f"{st} @ {ch} ({span_raw})",
                            ),
                        )
                    )

            elif sheet == "Grade Separator":
                ch_i = _col_idx(headers, r"^chainage")
                st_i = _col_idx(headers, r"^structure")
                sz_i = _col_idx(headers, r"^size")
                pr_i = _col_idx(headers, r"^proposal")
                am_i = _col_idx(headers, r"^amount")
                for r_idx, row in enumerate(rows, start=1):
                    ch = parse_chainage_val(_get(row, ch_i))
                    st = _get(row, st_i)
                    if ch is None or not st:
                        continue
                    span_raw = _get(row, sz_i)
                    spans, total_len = parse_span_expr(span_raw)
                    self.structures.append(
                        CanonicalStructure(
                            category=normalize_structure_category(st),
                            design_chainage_m=ch,
                            span_raw=span_raw,
                            spans=spans,
                            total_length_m=total_len,
                            proposal=_get(row, pr_i),
                            amount_rs=parse_float(_get(row, am_i)),
                            source=SourceRef(
                                doc_name=doc_name,
                                page_or_sheet=sheet,
                                table_id=tid,
                                row_idx=r_idx,
                                raw_value=f"{st} @ {ch} ({span_raw})",
                            ),
                        )
                    )

    def _normalize_patsc_ppt(self, data: dict[str, Any]) -> None:
        doc_name = data["doc_name"]
        for tbl in data.get("tables", []):
            slide = tbl["page_or_sheet"]
            sec = tbl.get("section_path", "")
            headers = tbl.get("headers", [])
            rows = tbl.get("rows", [])
            tid = tbl.get("table_id")

            # Structure tables (Slides 18-23)
            if "proposed structures" in sec.lower():
                ch_i = _col_idx(headers, r"design chainage")
                st_i = _col_idx(headers, r"structure type")
                sp_i = _col_idx(headers, r"proposed span")
                ln_i = _col_idx(headers, r"total.*length")
                vc_i = _col_idx(headers, r"vertical clearance")
                sk_i = _col_idx(headers, r"skew")
                rm_i = _col_idx(headers, r"remarks")

                # Slide 18 = Major Bridges (2 tables), Slides 19-20 = Minor Bridges, 21-23 = Grade Separated
                default_cat = "MJB" if slide == 18 else ("MNB" if slide in {19, 20} else "")
                for r_idx, row in enumerate(rows, start=1):
                    ch = parse_chainage_val(_get(row, ch_i))
                    if ch is None:
                        continue
                    raw_type = _get(row, st_i) if st_i is not None else default_cat
                    cat = normalize_structure_category(raw_type, default_cat)
                    span_raw = _get(row, sp_i)
                    spans, parsed_len = parse_span_expr(span_raw)
                    tot_len = parse_float(_get(row, ln_i)) or parsed_len
                    self.structures.append(
                        CanonicalStructure(
                            category=cat,
                            design_chainage_m=ch,
                            span_raw=span_raw,
                            spans=spans,
                            total_length_m=tot_len,
                            clearance_m=parse_float(_get(row, vc_i)),
                            skew_deg=parse_float(_get(row, sk_i)),
                            proposal=_get(row, rm_i),
                            source=SourceRef(
                                doc_name=doc_name,
                                page_or_sheet=f"Slide {slide}",
                                table_id=tid,
                                row_idx=r_idx,
                                raw_value=f"{cat} @ { _get(row, ch_i) } ({span_raw})",
                            ),
                        )
                    )

            # Abstract of Civil Cost (Slides 25-27)
            elif "abstract of civil cost" in sec.lower():
                for r_idx, row in enumerate(rows, start=1):
                    sr = _get(row, 0)
                    desc = _get(row, 1)
                    amt_cr = parse_float(_get(row, 2))
                    if desc and amt_cr is not None:
                        self.cost_lines.append(
                            CanonicalCostLine(
                                sub_estimate_no=sr.strip(),
                                description=desc,
                                amount_cr=amt_cr,
                                source=SourceRef(
                                    doc_name=doc_name,
                                    page_or_sheet=f"Slide {slide}",
                                    table_id=tid,
                                    row_idx=r_idx,
                                    raw_value=f"{sr}. {desc} | {amt_cr} Cr",
                                ),
                            )
                        )

    def _normalize_schedule_d(self, data: dict[str, Any]) -> None:
        doc_name = data["doc_name"]
        for tbl in data.get("tables", []):
            headers = tbl.get("headers", [])
            rows = tbl.get("rows", [])
            pno = tbl.get("page_or_sheet")
            tid = tbl.get("table_id")
            if any("speed" in h.lower() for h in headers):
                for r_idx, row in enumerate(rows, start=1):
                    sr = _get(row, 0)
                    f_m = parse_chainage_val(_get(row, 1))
                    t_m = parse_chainage_val(_get(row, 2))
                    ln = parse_float(_get(row, 3))
                    spd = _get(row, 4)
                    if sr.lower().startswith("total") or "total" in _get(row, 2).lower() or "total" in _get(row, 1).lower():
                        tot_val = ln or parse_float(_get(row, 3))
                        if tot_val is not None:
                            self.declared_totals.append(
                                {
                                    "kind": "schedule_d_speed_dev_total_m",
                                    "value": tot_val,
                                    "source": SourceRef(
                                        doc_name=doc_name,
                                        page_or_sheet=pno,
                                        table_id=tid,
                                        row_idx=r_idx,
                                        raw_value=f"Total Length = {tot_val}",
                                    ),
                                }
                            )
                    elif f_m is not None and t_m is not None:
                        self.intervals.append(
                            CanonicalInterval(
                                kind="speed_deviation",
                                label=spd or "80 km/h",
                                from_m=f_m,
                                to_m=t_m,
                                declared_length_m=ln,
                                extra={"speed_kmph": parse_float(spd)},
                                source=SourceRef(
                                    doc_name=doc_name,
                                    page_or_sheet=pno,
                                    table_id=tid,
                                    row_idx=r_idx,
                                    raw_value=f"{_get(row,1)} to {_get(row,2)} ({ln}m @ {spd})",
                                ),
                            )
                        )

    def _normalize_schedule_a(self, data: dict[str, Any]) -> None:
        doc_name = data["doc_name"]
        for tbl in data.get("tables", []):
            headers = tbl.get("headers", [])
            rows = tbl.get("rows", [])
            pno = tbl.get("page_or_sheet")
            tid = tbl.get("table_id")
            sec = tbl.get("section_path", "")
            if "project highway" in sec.lower() and any("chainage.from" in h.lower() for h in headers):
                for r_idx, row in enumerate(rows, start=1):
                    f_m = parse_chainage_val(_get(row, 0))
                    t_m = parse_chainage_val(_get(row, 1))
                    ln_km = parse_float(_get(row, 2))
                    if f_m is not None and t_m is not None:
                        self.intervals.append(
                            CanonicalInterval(
                                kind="highway_section",
                                label=_get(row, 4) or "Existing Highway",
                                from_m=f_m,
                                to_m=t_m,
                                declared_length_m=(ln_km * 1000.0) if ln_km is not None else None,
                                source=SourceRef(
                                    doc_name=doc_name,
                                    page_or_sheet=pno,
                                    table_id=tid,
                                    row_idx=r_idx,
                                    raw_value=f"{_get(row,0)}-{_get(row,1)} ({ln_km} km)",
                                ),
                            )
                        )
                    elif "total" in _get(row, 0).lower() or "total" in _get(row, 1).lower():
                        if ln_km is not None:
                            self.declared_totals.append(
                                {
                                    "kind": "schedule_a_existing_total_km",
                                    "value": ln_km,
                                    "source": SourceRef(
                                        doc_name=doc_name,
                                        page_or_sheet=pno,
                                        table_id=tid,
                                        row_idx=r_idx,
                                        raw_value=f"Total = {ln_km} km",
                                    ),
                                }
                            )

    def _normalize_curve_report(self, data: dict[str, Any]) -> None:
        doc_name = data["doc_name"]
        for tbl in data.get("tables", []):
            sheet = str(tbl["page_or_sheet"])
            headers = tbl.get("headers", [])
            rows = tbl.get("rows", [])
            tid = tbl.get("table_id")
            if sheet.strip() == "HCR":
                st_i = _col_idx(headers, r"^start station$")
                en_i = _col_idx(headers, r"^end station$")
                sp_i = _col_idx(headers, r"^design speed$")
                tp_i = _col_idx(headers, r"^type$")
                rad_i = _col_idx(headers, r"^radius$")
                for r_idx, row in enumerate(rows, start=1):
                    f_m = parse_chainage_val(_get(row, st_i))
                    t_m = parse_chainage_val(_get(row, en_i))
                    spd = parse_float(_get(row, sp_i))
                    if f_m is not None and t_m is not None and spd is not None:
                        self.intervals.append(
                            CanonicalInterval(
                                kind="curve_speed",
                                label=f"{int(spd)} km/h",
                                from_m=f_m,
                                to_m=t_m,
                                extra={
                                    "speed_kmph": spd,
                                    "entity_type": _get(row, tp_i),
                                    "radius_m": parse_float(_get(row, rad_i)),
                                },
                                source=SourceRef(
                                    doc_name=doc_name,
                                    page_or_sheet=sheet,
                                    table_id=tid,
                                    row_idx=r_idx,
                                    raw_value=f"{_get(row,st_i)}-{_get(row,en_i)} @ {int(spd)} km/h (R={_get(row,rad_i)})",
                                ),
                            )
                        )

    def _normalize_tcs_drawing(self, data: dict[str, Any]) -> None:
        doc_name = data["doc_name"]
        for ch in data.get("chunks", []):
            vis = ch.get("metadata", {}).get("vision_extracted")
            if not isinstance(vis, dict) or vis.get("image_type") != "TCS_DRAWING":
                continue
            tcs_id = (vis.get("tcs_id") or "").upper().replace(" ", "")
            pno = ch.get("page_or_sheet", "")
            rows = vis.get("chainage_table", []) or []
            if not tcs_id or not rows:
                continue
            row_sum = 0.0
            for r_idx, r in enumerate(rows, start=1):
                f_m = parse_chainage_val(r.get("from_km"))
                t_m = parse_chainage_val(r.get("to_km"))
                ln = r.get("length_m")
                if ln is not None:
                    row_sum += float(ln)
                self.intervals.append(
                    CanonicalInterval(
                        kind="tcs",
                        label=tcs_id,
                        from_m=f_m,
                        to_m=t_m,
                        declared_length_m=float(ln) if ln is not None else None,
                        source=SourceRef(
                            doc_name=doc_name,
                            page_or_sheet=pno,
                            row_idx=r_idx,
                            raw_value=f"{tcs_id}: {r.get('from_km')} to {r.get('to_km')} ({ln} m)",
                        ),
                    )
                )
            self.tcs_summaries.append(
                CanonicalInterval(
                    kind="tcs_summary",
                    label=tcs_id,
                    declared_length_m=round(row_sum, 2),
                    source=SourceRef(
                        doc_name=doc_name,
                        page_or_sheet=pno,
                        raw_value=f"{tcs_id} sum of {len(rows)} rows = {row_sum} m",
                    ),
                )
            )

        # Also normalize tabular TCS Schedule PDFs (e.g. TCS Schedule NH-753B)
        tcs_totals: dict[str, float] = {}
        tcs_pages: dict[str, Any] = {}
        for tbl in data.get("tables", []):
            headers = tbl.get("headers", [])
            rows = tbl.get("rows", [])
            all_rows = [headers, *rows] if headers and re.fullmatch(r"\d+", headers[0].strip()) else rows
            pno = tbl.get("page_or_sheet", "")
            tid = tbl.get("table_id")
            for r_idx, row in enumerate(all_rows, start=1):
                if len(row) < 5:
                    continue
                f_m = parse_chainage_val(_get(row, 1))
                t_m = parse_chainage_val(_get(row, 2))
                ln = parse_float(_get(row, 3))
                tcs_id = re.sub(r"\s+", "", _get(row, 4).upper())
                if not tcs_id.startswith("TCS") or ln is None:
                    continue
                tcs_totals[tcs_id] = tcs_totals.get(tcs_id, 0.0) + ln
                tcs_pages.setdefault(tcs_id, pno)
                self.intervals.append(
                    CanonicalInterval(
                        kind="tcs",
                        label=tcs_id,
                        from_m=f_m,
                        to_m=t_m,
                        declared_length_m=ln,
                        source=SourceRef(
                            doc_name=doc_name,
                            page_or_sheet=pno,
                            table_id=tid,
                            row_idx=r_idx,
                            raw_value=f"{tcs_id}: {_get(row,1)} to {_get(row,2)} ({ln} m)",
                        ),
                    )
                )
        for tcs_id, tot_len in sorted(tcs_totals.items()):
            self.tcs_summaries.append(
                CanonicalInterval(
                    kind="tcs_summary",
                    label=tcs_id,
                    declared_length_m=round(tot_len, 2),
                    source=SourceRef(
                        doc_name=doc_name,
                        page_or_sheet=tcs_pages[tcs_id],
                        raw_value=f"{tcs_id} Schedule total = {round(tot_len, 2)} m",
                    ),
                )
            )

    def _normalize_schedule_b(self, data: dict[str, Any]) -> None:
        doc_name = data["doc_name"]
        tcs_totals: dict[str, float] = {}
        tcs_pages: dict[str, Any] = {}
        seen_struct: set[tuple[str, int, str]] = set()

        for tbl in data.get("tables", []):
            sec = str(tbl.get("section_path") or "")
            sec_low = sec.lower()
            pno = tbl.get("page_or_sheet", "")
            tid = tbl.get("table_id")
            headers = tbl.get("headers", [])
            rows = tbl.get("rows", [])
            all_rows = [headers, *rows] if headers and re.fullmatch(r"\d+", headers[0].strip()) else rows

            # 1. Underpass Clearances (2.6)
            if "2.6" in sec or "clearance at underpasses" in sec_low:
                for row in rows:
                    if len(row) >= 3:
                        v_clr = parse_float(_get(row, 1))
                        h_clr = parse_float(_get(row, 2))
                        if v_clr is not None:
                            self.underpass_clearances.append(
                                {
                                    "category": normalize_structure_category(_get(row, 0)),
                                    "vertical_m": v_clr,
                                    "horizontal_m": h_clr,
                                    "doc_name": doc_name,
                                    "page": pno,
                                    "raw": " | ".join(row),
                                }
                            )

            # 2. Pavement Crust Composition (5.3.1 / 5.3.3)
            elif "pavement composition" in " ".join(headers).lower() or "5.3." in sec:
                for row in rows:
                    if len(row) >= 2:
                        thk = parse_float(_get(row, 1))
                        if thk is not None:
                            self.pavement_crusts.append(
                                {
                                    "section": sec,
                                    "layer": _get(row, 0),
                                    "thickness_mm": thk,
                                    "doc_name": doc_name,
                                    "page": pno,
                                }
                            )

            # 3. TCS Schedule inside Schedule B (2.10)
            elif "2.10" in sec or "typical cross section" in sec_low:
                for r_idx, row in enumerate(all_rows, start=1):
                    if len(row) < 5:
                        continue
                    f_m = parse_chainage_val(_get(row, 1))
                    t_m = parse_chainage_val(_get(row, 2))
                    ln = parse_float(_get(row, 3))
                    tcs_id = re.sub(r"\s+", "", _get(row, 4).upper())
                    if not tcs_id.startswith("TCS") or ln is None:
                        continue
                    tcs_totals[tcs_id] = tcs_totals.get(tcs_id, 0.0) + ln
                    tcs_pages.setdefault(tcs_id, pno)
                    self.intervals.append(
                        CanonicalInterval(
                            kind="tcs",
                            label=tcs_id,
                            from_m=f_m,
                            to_m=t_m,
                            declared_length_m=ln,
                            source=SourceRef(
                                doc_name=doc_name,
                                page_or_sheet=pno,
                                table_id=tid,
                                row_idx=r_idx,
                                raw_value=f"{tcs_id}: {_get(row,1)} to {_get(row,2)} ({ln} m)",
                            ),
                        )
                    )

            # 4. Structures Inventory (VUP, LVUP, SVUP, PUP, Flyover, Major/Minor Bridge, Culverts)
            elif any(k in sec_low for k in ["2.9.2", "2.9.3", "2.9.4", "2.9.5", "2.9.8", "major bridge", "minor bridge", "culvert"]):
                cat_hint = sec
                ch_i = _col_idx(headers, r"design chainage|chainage")
                if ch_i is None:
                    ch_i = 1
                sp_i = _col_idx(headers, r"span arrangement|clear span|span length")
                vclr_i = _col_idx(headers, r"vertical clearance")
                nos_i = _col_idx(headers, r"\bnos\.?\b")
                slen_i = _col_idx(headers, r"span \(m\)|span length \(m\)")

                for r_idx, row in enumerate(all_rows, start=1):
                    if not row or _get(row, 0).lower() in {"nil", "sr. no.", "sr. no"}:
                        continue
                    ch_m = parse_chainage_val(_get(row, ch_i))
                    if ch_m is None:
                        continue
                    span_str = ""
                    if nos_i is not None and slen_i is not None and _get(row, nos_i) and _get(row, slen_i):
                        span_str = f"{_get(row, nos_i)} x {_get(row, slen_i)}"
                    elif sp_i is not None:
                        span_str = _get(row, sp_i)
                    else:
                        # Fallback: find a cell matching NxM span pattern
                        for cell in row:
                            if _SPAN_PART_RE.search(cell):
                                span_str = cell.strip()
                                break
                    cat = normalize_structure_category(cat_hint, " ".join(row))
                    if cat in {"Other", "VOP"}:
                        continue
                    key = (cat, ch_m, span_str)
                    if key in seen_struct:
                        continue
                    seen_struct.add(key)
                    _, total_len = parse_span_expr(span_str)
                    v_clr = parse_float(_get(row, vclr_i))
                    self.structures.append(
                        CanonicalStructure(
                            category=cat,
                            design_chainage_m=ch_m,
                            span_raw=span_str,
                            total_length_m=total_len,
                            extra={"vertical_clearance_m": v_clr, "section": sec},
                            source=SourceRef(
                                doc_name=doc_name,
                                page_or_sheet=pno,
                                table_id=tid,
                                row_idx=r_idx,
                                chainage=_get(row, ch_i),
                                raw_value=" | ".join(c for c in row if c),
                            ),
                        )
                    )

        for tcs_id, tot_len in sorted(tcs_totals.items()):
            self.tcs_summaries.append(
                CanonicalInterval(
                    kind="tcs_summary",
                    label=tcs_id,
                    declared_length_m=round(tot_len, 2),
                    source=SourceRef(
                        doc_name=doc_name,
                        page_or_sheet=tcs_pages[tcs_id],
                        raw_value=f"{tcs_id} Schedule B total = {round(tot_len, 2)} m",
                    ),
                )
            )

    def _normalize_plan_profile(self, data: dict[str, Any]) -> None:
        doc_name = data["doc_name"]
        seen: set[tuple[str, int]] = set()
        for ch in data.get("chunks", []):
            callouts = ch.get("metadata", {}).get("callouts") or []
            pno = ch.get("page_or_sheet", "")
            for idx, co in enumerate(callouts, start=1):
                ch_m = parse_chainage_val(co)
                if ch_m is None:
                    continue
                cat = normalize_structure_category(co)
                if cat == "Other" or "hpc" in co.lower():
                    if "hpc" in co.lower():
                        cat = "Pipe Culvert"
                    else:
                        continue
                if (cat, ch_m) in seen:
                    continue
                seen.add((cat, ch_m))
                _, total_len = parse_span_expr(co)
                self.structures.append(
                    CanonicalStructure(
                        category=cat,
                        design_chainage_m=ch_m,
                        span_raw=co,
                        total_length_m=total_len,
                        source=SourceRef(
                            doc_name=doc_name,
                            page_or_sheet=pno,
                            row_idx=idx,
                            raw_value=co,
                        ),
                    )
                )
