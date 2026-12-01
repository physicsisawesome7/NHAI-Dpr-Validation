#!/usr/bin/env python3
"""Score proposed sections against reviewed (gold) sections.

    python3 evaluate.py GOLD_DIR PROPOSED_DIR [--iou 0.5] [--json out.json]

GOLD_DIR/<sheet>/sections.json and PROPOSED_DIR/<sheet>.json (or <sheet>/sections.json).
Metrics per sheet and overall:
  precision / recall / F1   one-to-one matching at IoU >= --iou
  class_acc                 share of matched pairs with the same class
  mergeable_recall          gold sections reproducible by merging proposals that lie
                            inside them (what a reviewer does with apply_edits "from")
  mean_iou                  over matched pairs
"""
import argparse, glob, json, os, sys
import numpy as np
from scipy.optimize import linear_sum_assignment


def area(b): return max(0, b[2] - b[0]) * max(0, b[3] - b[1])
def inter(a, b): return area([max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3])])
def iou(a, b):
    i = inter(a, b); u = area(a) + area(b) - i
    return i / u if u else 0.0


def score(gold, prop, thr):
    G = [s for s in gold if s["cls"] != "sheet_mark"]; P = [s for s in prop if s["cls"] != "sheet_mark"]
    M = np.array([[iou(g["bbox"], p["bbox"]) for p in P] for g in G]) if G and P else np.zeros((len(G), len(P)))
    r, c = linear_sum_assignment(-M) if M.size else ([], [])
    pairs = [(i, j) for i, j in zip(r, c) if M[i, j] >= thr]
    tp = len(pairs)
    mergeable = 0
    for g in G:
        inside = [p["bbox"] for p in P if area(p["bbox"]) and inter(g["bbox"], p["bbox"]) >= 0.6 * area(p["bbox"])]
        if inside:
            u = [min(b[0] for b in inside), min(b[1] for b in inside), max(b[2] for b in inside), max(b[3] for b in inside)]
            if iou(u, g["bbox"]) >= thr: mergeable += 1
    return dict(gold=len(G), proposed=len(P), tp=tp,
                precision=tp / len(P) if P else 0, recall=tp / len(G) if G else 0,
                class_acc=sum(G[i]["cls"] == P[j]["cls"] for i, j in pairs) / tp if tp else 0,
                mergeable_recall=mergeable / len(G) if G else 0,
                mean_iou=float(np.mean([M[i, j] for i, j in pairs])) if pairs else 0)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument("gold"); ap.add_argument("proposed")
    ap.add_argument("--iou", type=float, default=0.5); ap.add_argument("--json")
    a = ap.parse_args()
    rows = {}
    for gd in sorted(glob.glob(os.path.join(a.gold, "*", "sections.json"))):
        sid = os.path.basename(os.path.dirname(gd))
        pf = next((p for p in (os.path.join(a.proposed, sid + ".json"), os.path.join(a.proposed, sid, "sections.json")) if os.path.exists(p)), None)
        if not pf: continue
        rows[sid] = score(json.load(open(gd))["sections"], json.load(open(pf))["sections"], a.iou)
    if not rows: sys.exit("no sheets matched")
    tot = {k: sum(r[k] for r in rows.values()) for k in ("gold", "proposed", "tp")}
    P, R = tot["tp"] / tot["proposed"], tot["tp"] / tot["gold"]
    overall = dict(tot, precision=P, recall=R, f1=2 * P * R / (P + R) if P + R else 0,
                   class_acc=float(np.mean([r["class_acc"] for r in rows.values()])),
                   mergeable_recall=sum(r["mergeable_recall"] * r["gold"] for r in rows.values()) / tot["gold"],
                   mean_iou=float(np.mean([r["mean_iou"] for r in rows.values()])))
    print(f"{'sheet':10} {'gold':>4} {'prop':>4} {'P':>5} {'R':>5} {'cls':>5} {'merge':>5} {'IoU':>5}")
    for s, r in rows.items():
        print(f"{s:10} {r['gold']:4} {r['proposed']:4} {r['precision']:5.2f} {r['recall']:5.2f} {r['class_acc']:5.2f} {r['mergeable_recall']:5.2f} {r['mean_iou']:5.2f}")
    print(f"{'ALL':10} {tot['gold']:4} {tot['proposed']:4} {P:5.2f} {R:5.2f} {overall['class_acc']:5.2f} {overall['mergeable_recall']:5.2f} {overall['mean_iou']:5.2f}   F1 {overall['f1']:.2f}")
    if a.json: json.dump(dict(per_sheet=rows, overall=overall, iou=a.iou), open(a.json, "w"), indent=1)


if __name__ == "__main__":
    main()
