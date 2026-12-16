#!/usr/bin/env python3
"""Rebuild supervisor features for logged ORION episodes, offline.

Usage:
  PYTHONPATH=src replay_orion_features.py --xodr Town12.xodr --out OUT EPISODE_DIR [EPISODE_DIR ...]

EPISODE_DIR holds actors.jsonl (ego + vehicles/walkers within 100 m per tick, written by
scripts/orion/orion_merge_batch/baseline24_agent.py or by orion_supervised_agent.py with
SUP_ACTOR_LOG) and, if any contact happened, collisions.jsonl. Writes
OUT/<episode>.jsonl.gz in the collect_episodes.py tick layout plus OUT/manifest.json.

The map comes from the town's OpenDRIVE file through the CARLA Python API (no server). To dump
it from a running server: open(path, "w").write(client.get_world().get_map().to_opendrive()).

Check against an online run (both logs from the same run of orion_supervised_agent.py):
  replay_orion_features.py --xodr Town12.xodr --check-online RUN_DIR
compares replayed features with the logged online features in RUN_DIR/supervisor_ticks.jsonl,
frame by frame, and prints the largest difference per feature.

Traffic lights are not in actors.jsonl, so light features are always "no light": only the
collision predictor can be evaluated on these episodes.
"""
import argparse
import gzip
import hashlib
import json
from pathlib import Path

from av_safeplan.experiments.features import FEATURE_NAMES
from av_safeplan.experiments.replay import episode_ticks, load_opendrive_map, read_jsonl, replay_samples


def load_episode(d):
    samples = [r for r in read_jsonl(d / "actors.jsonl") if r.get("event") == "sample"]
    samples.sort(key=lambda r: int(r["frame"]))
    coll_path = d / "collisions.jsonl"
    collisions = [r for r in read_jsonl(coll_path) if r.get("event") == "native_collision_callback"] \
        if coll_path.exists() else []
    return samples, collisions


def frame_gaps(samples):
    frames = [int(s["frame"]) for s in samples]
    return sum(1 for a, b in zip(frames, frames[1:]) if b - a != 1)


def convert(args, carla_map):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    manifest = {"xodr": str(args.xodr), "xodr_sha256": hashlib.sha256(Path(args.xodr).read_bytes()).hexdigest(),
                "light_state_logged": False, "episodes": []}
    for d in map(Path, args.episodes):
        samples, collisions = load_episode(d)
        if not samples:
            manifest["episodes"].append({"dir": str(d), "skipped": "no samples"})
            continue
        ticks = episode_ticks(samples, collisions, carla_map)
        name = d.name if d.name else d.resolve().name
        with gzip.open(out / (name + ".jsonl.gz"), "wt") as f:
            for t in ticks:
                f.write(json.dumps(t) + "\n")
        first = next((t["tick"] for t in ticks if t["events"]), None)
        manifest["episodes"].append({
            "dir": str(d), "name": name, "ticks": len(ticks), "frame_gaps": frame_gaps(samples),
            "collision_callbacks": len(collisions),
            "collision_types": sorted({c.get("other_type") for c in collisions if c.get("other_type")}),
            "first_collision_tick": first,
            "lead_present_frac": sum(t["features"]["lead_present"] for t in ticks) / len(ticks)})
        print("%-40s ticks %6d  collisions %3d  first at %s" % (name, len(ticks), len(collisions), first))
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1))


def check_online(args, carla_map):
    d = Path(args.check_online)
    samples, _ = load_episode(d)
    online = {int(r["frame"]): r["features"] for r in read_jsonl(d / "supervisor_ticks.jsonl")
              if r.get("event") == "tick"}
    replayed = replay_samples(samples, carla_map)
    pairs = [(online[int(s["frame"])], f) for s, f in zip(samples, replayed) if int(s["frame"]) in online]
    print("matched ticks: %d of %d samples, %d online ticks" % (len(pairs), len(samples), len(online)))
    if not pairs:
        return 1
    worst = 0.0
    for k in FEATURE_NAMES:
        diffs = [abs(o[k] - r[k]) for o, r in pairs]
        n_off = sum(x > 1e-6 for x in diffs)
        print("  %-18s max |diff| %.6g  ticks differing %d" % (k, max(diffs), n_off))
        if not k.startswith("light_") and k not in ("stop_dist", "time_to_stop_line", "required_decel", "ego_accel_long"):
            worst = max(worst, max(diffs))
    print("largest difference in lead/speed features: %.6g" % worst)
    return 0 if worst < 1e-3 else 2


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--xodr", required=True)
    ap.add_argument("--out")
    ap.add_argument("--check-online")
    ap.add_argument("episodes", nargs="*")
    args = ap.parse_args()
    carla_map = load_opendrive_map(args.xodr)
    if args.check_online:
        raise SystemExit(check_online(args, carla_map))
    if not args.out or not args.episodes:
        ap.error("--out and at least one EPISODE_DIR are required")
    convert(args, carla_map)


if __name__ == "__main__":
    main()
