#!/usr/bin/env python3
"""Freeze the validation choices into the test grid (run once on test + held-out town).

Reads select_operating_points.py output and writes the conditions:
  none, none-repeat                 references (A/A noise floor)
  <group>                           the chosen config of every swept group
                                    (scalar-model, independent-model, scalar-oracle,
                                    independent-oracle, random)
  <group>-uncalibrated              for the model groups: the SAME thresholds applied
                                    to uncalibrated probabilities (calibration ablation)
"""

import argparse
import json
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("selection", type=Path)
    ap.add_argument("--uncalibrated-model", required=True, help="risk_model_uncalibrated.json path on the eval machine")
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    sel = json.loads(args.selection.read_text())
    grid = [{"name": "none", "group": "none", "supervisor": "none"},
            {"name": "none-repeat", "group": "none-repeat", "supervisor": "none"}]
    frozen = {}
    for group, best in sorted(sel["chosen"].items()):
        if best is None:
            print("WARNING: no eligible config for %s; it is left out of the test grid" % group)
            continue
        cond = dict(best["condition"], name=group, group=group, frozen_from=best["name"])
        grid.append(cond)
        frozen[group] = best["name"]
        if cond.get("risk") == "model":
            grid.append(dict(cond, name=group + "-uncalibrated", group=group + "-uncalibrated",
                             risk_model=args.uncalibrated_model))
    args.output.write_text(json.dumps(grid, indent=1))
    print(json.dumps({"frozen": frozen, "rule": sel["rule"], "n_conditions": len(grid)}, indent=1))


if __name__ == "__main__":
    main()
