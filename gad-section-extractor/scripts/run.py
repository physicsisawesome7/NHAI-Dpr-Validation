#!/usr/bin/env python3
"""Run CAD section extraction and review tile rendering on one or more PDF pages.

Single page:
    python3 run.py SHEET.pdf OUT_DIR [--page 1] [--tile 1700] [--review-scale 1.0]

Multiple pages:
    python3 run.py BOOKLET.pdf OUT_DIR --pages 1-5
    python3 run.py BOOKLET.pdf OUT_DIR --all-pages
"""
import argparse
import json
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import gadpdf


def summarize(out_dir):
    d = json.load(open(os.path.join(out_dir, "sections.json"), encoding="utf-8"))
    lines = {}
    for l in open(os.path.join(out_dir, "text_lines.jsonl"), encoding="utf-8"):
        x = json.loads(l)
        if not x["hidden"] and x.get("section"):
            lines.setdefault(x["section"], []).append(x)
    out = [
        f"# Proposed sections: {d['sheet_id']} (page {d['page']})",
        "",
        f"Page {d['page_size_pt'][0]:.0f} x {d['page_size_pt'][1]:.0f} pt (rotation {d['page_rotation']}). Boxes are [x0, y0, x1, y1] in PDF points, origin top-left.",
        f"Visible text lines outside every section: {len(d['unassigned_text'])}. Reviewer remarks on the sheet: {d['reviewer_remark_count']}.",
        "",
        "| id | class | confidence | stage | box | inside | title | text inside (first lines) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for s in d["sections"]:
        ls = sorted(lines.get(s["id"], []), key=lambda l: (-l["size"], l["bbox"][1]))[:4]
        snippet = " / ".join(l["text"][:40] for l in ls).replace("|", "/")
        out.append(
            f"| {s['id']} | {s['cls']} | {s['confidence']} | {s.get('stage') or ''} | {[round(v) for v in s['bbox']]} | {s.get('inside') or ''} | {(s.get('title') or '').replace('|', '/')} | {snippet} |"
        )
    open(os.path.join(out_dir, "sections.md"), "w", encoding="utf-8").write("\n".join(out) + "\n")


def _parse_pages(spec: str, total: int) -> list[int]:
    pages: list[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            s, e = part.split("-", 1)
            lo = max(0, int(s))
            hi = min(total - 1, int(e))
            pages.extend(range(lo, hi + 1))
        else:
            p = int(part)
            if 0 <= p < total:
                pages.append(p)
    return sorted(set(pages))


def _run_one(py: str, pdf: str, out_dir: str, page_no: int, scale: str, tile: str, review_scale: str, no_tiles: bool) -> None:
    os.makedirs(out_dir, exist_ok=True)
    subprocess.run(
        [py, os.path.join(HERE, "extract_sections.py"), pdf, out_dir, "--page", str(page_no), "--scale", scale],
        check=True,
    )
    if not no_tiles:
        subprocess.run(
            [py, os.path.join(HERE, "render_review.py"), pdf, os.path.join(out_dir, "sections.json"), out_dir,
             "--page", str(page_no), "--tile", tile, "--scale", review_scale],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    summarize(out_dir)
    print(f"done [p.{page_no}]: {out_dir}/sections.json, sections.md, overlay.png" + ("" if no_tiles else ", tiles/"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("out_dir")
    ap.add_argument("--page", type=int, default=0, help="0-based single page index (default: 0)")
    ap.add_argument("--pages", default=None, help="Page list/range e.g. '1-5,8'")
    ap.add_argument("--all-pages", action="store_true", help="Extract every page into OUT_DIR/p###/")
    ap.add_argument("--scale", default="2.0")
    ap.add_argument("--tile", default="1700")
    ap.add_argument("--review-scale", default="1.0")
    ap.add_argument("--no-tiles", action="store_true")
    a = ap.parse_args()
    py = sys.executable

    total = gadpdf.page_count(a.pdf)
    if a.all_pages:
        targets = list(range(total))
    elif a.pages:
        targets = _parse_pages(a.pages, total)
    else:
        _run_one(py, a.pdf, a.out_dir, a.page, a.scale, a.tile, a.review_scale, a.no_tiles)
        return

    for p in targets:
        _run_one(py, a.pdf, os.path.join(a.out_dir, f"p{p:03d}"), p, a.scale, a.tile, a.review_scale, a.no_tiles)


if __name__ == "__main__":
    main()
