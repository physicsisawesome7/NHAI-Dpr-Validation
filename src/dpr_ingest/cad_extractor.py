from __future__ import annotations

from collections import defaultdict
import importlib.util
from pathlib import Path
import re
import sys
from typing import Any

import pymupdf

from .chainage import extract_chainages_m, make_chunk_id
from .models import DocumentExtractionResult, ExtractedChunk, ExtractedTable

_GADPDF_PATH = Path(__file__).resolve().parents[2] / "gad-section-extractor" / "scripts" / "gadpdf.py"
_SPEC = importlib.util.spec_from_file_location("nhai_gadpdf", str(_GADPDF_PATH))
assert _SPEC and _SPEC.loader
_GADPDF = importlib.util.module_from_spec(_SPEC)
sys.modules["nhai_gadpdf"] = _GADPDF
_SPEC.loader.exec_module(_GADPDF)

_CHAINAGE_TOKEN_RE = re.compile(r"^\d{1,3}\+\d{3}(?:\.\d+)?$")
_STRUCT_HINT_RE = re.compile(
    r"\b(?:TYPE\s*:?\s*(?:BOX\s*CULVERT|HPC|PIPE\s*CULVERT|SLAB\s*CULVERT)|"
    r"VUP|LVUP|SVUP|PUP|FOB|FLYOVER|MJB|MNB|MAJOR\s+BRIDGE|MINOR\s+BRIDGE|ROB|RUB)\b",
    re.I,
)
_CAD_TITLE_HINT_RE = re.compile(
    r"TYPICAL\s+CROSS\s+SECTION|PLAN\s+AND\s+PROFILE|ROAD\s+FURNITURE|"
    r"GENERAL\s+ARRANGEMENT|PRO\.\s*FRL|ERL/EGL|PROPOSED\s+ROW|MINIMUM\s+PROW",
    re.I,
)


def is_vector_cad_pdf(file_path: str | Path) -> bool:
    """Return True when the PDF is predominantly CAD-exported landscape vector drawings."""
    path = Path(file_path)
    if path.suffix.lower() != ".pdf":
        return False
    doc = pymupdf.open(str(path))
    try:
        n_pages = len(doc)
        if n_pages == 0:
            return False
        sample_idxs = [i for i in (0, 1, 2, min(4, n_pages - 1)) if i < n_pages]
        cad_hits = 0
        for idx in set(sample_idxs):
            pg = doc[idx]
            w, h = pg.rect.width, pg.rect.height
            draw_cnt = len(pg.get_drawings())
            txt = pg.get_text() or ""
            shx_cnt = sum(
                1 for a in (pg.annots() or [])
                if (a.info.get("title") or "") == "AutoCAD SHX Text"
            )
            if w > h * 1.15 and (draw_cnt >= 1000 or shx_cnt >= 2):
                cad_hits += 1
        return cad_hits >= 1 and (n_pages >= 4 or any(doc[i].rect.width > doc[i].rect.height * 1.2 for i in sample_idxs))
    finally:
        doc.close()


def _line_cy(line: dict[str, Any]) -> float:
    b = line["bbox"]
    return 0.5 * (b[1] + b[3])


def _line_cx(line: dict[str, Any]) -> float:
    b = line["bbox"]
    return 0.5 * (b[0] + b[2])


def _extract_profile_band_table(
    lines: list[dict[str, Any]], W: float, H: float, doc_name: str, pno: int
) -> ExtractedTable | None:
    """Reconstruct Civil 3D / AutoCAD Plan & Profile bottom data band by (Y-row, X-chainage)."""
    vis = [l for l in lines if not l.get("hidden")]
    band_top = 0.57 * H
    band_bot = 0.91 * H

    # Row labels sit horizontally on the left strip (e.g. PRO. FRL, ERL/EGL, EGL AT 15 M)
    labels = [
        l for l in vis
        if not l.get("vertical") and l["bbox"][0] <= 0.14 * W and band_top <= _line_cy(l) <= band_bot and len(l["text"].strip()) >= 2
    ]
    # Station values (FRL, EGL, chainages) inside the band are often plotted rotated 90 deg (vertical=True)
    vals = [
        l for l in vis
        if l["bbox"][0] > 0.09 * W and l["bbox"][2] < 0.85 * W and band_top <= _line_cy(l) <= band_bot
    ]
    if len(vals) < 6:
        return None

    # Identify chainage row and columns
    ch_items = sorted([v for v in vals if _CHAINAGE_TOKEN_RE.match(v["text"].strip())], key=_line_cx)
    if len(ch_items) < 3:
        return None

    # Merge labels vertically within 8pt into unique row buckets
    labels.sort(key=_line_cy)
    row_defs: list[tuple[float, str]] = []
    for lb in labels:
        cy = _line_cy(lb)
        txt = lb["text"].strip()
        if row_defs and abs(cy - row_defs[-1][0]) <= 8.0:
            prev_y, prev_t = row_defs[-1]
            row_defs[-1] = (0.5 * (prev_y + cy), f"{prev_t} {txt}")
        else:
            row_defs.append((cy, txt))

    ch_y = sum(_line_cy(c) for c in ch_items) / len(ch_items)
    if not any(abs(ry - ch_y) <= 10.0 for ry, _ in row_defs):
        row_defs.append((ch_y, "CHAINAGE"))
    row_defs.sort(key=lambda r: r[0])

    # Align values to chainage columns by X proximity
    col_xs = [_line_cx(c) for c in ch_items]
    col_headers = [c["text"].strip() for c in ch_items]
    grid: dict[int, dict[int, str]] = defaultdict(dict)
    for v in vals:
        vy = _line_cy(v)
        vx = _line_cx(v)
        r_idx, r_dist = min(((i, abs(vy - ry)) for i, (ry, _) in enumerate(row_defs)), key=lambda x: x[1])
        if r_dist > 14.0:
            continue
        c_idx, c_dist = min(((j, abs(vx - cx)) for j, cx in enumerate(col_xs)), key=lambda x: x[1])
        if c_dist > 18.0:
            continue
        prev = grid[r_idx].get(c_idx, "")
        grid[r_idx][c_idx] = (f"{prev} {v['text'].strip()}".strip() if prev else v["text"].strip())

    rows: list[list[str]] = []
    for r_idx, (_, label_txt) in enumerate(row_defs):
        if r_idx not in grid:
            continue
        row = [label_txt] + [grid[r_idx].get(j, "") for j in range(len(col_headers))]
        if any(cell for cell in row[1:]):
            rows.append(row)

    if not rows:
        return None
    return ExtractedTable(
        table_id=f"cad_band_p{pno}",
        doc_name=doc_name,
        page_or_sheet=pno,
        section_path="Plan & Profile Data Band",
        headers=["Parameter", *col_headers],
        rows=rows,
    )


def _extract_page_callouts(lines: list[dict[str, Any]]) -> list[str]:
    vis = [l for l in lines if not l.get("hidden")]
    hits = [l for l in vis if _STRUCT_HINT_RE.search(l["text"])]
    out: list[str] = []
    seen: set[str] = set()
    for h in hits:
        hx, hy = _line_cx(h), _line_cy(h)
        nearby = sorted(
            (
                o for o in vis
                if o is not h and abs(_line_cx(o) - hx) <= 95.0 and abs(_line_cy(o) - hy) <= 60.0
                and ("CHAINAGE" in o["text"].upper() or _CHAINAGE_TOKEN_RE.search(o["text"].strip()) or "SIZE" in o["text"].upper() or "SPAN" in o["text"].upper())
            ),
            key=lambda o: abs(_line_cx(o) - hx) + abs(_line_cy(o) - hy),
        )
        summary = h["text"].strip()
        if nearby:
            summary += " | " + " | ".join(n["text"].strip() for n in nearby[:3])
        if summary not in seen:
            seen.add(summary)
            out.append(summary)
    return out


def _extract_tcs_cad_geometry(lines: list[dict[str, Any]], doc_name: str) -> dict[str, Any] | None:
    """Extract highway cross-section widths & crust specs deterministically from CAD TCS vector lines."""
    vis = [l for l in lines if not l.get("hidden")]
    full_up = " ".join(l["text"].upper() for l in vis)
    if "tcs" not in doc_name.lower() and "TYPICAL CROSS SECTION" not in full_up and "CARRIAGEWAY" not in full_up and "CARRIGEWAY" not in full_up:
        return None

    m_tcs = re.search(r"\bTCS[-\s]*(\d+[A-Z]?)\b", full_up)
    tcs_id = f"TCS-{m_tcs.group(1)}" if m_tcs else None
    if not tcs_id:
        return None

    def nearest_dim_mm(label_rx: str, min_mm: int, max_mm: int, x_tol: float = 160.0, y_tol: float = 95.0) -> float | None:
        lbls = [l for l in vis if re.search(label_rx, l["text"], re.I)]
        cands: list[tuple[float, int]] = []
        for lb in lbls:
            lx, ly = _line_cx(lb), _line_cy(lb)
            for l in vis:
                t = l["text"].strip()
                if re.fullmatch(r"\d{3,5}", t):
                    v = int(t)
                    if min_mm <= v <= max_mm and abs(_line_cx(l) - lx) <= x_tol and abs(_line_cy(l) - ly) <= y_tol:
                        dist = abs(_line_cx(l) - lx) + abs(_line_cy(l) - ly)
                        cands.append((dist, v))
        if not cands:
            return None
        cands.sort(key=lambda x: x[0])
        return round(cands[0][1] / 1000.0, 2)

    prow_m = nearest_dim_mm(r"MINIMUM\s+PROW|\bPROW\b|\bROW\b", 15000, 90000, x_tol=260.0, y_tol=180.0)
    cw_m = nearest_dim_mm(r"CARR?IGE?WAY", 5000, 12000)
    paved_m = nearest_dim_mm(r"\bPAVED\b", 1000, 3000)
    earthen_m = nearest_dim_mm(r"\bEARTHEN\b", 500, 3000)
    median_m = nearest_dim_mm(r"\bMEDIAN\b|NJ\s+CRASH|CRASH\s+BARRIER", 1200, 6000)

    crust: list[dict[str, Any]] = []
    for l in vis:
        mc = re.search(r"(\d+(?:\.\d+)?)\s*mm\s+(BC|DBM|WMM|GSB|DLC|PQC|SUBGRADE|REINFORCED\s+WMM)\b", l["text"], re.I)
        if mc:
            layer = mc.group(2).upper().strip()
            thk = float(mc.group(1))
            if not any(c["layer"] == layer and c["thickness_mm"] == thk for c in crust):
                crust.append({"layer": layer, "thickness_mm": thk})

    return {
        "image_type": "TCS_DRAWING",
        "tcs_id": tcs_id,
        "prow_m": prow_m,
        "carriageway_width_m": cw_m,
        "paved_shoulder_m": paved_m,
        "earthen_shoulder_m": earthen_m,
        "median_width_m": median_m,
        "crust_layers": crust,
    }


def extract_cad_pdf(
    file_path: str | Path,
    project_id: str,
    doc_type: str = "dpr_cad_pdf",
    page_range: tuple[int, int] | None = None,
) -> DocumentExtractionResult:
    """Fast deterministic extraction for CAD vector PDFs (Plan & Profile, TCS, Road Furniture, GAD)."""
    path = Path(file_path).resolve()
    doc_name = path.name
    total_pages = _GADPDF.page_count(str(path))
    start_p = max(1, page_range[0]) if page_range else 1
    end_p = min(total_pages, page_range[1]) if page_range else total_pages

    tables: list[ExtractedTable] = []
    chunks: list[ExtractedChunk] = []
    meta_pages = 0

    for pno in range(start_p, end_p + 1):
        sh = _GADPDF.Sheet(str(path), page_no=pno - 1)
        vis = [l for l in sh.lines if not l.get("hidden")]
        if len(vis) < 5:
            continue
        meta_pages += 1

        band_tbl = _extract_profile_band_table(sh.lines, sh.W, sh.H, doc_name, pno)
        if band_tbl is not None:
            tables.append(band_tbl)
            ch_hdr = band_tbl.headers[1:]
            frl_row = next((r for r in band_tbl.rows if "FRL" in r[0].upper()), None)
            egl_row = next((r for r in band_tbl.rows if "ERL" in r[0].upper() or "EGL" in r[0].upper()), None)
            band_summary = f"[{doc_name} | Page {pno} | Profile Data Band] Chainages: {ch_hdr[0]} to {ch_hdr[-1]} ({len(ch_hdr)} stations)."
            if frl_row:
                vals = [v for v in frl_row[1:] if v]
                if vals:
                    band_summary += f" FRL sample: {', '.join(vals[:4])}."
            if egl_row:
                vals = [v for v in egl_row[1:] if v]
                if vals:
                    band_summary += f" EGL sample: {', '.join(vals[:4])}."
            chunks.append(
                ExtractedChunk(
                    chunk_id=make_chunk_id(project_id, doc_name, f"p{pno}_band"),
                    project_id=project_id,
                    doc_name=doc_name,
                    doc_type=doc_type,
                    chunk_type="table",
                    section_path="Plan & Profile Data Band",
                    page_or_sheet=pno,
                    table_id=band_tbl.table_id,
                    chainage_tags=extract_chainages_m(" ".join(ch_hdr)),
                    text=band_summary,
                    metadata={"station_count": len(ch_hdr)},
                )
            )

        callouts = _extract_page_callouts(sh.lines)
        tcs_geom = _extract_tcs_cad_geometry(sh.lines, doc_name)
        is_tcs = tcs_geom is not None
        # Keep clean readable text lines (skip dense raw elevation tick numbers unless informative; keep TCS dimension ints)
        informative_lines = [
            l["text"].strip() for l in vis
            if len(l["text"].strip()) >= 3
            and (
                (is_tcs and re.fullmatch(r"\d{3,5}", l["text"].strip()))
                or not re.fullmatch(r"[-+]?\d{2,4}(?:\.\d+)?", l["text"].strip())
            )
        ]
        # Deduplicate preserving order
        seen_ln: set[str] = set()
        uniq_lines: list[str] = []
        for t in informative_lines:
            if t not in seen_ln:
                seen_ln.add(t)
                uniq_lines.append(t)

        body = f"[{doc_name} | Page {pno} | CAD Sheet]\n"
        if tcs_geom:
            body += (
                f"TCS Geometry ({tcs_geom['tcs_id']}): PROW={tcs_geom.get('prow_m')}m, "
                f"Carriageway={tcs_geom.get('carriageway_width_m')}m, "
                f"PavedShoulder={tcs_geom.get('paved_shoulder_m')}m, "
                f"EarthenShoulder={tcs_geom.get('earthen_shoulder_m')}m, "
                f"Median={tcs_geom.get('median_width_m')}m\n"
            )
        if callouts:
            body += "Structures / Callouts:\n- " + "\n- ".join(callouts[:15]) + "\n"
        body += "Key Sheet Text:\n" + " | ".join(uniq_lines[:55])
        body = body[:2000]

        meta: dict[str, Any] = {"callout_count": len(callouts), "callouts": callouts[:20]}
        if tcs_geom:
            meta["tcs_cad_geometry"] = tcs_geom

        chunks.append(
            ExtractedChunk(
                chunk_id=make_chunk_id(project_id, doc_name, f"p{pno}_cad"),
                project_id=project_id,
                doc_name=doc_name,
                doc_type=doc_type,
                chunk_type="drawing_summary",
                section_path=f"CAD Sheet p.{pno}",
                page_or_sheet=pno,
                chainage_tags=extract_chainages_m(body),
                text=body,
                metadata=meta,
            )
        )

    return DocumentExtractionResult(
        project_id=project_id,
        doc_name=doc_name,
        doc_type=doc_type,
        source_file=str(path),
        extractor_used="gadpdf_vector_cad",
        total_pages_or_sheets=total_pages,
        tables=tables,
        chunks=chunks,
        image_flags=[{"cad_pages_parsed": meta_pages, "page_range": [start_p, end_p]}],
    )
