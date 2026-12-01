#!/usr/bin/env python3
"""Apply a reviewer's edits to proposed sections and write the final sections.

    python3 apply_edits.py SHEET.pdf PROPOSED_sections.json EDITS.json OUT_DIR [--scale 2.0]

EDITS.json lists the sections to keep, in reading order. Anything not listed is dropped.
    {"sections": [
      {"from": ["S03"], "cls": "view_plan", "title": "PRO.PLAN", "part": "TAD"},
      {"from": ["S07", "S08"], "cls": "table", "title": "DRAIN LEVEL TABLE"},          merge
      {"from": ["S12"], "set": {"y1": 2410}},                                          move one edge
      {"bbox": [3600, 190, 4280, 615], "cls": "notes", "title": "SAFETY NOTES"}         new box
    ]}
Fields: from (proposal ids, union of their boxes) or bbox [x0,y0,x1,y1] in PDF points,
optional set {x0,y0,x1,y1}, cls (see references/taxonomy.md), title, part (GAD|TAD|COMMON),
stage, note. Missing cls/title are taken from the first proposal in from.
Writes OUT_DIR/sections.json, crops/, overlay.png, text_lines.jsonl.
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gadpdf
from taxonomy import CLASSES
from extract_sections import SIGN_RE, union, contains, area, draw_overlay


def resolve(prop, edits):
    by = {s["id"]: s for s in prop["sections"]}
    out, errs = [], []
    for i, e in enumerate(edits["sections"]):
        src = [by[x] for x in e.get("from", []) if x in by]
        missing = [x for x in e.get("from", []) if x not in by]
        if missing: errs.append(f"entry {i}: unknown proposal ids {missing}")
        if "bbox" in e: b = [float(v) for v in e["bbox"]]
        elif src: b = union([s["bbox"] for s in src])
        else: errs.append(f"entry {i}: needs 'from' or 'bbox'"); continue
        for k, v in (e.get("set") or {}).items():
            b[["x0", "y0", "x1", "y1"].index(k)] = float(v)
        cls = e.get("cls") or (src[0]["cls"] if src else None)
        if cls not in CLASSES: errs.append(f"entry {i}: class '{cls}' is not in the taxonomy")
        out.append(dict(id=f"S{len(out) + 1:02d}", cls=cls, title=e.get("title", src[0].get("title") if src else None),
                        bbox=[round(v, 1) for v in b], part=e.get("part"), stage=e.get("stage", src[0].get("stage") if src else None),
                        note=e.get("note"), from_=e.get("from", [])))
    return out, errs


def _signature_warnings(secs, vis, tol):
    """Warn if signature_block has no approval/designation rows or if a distinct signature column sits unextracted."""
    warn = []
    def signs(b):
        return [l for l in vis if contains(b, l["bbox"], tol) and SIGN_RE.search(l["text"].strip())]
    sigs = [s for s in secs if s["cls"] == "signature_block"]
    for s in sigs:
        if len(signs(s["bbox"])) < 2:
            warn.append(f"{s['id']} is called signature_block but holds < 2 approval/designation lines "
                        "(e.g. Drawn/Checked/Approved, Team Leader, PD, AE/IE, or SSE/ADEN/DRM).")
    return warn


def lint(prop, edits, secs, lines=None):
    """Review mistakes that still apply cleanly: returns a list of warnings (empty when the review
    meets the rules in references/review.md). `lines` are the sheet's text lines, if available."""
    W, H = (prop.get("page_size_pt") or [0, 0])[:2]
    warn = []
    tol = 3.0
    for a in secs:
        for b in secs:
            if a["cls"] == "title_block" and b["cls"] == "signature_block":
                continue                               # a signature column inside the title block's frame
            if a is not b and contains(a["bbox"], b["bbox"], tol) and not (contains(b["bbox"], a["bbox"], tol) and a["id"] > b["id"]):
                warn.append(f"{b['id']} ({b['cls']} '{b.get('title') or ''}') lies inside {a['id']} ({a['cls']} '{a.get('title') or ''}'): "
                            "sections cannot nest. Either it is part of the bigger section (drop it) or the bigger box is "
                            "too large (move its edges with 'set').")
    tbs = [s for s in secs if s["cls"] == "title_block"]
    if len(tbs) != 1:
        warn.append(f"{len(tbs)} title_block sections: a CAD drawing sheet normally has one "
                    "(NHAI/MoRTH/Authority, Project Title, Drawing No., Scale).")
    for s in tbs:
        cx, cy = (s["bbox"][0] + s["bbox"][2]) / 2, (s["bbox"][1] + s["bbox"][3]) / 2
        if W and H and (cy < 0.5 * H and cx < 0.55 * W):
            warn.append(f"{s['id']} is called title_block but sits in the upper-left; title blocks normally sit in the bottom strip or bottom-right corner.")
    if lines:
        vis = [l for l in lines if not l.get("hidden")]
        warn += _signature_warnings(secs, vis, tol)
        for s in secs:
            if s["cls"] in ("sheet_mark", "title_block"):
                continue
            ls = [l for l in vis if contains(s["bbox"], l["bbox"], tol)]
            if ls and len(ls) <= 3 and s["bbox"][3] - s["bbox"][1] < 3.5 * max(l["bbox"][3] - l["bbox"][1] for l in ls):
                warn.append(f"{s['id']} holds only the heading '{' / '.join(l['text'] for l in ls)[:60]}': a heading is not a section. "
                            "Merge it into the drawing, table or notes it names, or drop it.")
    es = edits.get("sections", [])
    n = len(prop.get("sections", []))
    if n >= 10 and es and all(len(e.get("from", [])) == 1 and "bbox" not in e and not e.get("set") for e in es) and len(es) >= 0.9 * n:
        warn.append(f"the edits keep {len(es)} of {n} proposals one-to-one with no merges, drops or edge moves. The extractor "
                    "over-splits on purpose, so an unchanged list means the proposals were not reviewed.")
    return warn


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf"); ap.add_argument("proposed"); ap.add_argument("edits"); ap.add_argument("out_dir")
    ap.add_argument("--page", type=int, default=None, help="0-based PDF page (defaults to page from proposed sections.json)")
    ap.add_argument("--scale", type=float, default=2.0)
    a = ap.parse_args()
    prop = json.load(open(a.proposed, encoding="utf-8"))
    edits = json.load(open(a.edits, encoding="utf-8"))
    secs, errs = resolve(prop, edits)
    for e in errs: print("ERROR", e)
    if errs: sys.exit(1)
    page_no = prop.get("page", 0) if a.page is None else a.page
    sh = gadpdf.Sheet(a.pdf, page_no)
    os.makedirs(os.path.join(a.out_dir, "crops"), exist_ok=True)
    vis = [l for l in sh.lines if not l["hidden"]]
    owner = {}
    for s in sorted(secs, key=lambda s: -area(s["bbox"])):
        for l in vis:
            c = ((l["bbox"][0] + l["bbox"][2]) / 2, (l["bbox"][1] + l["bbox"][3]) / 2)
            if s["bbox"][0] <= c[0] <= s["bbox"][2] and s["bbox"][1] <= c[1] <= s["bbox"][3]: owner[l["id"]] = s["id"]
    for s in secs:
        s["bbox_px"] = [round(v * a.scale) for v in s["bbox"]]
        s["bbox_norm_1000"] = [round(s["bbox"][0] / sh.W * 1000), round(s["bbox"][1] / sh.H * 1000), round(s["bbox"][2] / sh.W * 1000), round(s["bbox"][3] / sh.H * 1000)]
        s["crop"] = f"crops/{s['id']}.png"
        s["text_line_count"] = sum(1 for v in owner.values() if v == s["id"])
        sh.render(a.scale, clip=[max(0, s["bbox"][0] - 4), max(0, s["bbox"][1] - 4), min(sh.W, s["bbox"][2] + 4), min(sh.H, s["bbox"][3] + 4)]).save(os.path.join(a.out_dir, s["crop"]))
    doc = {k: prop[k] for k in ("sheet_id", "source_pdf", "page", "page_rotation", "page_size_pt", "coordinate_system") if k in prop}
    doc.update(image="page.png", image_scale=a.scale, generator="apply_edits.py (reviewed)", sections=secs,
               unassigned_text=[l["id"] for l in vis if l["id"] not in owner])
    json.dump(doc, open(os.path.join(a.out_dir, "sections.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    with open(os.path.join(a.out_dir, "text_lines.jsonl"), "w", encoding="utf-8") as f:
        for l in sh.lines: f.write(json.dumps(dict(l, section=owner.get(l["id"])), ensure_ascii=False) + "\n")
    if not os.path.exists(os.path.join(a.out_dir, "page.png")):
        sh.render(a.scale).save(os.path.join(a.out_dir, "page.png"))
    draw_overlay(sh, secs, os.path.join(a.out_dir, "overlay.png"), label=lambda g: f"{g['id']} {g['cls']}")
    for w in lint(prop, edits, secs, sh.lines):
        print("WARNING", w)
    print(f"{len(secs)} sections, {len(doc['unassigned_text'])} visible text lines outside every section -> {a.out_dir}/sections.json")


if __name__ == "__main__":
    main()
