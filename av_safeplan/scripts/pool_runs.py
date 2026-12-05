#!/usr/bin/env python3
"""Pool evaluate_supervisors.py outputs across seeds and towns into per-condition run dirs.

Input layout: <root>/seed<S>/<Town>/<condition>/{config.json, episodes.jsonl}.
Output: <output>/<set>/<condition>/{config.json, episodes.jsonl}, one set per
--set NAME=TownA,TownB. Episode ids already carry map and seed, so pooled ids stay
unique (checked). A condition missing from any (seed, town) is reported and skipped,
so every pooled condition covers exactly the same episodes.
"""

import argparse
import json
import shutil
from pathlib import Path


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("root", type=Path)
    ap.add_argument("--set", action="append", required=True, help="NAME=Town01,Town02,...")
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()
    seeds = sorted(p for p in args.root.iterdir() if p.is_dir() and p.name.startswith("seed"))
    for spec in args.set:
        name, towns = spec.split("=")
        towns = towns.split(",")
        parts = [s / t for s in seeds for t in towns]
        missing = [str(p) for p in parts if not p.is_dir()]
        if missing:
            raise SystemExit("missing run dirs: %s" % missing)
        conds = set.intersection(*({c.name for c in p.iterdir() if (c / "episodes.jsonl").exists()} for p in parts))
        skipped = set.union(*({c.name for c in p.iterdir() if c.is_dir()} for p in parts)) - conds
        if skipped:
            print("%s: skipped conditions not present everywhere: %s" % (name, sorted(skipped)))
        for cond in sorted(conds):
            out = args.output / name / cond
            shutil.rmtree(out, ignore_errors=True)
            out.mkdir(parents=True)
            shutil.copy(parts[0] / cond / "config.json", out / "config.json")
            seen, lines = set(), []
            for p in parts:
                for line in (p / cond / "episodes.jsonl").read_text().splitlines():
                    if not line:
                        continue
                    eid = json.loads(line)["episode_id"]
                    if eid in seen:
                        raise SystemExit("duplicate episode id %s in %s" % (eid, cond))
                    seen.add(eid)
                    lines.append(line)
            (out / "episodes.jsonl").write_text("\n".join(lines) + "\n")
        print("%s: %d conditions from %d seed x town dirs" % (name, len(conds), len(parts)))


if __name__ == "__main__":
    main()
