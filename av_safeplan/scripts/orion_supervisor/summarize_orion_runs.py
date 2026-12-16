#!/usr/bin/env python3
"""Summarize ORION closed-loop runs (one row per route x variant).

Usage: summarize_orion_runs.py RUNS_DIR [--json OUT]
Reads <run>/simulation_results.json (official Bench2Drive scores and infractions) and,
for supervised variants, <run>/supervisor_ticks.jsonl (per-tick risks and interventions).
Run dirs are route<ID>-seed1-colab (native) or route<ID>-<variant>-seed1.
"""
import argparse
import json
import re
from pathlib import Path

HAZARD_KEYS = ("collisions_vehicle", "collisions_pedestrian", "collisions_layout", "red_light")


def parse_name(name):
    m = re.match(r"route(\d+)-(?:(none|scalar|independent)-seed1|seed1-colab)$", name)
    return (m.group(1), m.group(2) or "native") if m else (None, None)


def load_results(run):
    p = run / "simulation_results.json"
    if not p.exists():
        return None
    d = json.loads(p.read_text())
    recs = d.get("_checkpoint", {}).get("records", [])
    if not recs:
        return {"status": "no records"}
    r = recs[0]
    inf = r.get("infractions", {})
    out = {"status": r.get("status"), "score": r.get("scores", {}).get("score_composed"),
           "route_completion": r.get("scores", {}).get("score_route"),
           "penalty": r.get("scores", {}).get("score_penalty"),
           "game_s": r.get("meta", {}).get("duration_game"),
           "wall_s": r.get("meta", {}).get("duration_system")}
    for k, v in inf.items():
        out["n_" + k] = len(v)
    out["infraction_text"] = {k: v for k, v in inf.items() if v}
    return out


def load_ticks(run):
    p = run / "supervisor_ticks.jsonl"
    if not p.exists():
        return None
    ticks, coll = [], []
    for line in p.read_text().splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue  # a run killed mid-write leaves a partial last line
        if e.get("event") == "tick":
            ticks.append(e)
        elif e.get("event") == "collision":
            coll.append(e)
    if not ticks:
        return {"ticks": 0}
    n = len(ticks)
    return {
        "ticks": n,
        "intervention_rate": sum(t["intervened"] for t in ticks) / n,
        "max_p_collision": max(t["risks"]["p_collision"] for t in ticks),
        "max_p_red_light": max(t["risks"]["p_red_light"] for t in ticks),
        "frac_light_present": sum(t["features"]["light_present"] for t in ticks) / n,
        "frac_light_red": sum(t["features"]["light_red"] for t in ticks) / n,
        "frac_lead_present": sum(t["features"]["lead_present"] for t in ticks) / n,
        "mean_speed": sum(t["features"]["ego_speed"] for t in ticks) / n,
        "sensor_collisions": len(coll),
        "reasons": {r: sum(t["reason"] == r for t in ticks) for r in {t["reason"] for t in ticks}},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("runs")
    ap.add_argument("--json")
    a = ap.parse_args()
    rows = []
    for run in sorted(Path(a.runs).iterdir()):
        route, variant = parse_name(run.name)
        if route is None:
            continue
        rows.append(dict(route=route, variant=variant, run=run.name,
                         results=load_results(run), ticks=load_ticks(run)))
    order = {"native": 0, "none": 1, "scalar": 2, "independent": 3}
    rows.sort(key=lambda r: (int(r["route"]), order[r["variant"]]))
    print("%-6s %-11s %-9s %6s %6s %6s %4s %4s %4s %4s %6s %6s" % (
        "route", "variant", "status", "DS", "RC", "game_s", "cveh", "cped", "clay", "red", "intv", "maxpc"))
    for r in rows:
        res, t = r["results"] or {}, r["ticks"] or {}
        f = lambda v, fmt="%6.1f": (fmt % v) if isinstance(v, (int, float)) else "%6s" % "-"
        print("%-6s %-11s %-9s %s %s %s %4s %4s %4s %4s %s %s" % (
            r["route"], r["variant"], str(res.get("status", "running"))[:9], f(res.get("score")),
            f(res.get("route_completion")), f(res.get("game_s")),
            res.get("n_collisions_vehicle", "-"), res.get("n_collisions_pedestrian", "-"),
            res.get("n_collisions_layout", "-"), res.get("n_red_light", "-"),
            f(t.get("intervention_rate"), "%6.3f"), f(t.get("max_p_collision"), "%6.3f")))
    if a.json:
        Path(a.json).write_text(json.dumps(rows, indent=1))


if __name__ == "__main__":
    main()
