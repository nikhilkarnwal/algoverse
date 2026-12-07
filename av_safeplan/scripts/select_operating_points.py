#!/usr/bin/env python3
"""Pick one operating point per supervisor group on VALIDATION runs, then freeze it.

Pre-registered rule (fixed before any validation result was seen):
  1. Progress budget: a config is eligible if its mean route progress is at least
     (progress of ``none``) - ``--progress-slack`` on the same paired episodes.
  2. Among eligible configs, minimize the objective: worst-hazard rate
     max(collision rate, red-light violation rate) by default. ``--objective
     any_hazard`` is the robustness check (it does not favour per-hazard control).
  3. Ties go to lower any-hazard rate, then lower intervention rate.
Also writes every config's (progress, per-hazard rates) so the full safety-progress
curves can be plotted, not just the chosen points.

Inputs: one or more evaluate_supervisors.py output roots (e.g. one per town); a
condition's episodes are pooled across roots by condition name.
"""

import argparse
import json
from pathlib import Path

import numpy as np


def load_root(root: Path):
    conds = {}
    for d in sorted(p for p in root.iterdir() if (p / "episodes.jsonl").exists()):
        cfg = json.loads((d / "config.json").read_text())
        eps = {}
        for line in (d / "episodes.jsonl").read_text().splitlines():
            if line:
                e = json.loads(line)
                if "error" not in e:
                    eps[e["episode_id"]] = e
        conds[d.name] = (cfg["condition"], eps)
    return conds


def rates(eps, ids):
    c = np.mean([eps[i]["collision"] for i in ids])
    r = np.mean([eps[i]["red_light_violation"] for i in ids])
    return {
        "collision": float(c), "red_light_violation": float(r), "worst_hazard": float(max(c, r)),
        "any_hazard": float(np.mean([eps[i]["collision"] or eps[i]["red_light_violation"] for i in ids])),
        "progress": float(np.mean([eps[i]["progress"] for i in ids])),
        "intervention_rate": float(np.mean([eps[i]["intervention_rate"] for i in ids])),
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("roots", nargs="+", type=Path)
    ap.add_argument("--progress-slack", type=float, default=0.03)
    ap.add_argument("--objective", choices=("worst_hazard", "any_hazard"), default="worst_hazard")
    ap.add_argument("--max-intervention", type=float,
                    help="also require intervention rate <= this (budget-matched comparison)")
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()

    pooled = {}
    for root in args.roots:
        for name, (cond, eps) in load_root(root).items():
            entry = pooled.setdefault(name, [cond, {}])
            entry[1].update(eps)
    if "none" not in pooled:
        raise SystemExit("a 'none' condition is required as the progress reference")
    ids = sorted(set.intersection(*(set(eps) for _, eps in pooled.values())))
    ref = rates(pooled["none"][1], ids)
    floor = ref["progress"] - args.progress_slack

    curves, chosen = {}, {}
    for name, (cond, eps) in sorted(pooled.items()):
        r = rates(eps, ids)
        r["name"], r["eligible"] = name, r["progress"] >= floor
        curves.setdefault(cond["group"], []).append(dict(r, condition=cond))
    for group, rows in curves.items():
        if group.startswith("none"):
            continue
        eligible = [r for r in rows if r["eligible"] and (
            args.max_intervention is None or r["intervention_rate"] <= args.max_intervention)]
        if not eligible:
            chosen[group] = None
            continue
        best = min(eligible, key=lambda r: (r[args.objective], r["any_hazard"], r["intervention_rate"]))
        chosen[group] = best
    report = {
        "rule": "min %s subject to progress >= none - %.3f%s; ties: any_hazard, intervention" % (
            args.objective, args.progress_slack,
            "" if args.max_intervention is None else " and intervention <= %.3f" % args.max_intervention),
        "tag": "" if args.max_intervention is None else "budget%s" % ("%g" % args.max_intervention),
        "n_paired_episodes": len(ids), "reference_none": ref, "progress_floor": floor,
        "chosen": chosen, "curves": curves,
    }
    args.output.write_text(json.dumps(report, indent=2))
    print("paired validation episodes: %d   none: %s" % (len(ids), {k: round(v, 3) for k, v in ref.items()}))
    for group, best in chosen.items():
        if best is None:
            print("%-22s no eligible config" % group)
        else:
            print("%-22s %-34s worst=%.3f coll=%.3f red=%.3f prog=%.3f intv=%.3f" % (
                group, best["name"], best["worst_hazard"], best["collision"], best["red_light_violation"],
                best["progress"], best["intervention_rate"]))


if __name__ == "__main__":
    main()
