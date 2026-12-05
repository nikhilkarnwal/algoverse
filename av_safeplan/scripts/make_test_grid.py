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
    ap.add_argument("selections", nargs="+", type=Path, help="one or more selection JSONs (tagged by rule)")
    ap.add_argument("--uncalibrated-model", required=True, help="risk_model_uncalibrated.json path on the eval machine")
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    grid = [{"name": "none", "group": "none", "supervisor": "none"},
            {"name": "none-repeat", "group": "none-repeat", "supervisor": "none"}]
    frozen, rules, run_as, aliases = {}, {}, {}, {}
    for path in args.selections:
        sel = json.loads(path.read_text())
        tag = sel.get("tag", "")
        rules[tag or "primary"] = sel["rule"]
        for group, best in sorted(sel["chosen"].items()):
            if tag and group == "random":
                continue  # one random control is enough
            name = group + ("@" + tag if tag else "")
            if best is None:
                print("WARNING: no eligible config for %s; it is left out of the test grid" % name)
                continue
            frozen[name] = best["name"]
            if best["name"] in run_as:  # identical config already in the grid under another rule
                aliases[name] = run_as[best["name"]]
                if best["condition"].get("risk") == "model":
                    aliases[name + "-uncalibrated"] = run_as[best["name"]] + "-uncalibrated"
                continue
            run_as[best["name"]] = name
            cond = dict(best["condition"], name=name, group=name, frozen_from=best["name"], rule=sel["rule"])
            grid.append(cond)
            if cond.get("risk") == "model":
                grid.append(dict(cond, name=name + "-uncalibrated", group=name + "-uncalibrated",
                                 risk_model=args.uncalibrated_model))
    args.output.write_text(json.dumps(grid, indent=1))
    manifest = {"frozen": frozen, "aliases": aliases, "rules": rules, "n_conditions": len(grid)}
    args.output.with_suffix(".manifest.json").write_text(json.dumps(manifest, indent=1))
    print(json.dumps(manifest, indent=1))


if __name__ == "__main__":
    main()
