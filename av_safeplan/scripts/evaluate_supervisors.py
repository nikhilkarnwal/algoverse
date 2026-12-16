#!/usr/bin/env python3
"""Closed-loop evaluation: run several supervisor conditions on the same episodes.

Loads one town once, plans episodes exactly as collect_episodes.py does (same
--seed, families and counts give the same episode ids, parameters, faults and
splits), keeps the requested splits, and runs every condition in a JSON grid on
every kept episode. Output: <output>/<condition name>/{config.json, episodes.jsonl,
ticks/}, readable by analyze_closed_loop.py. Resumable per condition.

Grid file: a JSON list of objects, each with ``name`` and ``supervisor``
(none|scalar|independent) plus, as needed, ``risk`` (model|oracle|random),
``risk_model``, ``w_c``, ``w_r``, ``tau``, ``tau_c``, ``tau_r``, ``brake``.
"""

import argparse
import copy
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import collect_episodes as ce  # noqa: E402

CONDITION_KEYS = ("supervisor", "risk", "risk_model", "w_c", "w_r", "tau", "tau_c", "tau_r", "brake")


def condition_args(base, cond):
    args = copy.copy(base)
    for key in CONDITION_KEYS:
        if key in cond:
            setattr(args, key, Path(cond[key]) if key == "risk_model" else cond[key])
    if args.supervisor != "none" and args.risk == "model" and not args.risk_model:
        raise SystemExit("condition %s: risk=model needs risk_model" % cond["name"])
    return args


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=2000)
    p.add_argument("--map", required=True)
    p.add_argument("--families", nargs="+", default=list(ce.MAIN_FAMILIES), choices=ce.FAMILIES)
    p.add_argument("--episodes-per-family", type=int, default=100)
    p.add_argument("--p-fault", type=float, default=0.5)
    p.add_argument("--seed", type=int, default=11)
    p.add_argument("--split-salt", default="av-safeplan-v1")
    p.add_argument("--approach-m", type=float, default=40.0)
    p.add_argument("--past-m", type=float, default=15.0)
    p.add_argument("--max-ticks", type=int, default=900)
    p.add_argument("--delta", type=float, default=0.05)
    p.add_argument("--base-max-brake", type=float, default=1.0)
    p.add_argument("--only-splits", nargs="+", required=True, choices=[s for s, _ in ce.SPLITS])
    p.add_argument("--grid", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    base = p.parse_args()
    # Defaults the per-condition overrides start from (same as collect_episodes.py).
    for key, value in (("supervisor", "none"), ("risk", "oracle"), ("risk_model", None), ("w_c", 0.5),
                       ("w_r", 0.5), ("tau", 0.5), ("tau_c", 0.5), ("tau_r", 0.5), ("brake", 1.0)):
        setattr(base, key, value)
    grid = json.loads(base.grid.read_text())
    names = [c["name"] for c in grid]
    if len(set(names)) != len(names):
        raise SystemExit("condition names must be unique")
    conditions = [(c, condition_args(base, c)) for c in grid]

    ce.add_agents_path()
    import carla

    client = carla.Client(base.host, base.port)
    client.set_timeout(600.0)
    world = ce.load_town(client, carla, base.map)
    client.set_timeout(60.0)
    original = world.get_settings()
    settings = world.get_settings()
    settings.synchronous_mode = True
    settings.fixed_delta_seconds = base.delta
    settings.no_rendering_mode = True
    world.apply_settings(settings)

    plans = [e for e in ce.plan_episodes(world, base) if e["split"] in base.only_splits]
    server = client.get_server_version()
    started = time.time()
    try:
        for cond, args in conditions:
            out = base.output / cond["name"]
            (out / "ticks").mkdir(parents=True, exist_ok=True)
            config = {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()}
            config.update({"carla_server": server, "condition": cond, "grid": str(base.grid)})
            (out / "config.json").write_text(json.dumps(config, indent=2))
            summary_path = out / "episodes.jsonl"
            done = set()
            if summary_path.exists():
                done = {json.loads(l)["episode_id"] for l in summary_path.read_text().splitlines() if l}
            supervisor, risk = ce.build_supervisor(args)
            with summary_path.open("a") as fh:
                for ep in plans:
                    if ep["episode_id"] in done:
                        continue
                    try:
                        s = ce.run_episode(world, carla, ep, args, out, supervisor, risk)
                    except RuntimeError as exc:
                        s = {"episode_id": ep["episode_id"], "family": ep["family"], "error": str(exc),
                             "split": ep["split"], "group": ep["group"], "fault": ep["fault"]}
                    s["condition"] = cond["name"]
                    fh.write(json.dumps(s) + "\n")
                    fh.flush()
            print("[%.0fs] %s: %d episodes" % (time.time() - started, cond["name"], len(plans)), flush=True)
    finally:
        world.apply_settings(original)
    return 0


if __name__ == "__main__":
    sys.exit(main())
