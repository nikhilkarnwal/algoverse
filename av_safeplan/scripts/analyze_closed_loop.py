#!/usr/bin/env python3
"""Summarize closed-loop runs and compare them on paired episodes.

Each run directory is one condition (collect_episodes.py output: config.json +
episodes.jsonl). Conditions are compared only on episode ids present in every
run, so differences are paired (same scenario, parameters, fault and seed).

Per condition: collision rate, red-light violation rate, any-hazard rate,
worst-hazard rate (max of the two per-hazard rates), mean progress, route
completion, intervention rate. Differences vs ``--reference`` get paired
bootstrap 95% CIs (resampling episodes). ``--by family`` adds a breakdown.
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np

METRICS = ("collision", "red_light_violation", "any_hazard", "progress", "route_completed", "intervention_rate")


def load(run: Path):
    config = json.loads((run / "config.json").read_text())
    rows = {}
    for line in (run / "episodes.jsonl").read_text().splitlines():
        if not line:
            continue
        ep = json.loads(line)
        if "error" in ep:
            continue
        ep["any_hazard"] = bool(ep["collision"] or ep["red_light_violation"])
        rows[ep["episode_id"]] = ep
    return config, rows


def label(run: Path, config) -> str:
    sup = config.get("supervisor", "none")
    if sup == "none":
        return "none"
    risk = config.get("risk")
    if sup == "scalar":
        return "scalar[%s] w=(%.2f,%.2f) tau=%.2f" % (risk, config["w_c"], config["w_r"], config["tau"])
    return "independent[%s] tau=(%.2f,%.2f)" % (risk, config["tau_c"], config["tau_r"])


def matrix(rows, ids):
    return {m: np.array([float(rows[i][m]) for i in ids]) for m in METRICS}


def summarize(mat):
    out = {m: float(v.mean()) for m, v in mat.items()}
    out["worst_hazard"] = max(out["collision"], out["red_light_violation"])
    return out


def paired_ci(a, b, n_boot, rng):
    """95% bootstrap CI of mean(b) - mean(a) over paired episodes; returns (diff, lo, hi)."""
    d = b - a
    idx = rng.integers(0, len(d), size=(n_boot, len(d)))
    boots = d[idx].mean(1)
    return float(d.mean()), float(np.percentile(boots, 2.5)), float(np.percentile(boots, 97.5))


def worst_ci(ma, mb, n_boot, rng):
    n = len(ma["collision"])
    idx = rng.integers(0, n, size=(n_boot, n))
    wa = np.maximum(ma["collision"][idx].mean(1), ma["red_light_violation"][idx].mean(1))
    wb = np.maximum(mb["collision"][idx].mean(1), mb["red_light_violation"][idx].mean(1))
    point = summarize(mb)["worst_hazard"] - summarize(ma)["worst_hazard"]
    return point, float(np.percentile(wb - wa, 2.5)), float(np.percentile(wb - wa, 97.5))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--reference", type=Path, help="run to difference against (default: first)")
    ap.add_argument("--by", choices=("family",), help="also break down by this episode field")
    ap.add_argument("--n-boot", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--output", type=Path)
    args = ap.parse_args()

    loaded = {run: load(run) for run in args.runs}
    ids = sorted(set.intersection(*(set(r) for _, r in loaded.values())))
    if not ids:
        sys.exit("no episode ids shared by all runs")
    dropped = {str(run): len(r) - len(ids) for run, (_, r) in loaded.items() if len(r) != len(ids)}
    ref = args.reference or args.runs[0]
    rng = np.random.default_rng(args.seed)
    ref_mat = matrix(loaded[ref][1], ids)

    report = {"n_paired_episodes": len(ids), "dropped_unpaired": dropped, "reference": str(ref), "conditions": []}
    print("paired episodes: %d  reference: %s" % (len(ids), label(ref, loaded[ref][0])))
    header = "%-46s %6s %6s %6s %6s %6s %6s %6s" % ("condition", "coll", "red", "any", "worst", "prog", "done", "intv")
    print(header)
    for run, (config, rows) in loaded.items():
        mat = matrix(rows, ids)
        s = summarize(mat)
        entry = {"run": str(run), "label": label(run, config), "summary": s, "vs_reference": {}}
        if run != ref:
            for m in ("collision", "red_light_violation", "any_hazard", "progress", "intervention_rate"):
                entry["vs_reference"][m] = paired_ci(ref_mat[m], mat[m], args.n_boot, rng)
            entry["vs_reference"]["worst_hazard"] = worst_ci(ref_mat, mat, args.n_boot, rng)
        if args.by:
            groups = {}
            for i in ids:
                groups.setdefault(rows[i][args.by], []).append(i)
            entry["by_" + args.by] = {g: dict(summarize(matrix(rows, gi)), n=len(gi)) for g, gi in sorted(groups.items())}
        report["conditions"].append(entry)
        print("%-46s %6.3f %6.3f %6.3f %6.3f %6.3f %6.3f %6.3f" % (
            entry["label"][:46], s["collision"], s["red_light_violation"], s["any_hazard"],
            s["worst_hazard"], s["progress"], s["route_completed"], s["intervention_rate"]))
        for m, (d, lo, hi) in entry["vs_reference"].items():
            print("    d_%-20s %+.3f [%+.3f, %+.3f]" % (m, d, lo, hi))
    if args.output:
        args.output.write_text(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
