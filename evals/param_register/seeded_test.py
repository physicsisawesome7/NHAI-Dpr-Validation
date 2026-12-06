"""Seeded-contradiction test for Suite 9 (recall check).

Copies a project's extracted documents to a scratch project, plants known
contradictions by editing one volume's text, rebuilds the parameter register and
reports which plants were caught, plus any other mismatch it raised.

    python -m evals.param_register.seeded_test --project NH753B-hackathon

The plants below are for the NH-753B hackathon set; each is a (document substring,
original text, planted text, parameter expected to turn MISMATCH).
"""
from __future__ import annotations

import argparse
import json
import shutil
import tempfile
from pathlib import Path

from src.dpr_validate.claims import build_register
from src.dpr_validate.normalizers import NormalizedProjectData

PLANTS = {
    "NH753B-hackathon": [
        ("Schedule_B", "minimum design period of 20 years", "minimum design period of 15 years", "pavement_design_life_yr"),
        ("PATSC", "Total = 26 Nos.", "Total = 28 Nos.", "minor_bridges"),
        ("PATSC", "01 No. (140+940", "02 No. (140+940", "toll_plazas"),
        ("TCS_Schedule", "Existing 2-Lane to 4-Lane", "Existing 2-Lane to 6-Lane", "lanes_proposed"),
    ],
}


def _plant(obj, old: str, new: str) -> int:
    n = 0
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, str) and old in v:
                obj[k] = v.replace(old, new)
                n += 1
            elif isinstance(v, (dict, list)):
                n += _plant(v, old, new)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            if isinstance(v, str) and old in v:
                obj[i] = v.replace(old, new)
                n += 1
            elif isinstance(v, (dict, list)):
                n += _plant(v, old, new)
    return n


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--project", default="NH753B-hackathon")
    ap.add_argument("--base-dir", default="data/projects")
    a = ap.parse_args()
    src = Path(a.base_dir) / a.project
    with tempfile.TemporaryDirectory() as td:
        dst = Path(td) / f"{a.project}-seeded"
        shutil.copytree(src / "extracted", dst / "extracted")
        if (src / "manifest.json").exists():
            shutil.copy(src / "manifest.json", dst / "manifest.json")
        planted = []
        for doc_sub, old, new, param in PLANTS[a.project]:
            hits = 0
            for f in (dst / "extracted").glob(f"*{doc_sub}*.json"):
                d = json.loads(f.read_text(encoding="utf-8"))
                c = _plant(d, old, new)
                if c:
                    f.write_text(json.dumps(d), encoding="utf-8")
                hits += c
            planted.append({"param": param, "doc": doc_sub, "edit": f"{old!r} -> {new!r}", "occurrences": hits})
        norm = NormalizedProjectData(dst)
        reg, obs = build_register(dst.name, norm.docs, dst)
    status = {r["parameter"]: r["status"] for r in reg["parameters"]}
    import re as _re
    vals = {r["parameter"]: {float(v["value"]) for v in r["values"] if isinstance(v.get("value"), (int, float))} for r in reg["parameters"]}
    for p, (_, _, new, _) in zip(planted, PLANTS[a.project]):
        nums = [float(n) for n in _re.findall(r"\d+(?:\.\d+)?", new)]
        p["planted_value_seen"] = any(n in vals.get(p["param"], set()) for n in nums)
    # caught = the planted figure itself was extracted, verified and raised as a contradiction
    caught = [p for p in planted if p["occurrences"] and status.get(p["param"]) == "MISMATCH" and p["planted_value_seen"]]
    expected = {p["param"] for p in planted}
    others = [o.title for o in obs if o.obs_id.replace("S9-PRM-", "").lower() not in expected]
    out = {"planted": planted, "status": {p["param"]: status.get(p["param"]) for p in planted},
           "caught": len(caught), "of": sum(1 for p in planted if p["occurrences"]),
           "other_observations": others, "verification": reg["verification"]}
    Path(__file__).with_name("seeded_results.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
