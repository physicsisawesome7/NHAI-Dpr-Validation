#!/usr/bin/env python3
"""Propose the sections (views, tables, notes, certificates, title block ...) of a
CAD-exported railway GAD/TAD PDF, with bounding boxes, titles and classes.

    python3 extract_sections.py SHEET.pdf OUT_DIR [--page 0] [--scale 2.0]

Writes to OUT_DIR:
  sections.json   proposed sections (schema in references/schema.md)
  remarks.json    reviewer markup found on the sheet (comments, circles, highlights)
  text_lines.jsonl every drawing text line with its box and assigned section
  page.png        clean sheet render (no reviewer markup) at --scale px/pt
  overlay.png     half-scale check image with numbered section boxes
  crops/S##.png   one crop per section at --scale

Deterministic: same PDF, same output. Needs pymupdf, numpy, scipy, Pillow.
"""
import argparse, json, os, re, sys
import numpy as np
from scipy import ndimage as ndi

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gadpdf
from taxonomy import classify_title, TITLE_RE, NOT_TITLE_RE, is_stage_label

# ----------------------------------------------------------------- helpers
def area(b): return max(0.0, b[2] - b[0]) * max(0.0, b[3] - b[1])
def inter(a, b): return [max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])]
def iou(a, b):
    i = area(inter(a, b)); u = area(a) + area(b) - i
    return i / u if u else 0.0
def contains(outer, inner, tol=0.0):
    return inner[0] >= outer[0] - tol and inner[1] >= outer[1] - tol and inner[2] <= outer[2] + tol and inner[3] <= outer[3] + tol
def ctr(b): return ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
def union(bs):
    return [min(b[0] for b in bs), min(b[1] for b in bs), max(b[2] for b in bs), max(b[3] for b in bs)]


# ------------------------------------------------------------- separators
def anchored_separators(sheet, min_len, tol):
    """Long axis-aligned lines whose both ends rest on another line at least
    min_len/2 long. Panel borders survive; track lines, dimension lines and
    leaders inside views end in free space or on short ticks and are dropped.
    One pass on purpose: requiring the supporting line to survive too makes a
    single missing border piece collapse the whole frame."""
    hs, vs = sheet.axis_segments(min_len)
    hsup, vsup = sheet.axis_segments(min_len / 2)
    def on_v(px, py):
        return any(abs(x - px) <= tol and a - tol <= py <= b + tol for x, a, b in vsup)
    def on_h(px, py):
        return any(abs(y - py) <= tol and a - tol <= px <= b + tol for y, a, b in hsup)
    keep = [dict(o="h", c=y, a=x0, b=x1) for y, x0, x1 in hs if on_v(x0, y) and on_v(x1, y)]
    keep += [dict(o="v", c=x, a=y0, b=y1) for x, y0, y1 in vs if on_h(x, y0) and on_h(x, y1)]
    return keep


# ----------------------------------------------------------------- titles
def underlined(l, hsegs):
    x0, y0, x1, y1 = l["bbox"]; h = y1 - y0
    for y, a, b in hsegs:
        if y1 - 0.15 * h <= y <= y1 + 0.7 * h and a <= x0 + 0.25 * (x1 - x0) and b >= x1 - 0.25 * (x1 - x0):
            return True
    return False


def paragraph_neighbours(l, horiz):
    """Lines directly above/below with overlapping x and similar size: l is part of a paragraph."""
    x0, y0, x1, y1 = l["bbox"]; h = y1 - y0; out = []
    for o in horiz:
        if o is l: continue
        a = o["bbox"]
        ov = min(x1, a[2]) - max(x0, a[0])
        if ov < 0.3 * min(x1 - x0, a[2] - a[0]): continue
        gap = max(a[1] - y1, y0 - a[3])
        if -0.3 * h <= gap <= 0.9 * h and abs(o["size"] - l["size"]) <= 0.15 * l["size"]:
            out.append(o)
    return out


def find_titles(sh, hsegs):
    med = sh.median_size
    horiz = [l for l in sh.lines if not l["hidden"] and not l["vertical"]]
    out = []
    for l in sh.lines:
        if l["hidden"]: continue
        t = re.sub(r"\s+", " ", l["text"]).strip(" :-.")
        if len(t) < 3 or len(t) > 90: continue
        stage = is_stage_label(t)
        if not stage and (NOT_TITLE_RE.search(t) or not TITLE_RE.search(t)): continue
        ul = bool(l.get("underlined_hint")) or (not l["vertical"] and underlined(l, hsegs))
        nb = [] if l["vertical"] else paragraph_neighbours(l, horiz)
        bigger = l["size"] >= 1.2 * max([o["size"] for o in nb] or [med])
        header = l["text"].rstrip().endswith(":") and len(t.split()) <= 6
        if nb and not (ul or bigger or header or (l["bold"] and not any(o["bold"] for o in nb))):
            continue                                   # a sentence inside a notes paragraph, not a title
        big = l["size"] >= 1.3 * med
        if not stage and not (ul or big or header or l["bold"]):
            continue                                   # a label inside a view ("SUMP", "Crane A"), not a section title
        upper = sum(c.isupper() for c in t) >= 0.6 * max(1, sum(c.isalpha() for c in t))
        score = (2 if ul else 0) + (2 if big else 0) + (1 if l["bold"] else 0) + (1 if upper else 0) + (1 if len(t) <= 45 else 0) + (1 if not nb else 0)
        if stage:
            out.append(dict(line=l, text=t, score=score, kind="stage", cls=None)); continue
        if score >= 3:
            out.append(dict(line=l, text=t, score=score, kind="title", cls=classify_title(t), underlined=ul))
    return out


def group_titles(ts):
    """Titles stacked or side by side within ~2 line heights form one title group."""
    groups = []
    for t in sorted(ts, key=lambda t: (t["line"]["bbox"][1], t["line"]["bbox"][0])):
        b = t["line"]["bbox"]; h = b[3] - b[1]
        for g in groups:
            u = g["bbox"]
            if b[1] - u[3] <= 1.2 * h and min(b[2], u[2]) - max(b[0], u[0]) > -2.5 * h and abs(b[1] - u[1]) < 3.5 * h:
                g["items"].append(t); g["bbox"] = union([u, b]); break
        else:
            groups.append(dict(items=[t], bbox=list(b)))
    for g in groups:
        g["items"].sort(key=lambda t: (round(t["line"]["bbox"][1] / 4), t["line"]["bbox"][0]))
        g["text"] = " / ".join(t["text"] for t in g["items"])
        g["cls"] = classify_title(g["text"])
        g["score"] = max(t["score"] for t in g["items"])
        g["vertical"] = all(t["line"]["vertical"] for t in g["items"])
    return groups


SCALE_LINE_RE = re.compile(r"^\(?\s*(SCALE\b.*|N\.?T\.?S\.?|NOT\s+TO\s+SCALE)\s*\)?$", re.I)
_SCALE_LINES = []


def placement(content, sc, gb, x_lo, x_hi):
    """Is the title under its view (ink above) or over its content (ink below)?
    A 'SCALE ...' line right under a title is the drafting convention for a caption
    placed below its view, so that wins over the ink test."""
    h = gb[3] - gb[1]; band = 5 * h
    for l in _SCALE_LINES:
        b = l["bbox"]
        if 0 <= b[1] - gb[3] <= 1.5 * h and b[0] < gb[2] and b[2] > gb[0]:
            return "below_view"
    c0, c1 = int(x_lo * sc), int(x_hi * sc) + 1
    above = content[max(0, int((gb[1] - band) * sc)):int((gb[1] - 0.3 * h) * sc), c0:c1].sum()
    below = content[int((gb[3] + 0.3 * h) * sc):int((gb[3] + band) * sc), c0:c1].sum()
    if above > 2 * below: return "below_view"
    if below > 2 * above: return "above_content"
    return "unknown"


# ------------------------------------------------------------------- main
def extract(pdf, out_dir, page_no=0, scale=2.0):
    sh = gadpdf.Sheet(pdf, page_no)
    W, H = sh.W, sh.H
    mind = min(W, H); med = sh.median_size
    sc = min(1 / 3, 4200 / max(W, H))                    # raster resolution, px per pt
    tol = max(3.0, 0.0015 * mind)
    seps = anchored_separators(sh, max(0.09 * mind, 150), tol)
    hsegs, _ = sh.axis_segments(8)

    pix = sh.render(sc, annots=False)
    img = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3)
    ink = img.min(axis=2) < 215
    R, C = ink.shape
    sepm = np.zeros_like(ink)
    for s in seps:
        if s["o"] == "h":
            r = int(round(s["c"] * sc)); sepm[max(0, r - 1):r + 2, int(s["a"] * sc):int(s["b"] * sc) + 1] = True
        else:
            c = int(round(s["c"] * sc)); sepm[int(s["a"] * sc):int(s["b"] * sc) + 1, max(0, c - 1):c + 2] = True
    vis = [l for l in sh.lines if not l["hidden"]]
    content = ink & ~ndi.binary_dilation(sepm, iterations=1)
    for l in vis:                                      # text boxes count as ink (thin fonts raster faintly)
        x0, y0, x1, y1 = [int(v * sc) for v in l["bbox"]]
        content[max(0, y0):y1 + 1, max(0, x0):x1 + 1] = True

    # ---- panels: cells enclosed by separators; cells touching the image edge are outside the border
    cells, n = ndi.label(~sepm)
    edge = set(np.unique(np.concatenate([cells[0], cells[-1], cells[:, 0], cells[:, -1]]))) if len(seps) > 4 else set()
    objs = ndi.find_objects(cells)
    thin = 0.035 * mind
    small_mask = np.zeros_like(sepm)
    for i, sl in enumerate(objs, 1):
        if sl is None or i in edge: continue
        hgt, wid = (sl[0].stop - sl[0].start) / sc, (sl[1].stop - sl[1].start) / sc
        if hgt < thin and 20 <= wid <= 0.88 * W and sl[0].start / sc > 0.04 * H and sl[0].stop / sc < 0.94 * H:
            small_mask[sl] |= cells[sl] == i           # horizontal table / profile-band rows
        elif wid < thin and 20 <= hgt <= 0.45 * H:
            small_mask[sl] |= cells[sl] == i           # vertical ruled table columns
    # neighbouring table cells become one grid block: dilating by a few pixels bridges the ruling
    # line between two cells but does not travel along longer separators
    bridged = ndi.binary_dilation(small_mask, iterations=3)
    grid_lab, ng = ndi.label(bridged)
    nxt = n + 1
    for j, sl in enumerate(ndi.find_objects(grid_lab), 1):
        if sl is None: continue
        cells[sl][(grid_lab[sl] == j) & (small_mask[sl] | sepm[sl])] = nxt; nxt += 1
    panels = []
    for i, sl in enumerate(ndi.find_objects(cells), 1):
        if sl is None or i in edge: continue
        hgt, wid = (sl[0].stop - sl[0].start) / sc, (sl[1].stop - sl[1].start) / sc
        if hgt < 25 or wid < 25: continue
        pm = cells[sl] == i
        if not (content[sl] & pm).any(): continue
        panels.append((i, sl))
    if not panels:
        cells = np.ones_like(cells); panels = [(1, (slice(0, R), slice(0, C)))]

    _SCALE_LINES[:] = [l for l in vis if SCALE_LINE_RE.match(l["text"].strip())]
    titles = find_titles(sh, hsegs)
    tgroups = group_titles([t for t in titles if t["kind"] == "title"])

    def lines_in(b, tol=2):
        return [l for l in vis if contains(b, l["bbox"], tol)]

    def tight(b):
        x0, y0, x1, y1 = [int(v * sc) for v in b]
        sub = content[max(0, y0):y1 + 1, max(0, x0):x1 + 1]
        if not sub.any(): return None
        ys, xs = np.nonzero(sub)
        return [round(max(0, x0) / sc + xs.min() / sc, 1), round(max(0, y0) / sc + ys.min() / sc, 1),
                round(max(0, x0) / sc + (xs.max() + 1) / sc, 1), round(max(0, y0) / sc + (ys.max() + 1) / sc, 1)]

    gap_pt = max(14.0, 2.4 * med)
    k = max(1, int(round(gap_pt * sc / 2)))
    grown = ndi.binary_dilation(content, structure=np.ones((3, 3), bool), iterations=k)
    small_panel = 0.04 * W * H
    regions = []
    for pid, sl in panels:
        pm = cells[sl] == pid
        pb = [round(sl[1].start / sc, 1), round(sl[0].start / sc, 1), round(sl[1].stop / sc, 1), round(sl[0].stop / sc, 1)]
        if area(pb) <= small_panel:                     # a framed table, certificate, title block ...: keep whole
            tb = tight(pb)
            if tb and (lines_in(tb) or area(tb) > (6 * med) ** 2):
                regions.append(dict(bbox=tb, panel=pid, panel_bbox=pb, source="panel"))
            continue
        lab, m = ndi.label(grown[sl] & pm)
        for j, bsl in enumerate(ndi.find_objects(lab), 1):
            if bsl is None: continue
            sub = (lab[bsl] == j) & content[sl][bsl]
            if sub.sum() < 4: continue
            ys, xs = np.nonzero(sub)
            b = [round((sl[1].start + bsl[1].start + xs.min()) / sc, 1), round((sl[0].start + bsl[0].start + ys.min()) / sc, 1),
                 round((sl[1].start + bsl[1].start + xs.max() + 1) / sc, 1), round((sl[0].start + bsl[0].start + ys.max() + 1) / sc, 1)]
            if area(b) < (6 * med) ** 2 and not lines_in(b): continue
            regions.append(dict(bbox=b, panel=pid, panel_bbox=pb, source="blob"))

    # ---- merge small fragments into the nearest bigger region of the same panel
    def gapd(a, b):
        dx = max(0, max(a[0], b[0]) - min(a[2], b[2])); dy = max(0, max(a[1], b[1]) - min(a[3], b[3]))
        return (dx * dx + dy * dy) ** 0.5
    SCALE_RE = re.compile(r"^\(?\s*(SCALE\b.*|N\.?T\.?S\.?|NOT\s+TO\s+SCALE)\s*\)?$", re.I)
    def is_title_only(g):
        ls = lines_in(g["bbox"])
        return ls and any(any(t["line"] is l for t in titles) for l in ls) and \
            all(any(t["line"] is l for t in titles) or SCALE_RE.match(l["text"].strip()) for l in ls)
    regions.sort(key=lambda g: -area(g["bbox"]))
    big = [g for g in regions if area(g["bbox"]) >= (14 * med) ** 2 and not is_title_only(g)]
    rest = [g for g in regions if g not in big]
    for s in rest:
        cand = [g for g in big if g["panel"] == s["panel"]]
        reach = 3 * gap_pt
        if is_title_only(s):                            # a view title separated from its drawing by whitespace
            reach = 12 * med
            tb = s["bbox"]
            pl = placement(content, sc, tb, tb[0], tb[2])
            if pl == "below_view": cand = [g for g in cand if g["bbox"][1] < tb[1]] or cand
            if pl == "above_content": cand = [g for g in cand if g["bbox"][3] > tb[3]] or cand
            cand = [g for g in cand if min(g["bbox"][2], tb[2]) - max(g["bbox"][0], tb[0]) > 0] or cand
        best = min(cand, key=lambda g: gapd(s["bbox"], g["bbox"])) if cand else None
        if best is not None and gapd(s["bbox"], best["bbox"]) <= reach:
            best["bbox"] = union([best["bbox"], s["bbox"]])
        else:
            big.append(s)
    regions = big

    # ---- cut regions at their view titles: a view title closes the view above it,
    #      a header opens the content below it
    out = []
    for g in regions:
        b = g["bbox"]
        if looks_like_title_block(lines_in(b)):
            g["force_cls"] = "title_block"; out.append(g); continue
        gs = [t for t in tgroups if not t["vertical"] and contains(b, t["bbox"], 2)]
        cuts = set()
        for t in gs:
            tb = t["bbox"]; h = tb[3] - tb[1]
            pl = placement(content, sc, tb, max(b[0], tb[0] - 0.5 * (tb[2] - tb[0])), min(b[2], tb[2] + 0.5 * (tb[2] - tb[0])))
            t["placement"] = pl
            if pl == "below_view" and b[3] - tb[3] > 4 * h:
                cuts.add(round(tb[3] + 0.4 * h, 1))
            elif pl == "above_content" and tb[1] - b[1] > 4 * h:
                cuts.add(round(tb[1] - 0.4 * h, 1))
        top = b[1]
        for c in sorted(cuts) + [b[3]]:
            piece = [b[0], top, b[2], c]; top = c
            tb2 = tight(piece)
            if not tb2: continue
            if area(tb2) < (6 * med) ** 2 and not lines_in(tb2): continue
            out.append(dict(g, bbox=tb2, source=g["source"] + ("+cut" if cuts else "")))
    regions = out

    # ---- a title strip left on its own by the cuts goes back to its view
    keep = []
    for g in sorted(regions, key=lambda g: -area(g["bbox"])):
        ls = lines_in(g["bbox"])
        if ls and len(ls) <= 4 and any(any(t["line"] is l for t in titles) for l in ls) and \
           all(any(t["line"] is l for t in titles) or SCALE_LINE_RE.match(l["text"].strip()) for l in ls):
            tb = union([l["bbox"] for l in ls]); h = tb[3] - tb[1]
            pl = placement(content, sc, tb, tb[0], tb[2])
            cand = [o for o in keep if o["panel"] == g["panel"] and min(o["bbox"][2], tb[2]) - max(o["bbox"][0], tb[0]) > 0]
            if pl == "below_view": cand = [o for o in cand if o["bbox"][3] <= tb[1] + h]
            elif pl == "above_content": cand = [o for o in cand if o["bbox"][1] >= tb[3] - h]
            cand = [o for o in cand if gapd(tb, o["bbox"]) <= 12 * med]
            if cand:
                o = min(cand, key=lambda o: gapd(tb, o["bbox"])); o["bbox"] = union([o["bbox"], tb]); continue
        keep.append(g)
    regions = keep

    # ---- framed boxes holding a titled section inside a bigger region become regions too
    for r in sh.rects:
        w, h = r[2] - r[0], r[3] - r[1]
        if w > 0.5 * W or h > 0.6 * H or w < 8 * med or h < 6 * med: continue
        f = [round(v, 1) for v in r]
        if any(iou(f, g["bbox"]) > 0.75 for g in regions): continue
        holders = [g for g in regions if contains(g["bbox"], f, 3) and area(g["bbox"]) > 1.3 * area(f)]
        if holders and any(contains(f, t["bbox"], 2) for t in tgroups) and len(lines_in(f)) >= 2:
            regions.append(dict(bbox=f, panel=holders[0]["panel"], panel_bbox=holders[0]["panel_bbox"], source="frame"))

    # ---- the title block: anchored on the railway's name in the lower right of the sheet; the
    #      pieces of its column from there down are one section, up to a signature/certificate block
    regions = merge_title_block(sh, regions, vis, lines_in, tight, W, H, med)

    # ---- titles and classes
    for g in regions:
        b = g["bbox"]
        inside = [t for t in tgroups if contains(b, t["bbox"], 3)
                  and not any(o is not g and area(o["bbox"]) < area(b) and contains(o["bbox"], t["bbox"], 3) for o in regions)]
        ls = lines_in(b)
        g["text_ids"] = [l["id"] for l in ls]
        if g.get("force_cls"):
            g["title"] = None; g["title_bbox"] = None; g["cls"] = g["force_cls"]; g["confidence"] = "medium"
            g["why"] = ("designation rows in a column of the title block's frame" if g["cls"] == "signature_block"
                        else "railway + division + scale/drawing-number words")
        else:
            near = [t for t in tgroups if t["vertical"] and not any(contains(o["bbox"], t["bbox"], 3) for o in regions)
                    and t["bbox"][1] < b[3] and t["bbox"][3] > b[1] and min(abs(t["bbox"][0] - b[2]), abs(b[0] - t["bbox"][2])) < 6 * med]
            if not inside and near:
                inside = near
        if g.get("force_cls"):
            pass
        elif inside:
            best = max(inside, key=lambda t: (not t["vertical"], t["score"], max(i["line"]["size"] for i in t["items"])))
            g["title"] = best["text"]; g["title_bbox"] = best["bbox"]; g["cls"] = best["cls"]
            g["confidence"] = "high" if best["score"] >= 5 else "medium"
            g["why"] = f"title '{best['text'][:60]}' (score {best['score']}, {best.get('placement', 'n/a')})"
            if len(inside) > 1:
                g["other_titles"] = [t["text"] for t in inside if t is not best][:6]
            cues = content_cues(ls)
            for c in ("certificate", "bore_log"):
                if c in cues and g["cls"] in ("view_detail", "table", "caption") and area(b) < 0.03 * W * H:
                    g["why"] += f"; overridden by {cues[c]}"; g["cls"] = c
            if g["cls"] == "view_detail" and cues["_numeric"] > 0.5 and len(ls) >= 12:
                g["cls"] = "table"; g["why"] += "; mostly numbers -> table"
        else:
            g["title"] = None; g["title_bbox"] = None
            g["cls"], g["confidence"], g["why"] = classify_content(sh, b, ls, hsegs)

    stages = [t for t in titles if t["kind"] == "stage"]
    for g in regions:
        b = g["bbox"]; cands = []
        for t in stages:
            tb = t["line"]["bbox"]
            if tb[1] <= b[1] + 0.3 * (b[3] - b[1]) and tb[0] < b[2] + 0.2 * (b[2] - b[0]) and tb[2] > b[0] - 0.2 * (b[2] - b[0]):
                cands.append((abs(b[1] - tb[3]), t))
        g["stage"] = min(cands, key=lambda c: c[0])[1]["text"] if cands else None

    regions = tidy(sh, regions, titles, lines_in, content, sc, W, H, med)

    seen = []; final = []
    for g in sorted(regions, key=lambda g: (round(g["bbox"][0] / (0.15 * W)), g["bbox"][1])):
        if any(iou(g["bbox"], s) > 0.9 for s in seen): continue
        seen.append(g["bbox"]); final.append(g)
    for i, g in enumerate(final):
        g["id"] = f"S{i + 1:02d}"
    for g in final:
        r = g.pop("inside_ref", None)
        g["inside"] = r["id"] if r is not None and any(r is x for x in final) else None
        g.pop("_key", None)
    write_outputs(sh, final, titles, seps, out_dir, scale, pdf)
    return final


def tidy(sh, regions, titles, lines_in, content, sc, W, H, med):
    """Three rules every proposal must meet (the reviewer enforces them too, see references/review.md):
    1. a section drawn inside its own frame takes the frame as its box;
    2. sections do not nest: an untitled piece inside a bigger section is part of it, and any other
       nesting is flagged in `inside` for the reviewer;
    3. a box holding only a heading is not a section: it joins the drawing it names, or is dropped."""
    title_lines = {id(t["line"]) for t in titles}
    def heading_only(g):
        ls = lines_in(g["bbox"])
        return bool(ls) and len(ls) <= 4 and all(id(l) in title_lines or SCALE_LINE_RE.match(l["text"].strip()) for l in ls) \
            and g["cls"] not in ("title_block", "sheet_mark")
    def gapd(a, b):
        dx = max(0, max(a[0], b[0]) - min(a[2], b[2])); dy = max(0, max(a[1], b[1]) - min(a[3], b[3]))
        return (dx * dx + dy * dy) ** 0.5

    # 3. headings on their own
    keep = []
    for g in sorted(regions, key=lambda g: -area(g["bbox"])):
        if not heading_only(g):
            keep.append(g); continue
        tb = g["bbox"]; h = tb[3] - tb[1]
        pl = placement(content, sc, tb, tb[0], tb[2])
        cand = [o for o in keep if min(o["bbox"][2], tb[2]) - max(o["bbox"][0], tb[0]) > 0 and gapd(tb, o["bbox"]) <= 15 * med
                and not heading_only(o) and o["cls"] not in ("title_block", "signature_block")]
        if pl == "below_view": cand = [o for o in cand if o["bbox"][1] < tb[1]] or cand
        elif pl == "above_content": cand = [o for o in cand if o["bbox"][3] > tb[3]] or cand
        if cand:
            o = min(cand, key=lambda o: gapd(tb, o["bbox"]))
            o["bbox"] = union([o["bbox"], tb])
            if not o.get("title") or o["cls"] in ("view_detail", "caption"):
                o["title"] = g.get("title") or " / ".join(l["text"] for l in lines_in(tb))
                o["title_bbox"] = tb
                o["cls"] = classify_title(o["title"]) if g["cls"] == "caption" else g["cls"]
                o["why"] = (o.get("why") or "") + "; took the heading below/above it"
        # with no drawing next to it, a lone heading is dropped
    regions = keep

    # 1. frames: the smallest drawn rectangle or ruled panel around a section, if the section fills
    #    most of it and nothing else is inside it
    frames = [list(r) for r in sh.rects] + [g["panel_bbox"] for g in regions if g.get("panel_bbox")]
    for g in regions:
        b = g["bbox"]; tol = max(2.0, 0.3 * med)
        fs = [f for f in frames if contains(f, b, tol) and area(f) <= 2.5 * area(b) and area(f) < 0.5 * W * H
              and not any(o is not g and contains(f, ctr(o["bbox"]) * 2, 0) for o in regions)]
        if fs:
            f = min(fs, key=area)
            if f != b:
                g["bbox"] = [round(v, 1) for v in f]; g["source"] = g.get("source", "") + "+frame"

    # 2. nesting
    regions.sort(key=lambda g: -area(g["bbox"]))
    out = []
    for g in regions:
        outer = [o for o in out if contains(o["bbox"], g["bbox"], max(3.0, 0.3 * med))]
        if outer:
            o = min(outer, key=lambda o: area(o["bbox"]))
            if g["cls"] == "signature_block" and o["cls"] == "title_block":
                pass                                   # the signature column inside the title block's frame (SBC sheets)
            elif not g.get("title") or g.get("confidence") == "low" or g["cls"] == "caption":
                continue                               # an untitled piece of the section around it
            g["inside"] = o.get("_key")
        g["_key"] = id(g)
        out.append(g)
    ids = {g["_key"]: g for g in out}
    for g in out:
        if g.get("inside") is not None:
            g["inside_ref"] = ids[g["inside"]]
        g.pop("inside", None)
    return out


# Highway authority / client / railway name anchors in the title block
ZONE_RE = re.compile(
    r"(NATIONAL\s+HIGHWAYS?\s+AUTHORITY\s+OF\s+INDIA|\bNHAI\b|\bMORT&?H\b|MINISTRY\s+OF\s+ROAD\s+TRANSPORT|"
    r"((SOUTH|NORTH|EAST|WEST)(\s*-?\s*(WESTERN|EASTERN|CENTRAL|EAST|WEST|FRONTIER|COAST))?|"
    r"CENTRAL|EASTERN|WESTERN|NORTHERN|SOUTHERN|KONKAN|METRO)\s+RAILWAY)",
    re.I,
)
DIVISION_RE = re.compile(r"(?<!PWD )(?<!PWD\s)\b(PIU|PROJECT|PACKAGE|PKG|CORRIDOR|NH[-\s]*\d+[A-Z]?|DIVISION)\b(?!\s*/)", re.I)
TB_WORDS_RE = re.compile(
    r"TYPICAL\s+CROSS\s+SECTION|PLAN\s*(&|AND)\s*PROFILE|ROAD\s+FURNITURE|ARRANGE?MENT\s+DRAWING|"
    r"\bSCALE\s*[:=]?\s*(1\s*:|N\.?T\.?S|VARIOUS)|DRAWING\s+NO|DRG\.?\s*NO|SHEET\s+NO|"
    r"AUTHORITY\s+OF\s+WORK|NAME\s+OF\s+WORK|NAME\s+OF\s+PROJECT|CONSULTANT|CLIENT",
    re.I,
)
DRG_SCALE_RE = re.compile(r"(?<!TO )\bSCALE\b|DRG\.?\s*NO|DRAWING\s+NO|SHEET\s+NO", re.I)


def looks_like_title_block(ls):
    has_org = any(ZONE_RE.search(l["text"].strip()) for l in ls) or any(TB_WORDS_RE.search(l["text"]) for l in ls)
    has_meta = any(DIVISION_RE.search(l["text"]) for l in ls) or any(DRG_SCALE_RE.search(l["text"]) for l in ls)
    return has_org and has_meta and len(ls) <= 95


def title_block_anchor(vis, W, H):
    """The authority / client / project line of the title block (lower-right or bottom strip), or None."""
    c = [
        l for l in vis
        if ZONE_RE.search(l["text"].strip())
        and ((ctr(l["bbox"])[0] > 0.55 * W and ctr(l["bbox"])[1] > 0.45 * H) or ctr(l["bbox"])[1] > 0.72 * H)
    ]
    if not c:
        c = [
            l for l in vis
            if DRG_SCALE_RE.search(l["text"].strip())
            and ctr(l["bbox"])[0] > 0.65 * W and ctr(l["bbox"])[1] > 0.70 * H
        ]
    return max(c, key=lambda l: (l["size"], ctr(l["bbox"])[1])) if c else None


def merge_title_block(sh, regions, vis, lines_in, tight, W, H, med):
    """Make the title block one region. The extractor otherwise cuts it at its ruled rows into captions,
    notes and 'details', or fuses it with the certificate or signature table next to it.
    The block is the frame column holding the railway's name, from the ruled line above that name down
    to the sheet border or to the first signature table / certificate / notes below it."""
    for g in regions:
        if g.get("force_cls") == "title_block":
            g.pop("force_cls")
    a = title_block_anchor(vis, W, H)
    if a is None:
        return regions
    ab = a["bbox"]; ay = ctr(ab)[1]; tol = max(3.0, 0.5 * med)
    # ruled lines, not only anchored separators: a title block's own frame often ends on a short tick
    hs_raw, vs_raw = sh.axis_segments(max(4 * a["size"], 0.03 * min(W, H)))
    xs = sorted({round(x, 1) for x, y0, y1 in vs_raw if y0 - tol <= ay <= y1 + tol})
    lefts = [x for x in xs if x <= ab[0] + tol][::-1]
    # the block runs to the sheet's right border: the innermost long frame line right of the name
    border = [x for x, y0, y1 in vs_raw if x >= ab[2] - tol and y0 - tol <= ay <= y1 + tol and y1 - y0 >= 0.5 * H]
    right = min(border) if border else min([x for x in xs if x >= ab[2] - tol] or [ab[2]])
    li = 0
    left = lefts[0] if lefts else ab[0]
    while right - left < 0.06 * W and li + 1 < len(lefts):  # a logo or name cell, not the whole block
        li += 1; left = lefts[li]
    hs = [y for y, x0, x1 in hs_raw if ab[1] - 0.3 * H <= y <= ab[1] + tol and x0 <= left + 2 * tol and x1 >= right - 2 * tol]
    top = max(hs) if hs else ab[1] - 1.5 * a["size"]
    col = [left, top, right, H]
    below = sorted((g for g in regions if area(inter(g["bbox"], col)) >= 0.5 * area(g["bbox"]) and g["bbox"][1] > ab[3]),
                   key=lambda g: g["bbox"][1])
    bottom = max([ab[3]] + [l["bbox"][3] for l in vis if contains(col, l["bbox"], tol)])
    for g in below:
        gb = inter(g["bbox"], col)
        if gb[2] - gb[0] < 0.7 * (right - left):
            continue                                   # a signature column beside the title text, inside the block
        ls = lines_in(gb)
        txt = " ".join(l["text"] for l in ls)
        signs = sum(1 for l in ls if SIGN_RE.search(l["text"].strip()))
        if not (signs >= 3 or re.search(r"SIGNATURE|CERTIF", txt, re.I)
                or sum(1 for l in ls if re.match(r"^\(?\d{1,2}[.)]\s", l["text"])) >= 3):
            continue                                   # still the title block
        tw = [l for l in ls if TB_WORDS_RE.search(l["text"])]
        # a signature table, certificate or notes below the block; when the extractor fused the block's
        # last rows (drawing title, drawing no, scale) into it, the block ends after them
        bottom = max(l["bbox"][3] for l in tw) + 0.5 * med if tw else g["bbox"][1]
        break
    box = tight([left, top, right, bottom])
    if not box:
        return regions
    out = []
    for g in regions:
        b = g["bbox"]
        if area(inter(b, box)) <= 0:
            out.append(g); continue
        if area(b) - area(inter(b, box)) < 0.25 * area(b):
            continue                                   # inside the title block
        # straddles it: keep the largest piece outside
        pieces = [[b[0], b[1], box[0], b[3]], [box[2], b[1], b[2], b[3]], [b[0], b[1], b[2], box[1]], [b[0], box[3], b[2], b[3]]]
        piece = tight(max(pieces, key=area))
        if piece and (lines_in(piece) or area(piece) > (6 * med) ** 2):
            out.append(dict(g, bbox=piece))
    home = next((g for g in regions if contains(g["bbox"], ab, 3)), regions[0])
    out.append(dict(home, bbox=box, source="title_block", force_cls="title_block"))
    sig = signature_column(box, ab, vs_raw, vis, tol)
    if sig:
        out.append(dict(home, bbox=sig, source="signature_column", force_cls="signature_block"))
    return out


SIG_HEAD_RE = re.compile(r"^\s*(SIGNATURE\s+BLOCK|APPROVALS?|CONSULTANT|CONCESSIONAIRE|RAILWAY\s+OFFICIALS)\s*$", re.I)


def signature_column(box, ab, vs_raw, vis, tol):
    """The signature table drawn as a column inside the title block's frame (SBC sheets: designation rows
    SSE/.., ADEN/.., DRM/.., CBE/SWR left of the railway's name, often headed 'Signature block'), or None.
    The title block stays whole (its top rows - HQ drawing no., authority of work - run over the column);
    the column is proposed as its own signature_block inside it. It is the strip between the frame and the
    innermost ruled line that runs down most of the block on the far side of the railway's name."""
    h = box[3] - box[1]
    def strip_lines(s):
        return [l for l in vis if contains(s, l["bbox"], tol)]
    best = None
    for side in ("left", "right"):
        if side == "left":
            divs = [(x, y0, y1) for x, y0, y1 in vs_raw if box[0] + 4 * tol < x < ab[0] - tol]
        else:
            divs = [(x, y0, y1) for x, y0, y1 in vs_raw if ab[2] + tol < x < box[2] - 4 * tol]
        divs = [d for d in divs if min(d[2], box[3]) - max(d[1], box[1]) >= 0.5 * h]
        if not divs:
            continue
        x, y0, y1 = (max if side == "left" else min)(divs, key=lambda d: d[0])
        top, bottom = max(box[1], y0), min(box[3], y1 + tol)
        s = [box[0], top, x, bottom] if side == "left" else [x, top, box[2], bottom]
        ls = strip_lines(s)
        signs = sum(1 for l in ls if SIGN_RE.search(l["text"].strip()))
        head = any(SIG_HEAD_RE.match(l["text"]) for l in ls)
        if any(ZONE_RE.match(l["text"].strip()) or DIVISION_RE.search(l["text"]) for l in ls):
            continue                                   # the railway's name or division: title text, not signatures
        if signs >= 3 or (head and signs >= 1):
            cand = [round(v, 1) for v in s]
            if best is None or signs > best[0]:
                best = (signs, cand)
    return best[1] if best else None


CERT_RE = re.compile(r"\bCERTIF(Y|IED|ICATE)\b", re.I)
SIGN_RE = re.compile(
    r"Digitally signed|\b(DRAWN|DESIGNED|CHECKED|APPROVED|SUBMITTED)\s*(BY)?\b|"
    r"\b(TEAM\s+LEADER|HIGHWAY\s+ENGINEER|BRIDGE\s+ENGINEER|PROJECT\s+DIRECTOR|GM\s*\(?T\)?|"
    r"AUTHORITY\s+ENGINEER|INDEPENDENT\s+ENGINEER)\b|"
    r"^(SSE|JE|ADEN|AEN|AXEN|DEN|SR\.?DEN|DY\.?CE|CBE|DRM|ADRM|XEN|CE)\b|/(UBL|SBC|MYS|HQ|SWR)\)?$",
    re.I,
)
def content_cues(ls):
    """Strong evidence from the words inside a region, whatever its title says."""
    txt = " ".join(l["text"] for l in ls).upper()
    n = max(1, len(ls))
    num = sum(1 for l in ls if re.fullmatch(r"[-+]?\s*\d+([.,]\d+)?\s*(M|MM|T|KM|%)?", l["text"].strip().upper())) / n
    cues = {}
    if re.search(r"\bSBC\b|N\s*=\s*\d|N[- ]?VALUE|SOIL\s+(STRATA|DESCRIPTION)|\bLEGENDS?\b.*\bDEPTH|STRATA", txt) and re.search(r"DEPTH|BELOW|GL", txt):
        cues["bore_log"] = "soil strata words (SBC / N value / depth)"
    if re.search(r"IT IS (HEREBY )?CERTIFIED|CERTIFIED THAT", txt):
        cues["certificate"] = "certificate wording"
    if re.search(r"\bCARRIAGEWAY\b|\bMCW\b|PAVED\s+SHOULDER|EARTHEN\s+SHOULDER|\bMEDIAN\b|PRO\.?\s*ROW|EMBANKMENT\s+SLOPE", txt) and re.search(r"CAMBER|SLOPE|2\.5%|1\s*:\s*2|\bROW\b|\bTCS\b|CROSS\s+SECTION", txt):
        cues["view_cross_section"] = "highway TCS geometry words (carriageway / shoulder / median)"
    if re.search(r"CHAINAGE|DISTANCE", txt) and re.search(r"(GROUND|ROAD|DRAIN|INVERT|RD|DESIGN|FRL|OGL)\s*\.?\s*(LEVEL|LVL)?|CUTTING|DEPTH OF CUT|HEIGHT OF FILL|DATUM", txt):
        cues["view_profile"] = "chainage/level table of a profile"
    if re.search(r"CAUTION\s+INDICATOR|TERMINATION\s+INDICATOR|SPEED\s+(RESTRICTION|INDICATOR)", txt):
        cues["key_plan"] = "temporary engineering indicator words"
    elif len(re.findall(r"\bSTATION\b|\bKM\s*[:.]?\s*\d|HIGHWAY\s+BOUNDARY|RAILWAY\s+BOUNDARY|VILLAGE|\bNORTH\b|\bLATITUDE|EXG\.?\s+(LINE|ROAD)|FUTURE\s+(LINE|TRACK|EXPANSION)|EMBANKMENT|\bAREA\s*-\s*A\d|NOT\s+TO\s+SCALE", txt)) >= 4 and num < 0.4:
        cues["key_plan"] = "station / km / boundary words"
    if len(re.findall(r"C/?L\s+OF|CL\s+OF|PROPOSED\s+ROW|DESIGN\s+SPEED|\bCURVE\b|\bRADIUS\b|TANGENT|MCW", txt)) >= 2:
        cues["plan_like"] = "alignment / ROW / curve plan cues"
    elif len(re.findall(r"\b(UP|DN|DOWN)\s+(MAIN\s+)?LINE|C/?L\s+OF|CL\s+OF", txt)) >= 2 and len(re.findall(r"RAILWAY\s+BOUNDARY|SHORING|PIN\s+POCKET|SHEAR\s+KEY|SEGMENT", txt)) >= 1:
        cues["plan_like"] = "track centre lines with boundary/segments"
    cues["_numeric"] = num
    return cues


def classify_content(sh, b, ls, hsegs):
    """Class for a region without a recognised title, from what it contains."""
    txt = " ".join(l["text"] for l in ls).upper()
    n = len(ls)
    ta = sum(area(l["bbox"]) for l in ls); ra = max(1.0, area(b))
    numbered = sum(1 for l in ls if re.match(r"^\(?\d{1,2}[.)]\s", l["text"]))
    signs = sum(1 for l in ls if SIGN_RE.search(l["text"].strip()))
    cues = content_cues(ls)
    if looks_like_title_block(ls):
        return "title_block", "medium", "authority/project + scale/drawing words"
    if signs >= 4:
        return "signature_block", "medium", f"{signs} designation/signature lines"
    if "view_cross_section" in cues:
        return "view_cross_section", "medium", cues["view_cross_section"]
    small = area(b) < 0.03 * sh.W * sh.H                 # bore logs and certificates are compact; a sheet-wide view that
    for c in ("bore_log", "certificate", "view_profile", "key_plan"):   # merely mentions BH-1 / SBC is not one
        if c in cues and (small or c in ("view_profile", "key_plan")):
            return c, "medium" if c != "key_plan" else "low", cues[c]
    vertical = sum(1 for l in ls if l["vertical"]) / max(1, n)
    if re.search(r"SECTION|\bFRL\b|FOUNDING|FOUNDATION|BOX\s+(TOP|BOTTOM|BOT)|SAND\s+FILL|BASE\s+SLAB", txt) and vertical > 0.3:
        return "view_section", "low", "vertical level labels (longitudinal section)"
    if "plan_like" in cues:
        return "view_plan", "low", cues["plan_like"]
    hs = [s for s in hsegs if b[0] - 2 <= s[1] and s[2] <= b[2] + 2 and b[1] - 2 <= s[0] <= b[3] + 2]
    if n >= 6 and len(hs) >= 4 and ta / ra > 0.08 and numbered < 3:
        rows = len({round(s[0]) for s in hs})
        if rows >= 4:
            return "table", "low", f"{rows} ruled rows with text"
    if numbered >= 2 or (n >= 5 and ta / ra > 0.22):
        return "notes", "low", f"{numbered} numbered lines, text density {ta / ra:.2f}"
    if n <= 2 and ta / ra > 0.3:
        return "caption", "low", "isolated text"
    return "view_detail", "low", "drawing content without a recognised title"


def write_outputs(sh, regs, titles, seps, out_dir, scale, pdf):
    from PIL import Image, ImageDraw, ImageFont
    os.makedirs(os.path.join(out_dir, "crops"), exist_ok=True)
    W, H = sh.W, sh.H
    for g in regs:
        g["bbox_px"] = [round(v * scale) for v in g["bbox"]]
        g["bbox_norm_1000"] = [round(g["bbox"][0] / W * 1000), round(g["bbox"][1] / H * 1000),
                               round(g["bbox"][2] / W * 1000), round(g["bbox"][3] / H * 1000)]
        g["crop"] = f"crops/{g['id']}.png"
        pad = 4
        clip = [max(0, g["bbox"][0] - pad), max(0, g["bbox"][1] - pad), min(W, g["bbox"][2] + pad), min(H, g["bbox"][3] + pad)]
        sh.render(scale, clip=clip, annots=False).save(os.path.join(out_dir, g["crop"]))
    owner = {}
    for g in sorted(regs, key=lambda g: -area(g["bbox"])):  # smallest region containing the line centre wins
        b = g["bbox"]
        for l in sh.lines:
            if l["hidden"]: continue
            cx, cy = (l["bbox"][0] + l["bbox"][2]) / 2, (l["bbox"][1] + l["bbox"][3]) / 2
            if b[0] <= cx <= b[2] and b[1] <= cy <= b[3]: owner[l["id"]] = g["id"]
    keys = ["id", "cls", "title", "other_titles", "inside", "bbox", "bbox_px", "bbox_norm_1000", "title_bbox", "stage", "confidence", "why", "source", "panel_bbox", "crop"]
    doc = dict(sheet_id=gadpdf.sheet_id(pdf, sh.page_no), source_pdf=os.path.basename(pdf), page=sh.page_no, page_rotation=sh.rot,
               page_size_pt=[round(W, 1), round(H, 1)], image="page.png", image_scale=scale,
               coordinate_system="display PDF points, origin top-left, y down; pixel = point * image_scale",
               median_text_size=sh.median_size, generator="extract_sections.py (heuristic proposal, needs review)",
               sections=[{k: g.get(k) for k in keys} | {"text_line_count": sum(1 for v in owner.values() if v == g["id"])} for g in regs],
               unassigned_text=[l["id"] for l in sh.lines if not l["hidden"] and l["id"] not in owner],
               reviewer_remark_count=len(sh.remarks))
    json.dump(doc, open(os.path.join(out_dir, "sections.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    json.dump(dict(sheet_id=doc["sheet_id"], remarks=sh.remarks), open(os.path.join(out_dir, "remarks.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    with open(os.path.join(out_dir, "text_lines.jsonl"), "w", encoding="utf-8") as f:
        for l in sh.lines:
            f.write(json.dumps(dict(l, section=owner.get(l["id"])), ensure_ascii=False) + "\n")
    sh.render(scale, annots=False).save(os.path.join(out_dir, "page.png"))
    draw_overlay(sh, regs, os.path.join(out_dir, "overlay.png"), seps=seps)


COLORS = dict(view=(0, 100, 255), table=(0, 150, 70), notes=(120, 120, 120), certificate=(170, 0, 170), signature_block=(200, 120, 0),
              title_block=(220, 0, 0), key_plan=(0, 170, 200), bore_log=(120, 70, 0), other=(90, 90, 90))
def color_for(cls):
    cls = cls or "other"
    return COLORS.get("view" if cls.startswith("view") else cls, COLORS["other"])


def draw_overlay(sh, regs, path, seps=None, max_px=5000, label=lambda g: f"{g['id']} {g['cls']}"):
    from PIL import Image, ImageDraw, ImageFont
    s = min(0.5, max_px / max(sh.W, sh.H))
    im = gadpdf.to_pil(sh.render(s, annots=False)).convert("RGBA")
    ov = Image.new("RGBA", im.size, (0, 0, 0, 0)); d = ImageDraw.Draw(ov)
    try: font = ImageFont.truetype("DejaVuSans-Bold.ttf", 14)
    except Exception:
        try: font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 14)
        except Exception: font = ImageFont.load_default()
    for x in (seps or []):
        if x["o"] == "h": d.line([x["a"] * s, x["c"] * s, x["b"] * s, x["c"] * s], fill=(255, 0, 255, 90), width=1)
        else: d.line([x["c"] * s, x["a"] * s, x["c"] * s, x["b"] * s], fill=(255, 0, 255, 90), width=1)
    for g in regs:
        c = color_for(g.get("cls")); b = [v * s for v in g["bbox"]]
        d.rectangle(b, outline=c + (255,), width=3, fill=c + (22,))
        t = label(g); tw = d.textlength(t, font=font)
        d.rectangle([b[0], b[1], b[0] + tw + 6, b[1] + 17], fill=c + (235,)); d.text((b[0] + 3, b[1] + 1), t, fill=(255, 255, 255, 255), font=font)
    Image.alpha_composite(im, ov).convert("RGB").save(path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdf"); ap.add_argument("out_dir")
    ap.add_argument("--page", type=int, default=0); ap.add_argument("--scale", type=float, default=2.0)
    a = ap.parse_args()
    regs = extract(a.pdf, a.out_dir, a.page, a.scale)
    print(f"{len(regs)} sections -> {a.out_dir}/sections.json")
