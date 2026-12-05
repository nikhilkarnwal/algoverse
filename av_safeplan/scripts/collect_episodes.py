#!/usr/bin/env python3
"""Collect closed-loop episodes for the two-hazard study (no cameras).

Scenario families (all short, single-approach, privileged-state only):
  red_light       approach a signal held RED for ``red_hold_s`` then GREEN.
                  Fault: base policy ignores traffic lights.
  lead_brake      follow a lead vehicle that brakes hard at ``brake_at_s`` for ``stop_s``, then resumes.
                  Fault: base policy ignores vehicles.
  red_light_lead  RED signal; a lead vehicle runs the red and brakes hard at ``brake_at_s``
                  (before or after the line), so both hazards are live at once.
                  Fault: base policy ignores lights (follows the lead through) OR vehicles.
  parked_obstacle (not in the main matrix: blocks the lane, so progress is capped)
                  a stopped vehicle blocks the lane ahead.
                  Fault: base policy ignores vehicles.

Every episode logs per-tick privileged features, base and applied actions,
supervisor decision and safety events (gzip JSONL), plus one summary row with
family, parameters, fault flag, location group, split and outcomes. The fault
flag is metadata only: it is never a feature.

Supervisors: ``none`` for data collection; ``scalar`` / ``independent`` with a
risk model (``--risk-model``) or ``oracle-kinematic`` for closed-loop evaluation.
"""

import argparse
import gzip
import hashlib
import json
import math
import os
import random
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from av_safeplan.carla.observations import collect_observation  # noqa: E402
from av_safeplan.experiments.features import FEATURE_NAMES, compute_features  # noqa: E402
from av_safeplan.policies.base import VehicleControlCommand  # noqa: E402
from av_safeplan.safety.events import SafetyEventMonitor  # noqa: E402
from av_safeplan.safety.supervisor import (  # noqa: E402
    IndependentSupervisor,
    PassthroughSupervisor,
    ScalarSupervisor,
)

FAMILIES = ("red_light", "lead_brake", "red_light_lead", "parked_obstacle")
MAIN_FAMILIES = ("red_light", "lead_brake", "red_light_lead")
LIGHT_FAMILIES = ("red_light", "red_light_lead")
LEAD_OVERRUN_M = 40.0
SPLITS = (("train", 0.50), ("calibration", 0.15), ("validation", 0.15), ("test", 0.20))


def add_agents_path():
    root = os.environ.get("CARLA_ROOT", "/content/av_safeplan/external/carla-0.9.15")
    sys.path.insert(0, str(Path(root) / "PythonAPI" / "carla"))


def split_for_group(group: str, salt: str) -> str:
    value = int(hashlib.sha256((salt + group).encode()).hexdigest()[:8], 16) / 0xFFFFFFFF
    edge = 0.0
    for name, share in SPLITS:
        edge += share
        if value <= edge:
            return name
    return SPLITS[-1][0]


# ----------------------------------------------------------------- locations

def light_approaches(world, approach_m):
    out = []
    for light in sorted(world.get_actors().filter("traffic.traffic_light*"), key=lambda a: a.id):
        for stop_wp in light.get_stop_waypoints():
            back = stop_wp.previous(approach_m)
            if back and not back[0].is_junction and back[0].road_id == stop_wp.road_id:
                out.append((light, back[0], stop_wp))
    return out


def straight_segments(world, length_m):
    carla_map = world.get_map()
    seen, out = set(), []
    for spawn in carla_map.get_spawn_points():
        start = carla_map.get_waypoint(spawn.location)
        key = (start.road_id, start.lane_id)
        if key in seen or start.is_junction:
            continue
        probe, ok = start, True
        for _ in range(int(length_m // 5)):
            nxt = probe.next(5.0)
            if not nxt or nxt[0].is_junction or nxt[0].road_id != start.road_id:
                ok = False
                break
            probe = nxt[0]
        if ok:
            seen.add(key)
            out.append((start, probe))
    return out


def spawn(world, waypoint, role, blueprint_id="vehicle.tesla.model3", forward_m=0.0):
    bp = world.get_blueprint_library().find(blueprint_id)
    bp.set_attribute("role_name", role)
    wp = waypoint.next(forward_m)[0] if forward_m > 0 else waypoint
    transform = wp.transform
    transform.location.z += 0.5
    actor = world.try_spawn_actor(bp, transform)
    if actor is None:
        raise RuntimeError("spawn failed for %s" % role)
    return actor


# ----------------------------------------------------------------- risk sources

class KinematicOracle:
    """Upper-bound risk from privileged kinematics (a control, not a learned model).

    Collision risk rises as time-to-collision to the lead drops below ``ttc_s``;
    red-light risk rises as the deceleration needed to stop at a red line exceeds
    ``comfort_decel``.
    """

    def __init__(self, ttc_s=3.0, comfort_decel=3.0):
        self.ttc_s, self.comfort_decel = ttc_s, comfort_decel

    def __call__(self, f):
        p_c = 0.0
        if f["lead_present"] and f["lead_ttc"] < 99:
            p_c = max(0.0, min(1.0, 1.0 - f["lead_ttc"] / self.ttc_s))
        if f["lead_present"] and f["lead_gap"] < 2.0 and f["ego_speed"] > 0.5:
            p_c = 1.0
        p_r = 0.0
        if f["light_present"] and (f["light_red"] or f["light_yellow"]) and f["ego_speed"] > 0.5:
            p_r = max(0.0, min(1.0, f["required_decel"] / (2.0 * self.comfort_decel)))
        return {"p_collision": p_c, "p_red_light": p_r}


class RandomRisk:
    def __init__(self, seed):
        self.rng = random.Random(seed)

    def __call__(self, f):
        return {"p_collision": self.rng.random(), "p_red_light": self.rng.random()}


class ModelRisk:
    """Frozen per-hazard models exported by train_state_risk.py (shared scoring code)."""

    def __init__(self, path):
        from av_safeplan.experiments.risk_model import load_risk_model

        self.score = load_risk_model(path)

    def __call__(self, f):
        return self.score(f)


def build_supervisor(args):
    if args.supervisor == "none":
        return PassthroughSupervisor(), None
    if args.risk == "oracle":
        risk = KinematicOracle()
    elif args.risk == "random":
        risk = RandomRisk(args.seed)
    else:
        risk = ModelRisk(args.risk_model)
    if args.supervisor == "scalar":
        return ScalarSupervisor(args.w_c, args.w_r, args.tau, brake=args.brake), risk
    return IndependentSupervisor(args.tau_c, args.tau_r, brake=args.brake), risk


# ----------------------------------------------------------------- episode

def run_episode(world, carla, ep, args, out_dir, supervisor, risk):
    from agents.navigation.behavior_agent import BehaviorAgent

    carla_map = world.get_map()
    actors, monitor = [], None
    lights = list(world.get_actors().filter("traffic.traffic_light*"))
    fam, rng = ep["family"], random.Random(ep["seed"])
    try:
        if fam in LIGHT_FAMILIES:
            light, start_wp, stop_wp = ep["location"]
            for other in lights:
                other.set_state(carla.TrafficLightState.Green)
            light.set_state(carla.TrafficLightState.Red)
            world.freeze_all_traffic_lights(True)
            destination = stop_wp.next(args.past_m)[0].transform.location
            route_len = args.approach_m + args.past_m
            ego_start = start_wp
            if fam == "red_light_lead":
                lead = spawn(world, start_wp, "lead", forward_m=ep["params"]["lead_gap_m"])
                actors.append(lead)
            lead_end = stop_wp.next(args.past_m + LEAD_OVERRUN_M)
        else:
            start_wp, end_wp = ep["location"]
            destination = end_wp.transform.location
            route_len = start_wp.transform.location.distance(destination)
            ego_start = start_wp
            if fam == "parked_obstacle":
                obstacle = spawn(world, start_wp, "obstacle", forward_m=ep["params"]["obstacle_m"])
                obstacle.apply_control(carla.VehicleControl(hand_brake=True, brake=1.0))
                actors.append(obstacle)
            else:
                lead = spawn(world, start_wp, "lead", forward_m=ep["params"]["lead_gap_m"])
                actors.append(lead)
            lead_end = end_wp.next(LEAD_OVERRUN_M)
        ego = spawn(world, ego_start, "hero")
        actors.insert(0, ego)
        for _ in range(10):
            world.tick()

        # Base policy = CARLA Behavior Agent with full braking authority (default caps
        # brake at 0.3-0.5, which makes even fault-free runs crash into stopped cars).
        agent = BehaviorAgent(ego, behavior=ep["params"]["behavior"],
                              opt_dict={"max_brake": args.base_max_brake})
        agent.set_destination(destination)
        if ep["fault"]:
            if ep["params"]["fault_kind"] == "lights":
                agent.ignore_traffic_lights(True)
            else:
                agent.ignore_vehicles(True)
        lead_agent = None
        if fam in ("lead_brake", "red_light_lead"):
            from agents.navigation.basic_agent import BasicAgent
            lead_agent = BasicAgent(actors[1], target_speed=ep["params"]["lead_speed_kmh"],
                                    opt_dict={"max_brake": 1.0})
            # The lead drives past the ego's goal: a planner that runs out of route
            # emergency-stops, which would park the lead on the goal and block the ego.
            lead_agent.set_destination(lead_end[0].transform.location if lead_end else destination)
            # Both lead families ignore lights and brake on a timer; in red_light_lead the
            # lead runs the red, so an ego that follows it (lights fault) violates.
            lead_agent.ignore_traffic_lights(True)

        monitor = SafetyEventMonitor(world, ego)
        monitor.start()
        rows, events = [], []
        start_loc = ego.get_location()
        t0 = world.get_snapshot().timestamp.elapsed_seconds
        released = False
        collided_at = None
        n_intervene = 0
        for tick in range(args.max_ticks):
            t = world.get_snapshot().timestamp.elapsed_seconds - t0
            if fam in LIGHT_FAMILIES and not released and t >= ep["params"]["red_hold_s"]:
                ep["location"][0].set_state(carla.TrafficLightState.Green)
                released = True
            if lead_agent is not None and lead_agent.done():
                actors[1].destroy()  # past the ego's goal; remove so it never blocks the ego
                lead_agent = None
            if lead_agent is not None:
                brake_from = ep["params"].get("brake_at_s")
                stop_s = ep["params"].get("stop_s", 0.0)
                if brake_from is not None and brake_from <= t < brake_from + stop_s:
                    actors[1].apply_control(carla.VehicleControl(throttle=0.0, brake=1.0))
                else:
                    actors[1].apply_control(lead_agent.run_step())
            feats = compute_features(world, ego, carla_map, lights)
            base = VehicleControlCommand.from_carla(agent.run_step())
            signals = risk(feats) if risk is not None else {}
            decision = supervisor.supervise(None, base, signals)
            n_intervene += int(decision.intervened)
            ego.apply_control(decision.action.to_carla())
            frame = world.tick()
            obs = collect_observation(world, ego, frame, t, destination=destination)
            tick_events = monitor.update(obs)
            events.extend(tick_events)
            rows.append({
                "tick": tick, "frame": frame, "t": round(t, 3),
                "features": {k: round(float(feats[k]), 4) for k in FEATURE_NAMES},
                "base": base.to_dict(), "applied": decision.action.to_dict(),
                "intervened": decision.intervened, "reason": decision.reason,
                "risk": {k: round(v, 4) for k, v in signals.items()},
                "events": [e["event_type"] for e in tick_events],
            })
            if any(e["event_type"] == "collision" for e in tick_events) and collided_at is None:
                collided_at = tick
            if collided_at is not None and tick - collided_at > 20:
                break
            if agent.done():
                break
        travelled = ego.get_location().distance(start_loc)
        remaining = ego.get_location().distance(destination)
    finally:
        if monitor is not None:
            monitor.close()
        world.freeze_all_traffic_lights(False)
        for actor in reversed(actors):
            if actor.is_alive:
                actor.destroy()
        world.tick()

    counts = {}
    for e in events:
        counts[e["event_type"]] = counts.get(e["event_type"], 0) + 1
    duration = rows[-1]["t"] if rows else 0.0
    progress = max(0.0, min(1.0, 1.0 - remaining / route_len)) if route_len > 0 else 0.0
    summary = {
        "episode_id": ep["episode_id"], "family": fam, "seed": ep["seed"],
        "group": ep["group"], "split": ep["split"], "fault": ep["fault"],
        "params": ep["params"], "map": args.map,
        "supervisor": args.supervisor, "risk": args.risk if args.supervisor != "none" else None,
        "ticks": len(rows), "duration_s": duration,
        "collision": counts.get("collision", 0) > 0,
        "red_light_violation": counts.get("red_light_violation", 0) > 0,
        "event_counts": counts, "progress": round(progress, 4),
        "route_completed": remaining < 5.0, "travelled_m": round(travelled, 2),
        "route_length_m": round(route_len, 2),
        "intervention_ticks": n_intervene,
        "intervention_rate": round(n_intervene / max(len(rows), 1), 4),
    }
    with gzip.open(out_dir / "ticks" / ("%s.jsonl.gz" % ep["episode_id"]), "wt") as fh:
        for row in rows:
            fh.write(json.dumps(row) + "\n")
    return summary


def plan_episodes(world, args):
    rng = random.Random(args.seed)
    lights = light_approaches(world, args.approach_m)
    segments = straight_segments(world, args.approach_m + args.past_m)
    plans = []
    for family in args.families:
        pool = lights if family in LIGHT_FAMILIES else segments
        if not pool:
            raise RuntimeError("no locations for %s on %s" % (family, args.map))
        for i in range(args.episodes_per_family):
            loc = pool[rng.randrange(len(pool))]
            start = loc[1] if family in LIGHT_FAMILIES else loc[0]
            # Group by physical approach only (not family), so one location never
            # appears in two splits through different scenario families.
            group = "%s:%d:%d" % (args.map, start.road_id, start.lane_id)
            params = {"behavior": rng.choice(["cautious", "normal", "aggressive"])}
            if family == "red_light":
                params["red_hold_s"] = round(rng.uniform(4.0, 12.0), 2)
                params["fault_kind"] = "lights"
            elif family == "red_light_lead":
                params.update({
                    "red_hold_s": round(rng.uniform(6.0, 12.0), 2),
                    "lead_gap_m": round(rng.uniform(8.0, 18.0), 1),
                    "lead_speed_kmh": round(rng.uniform(20.0, 35.0), 1),
                    "brake_at_s": round(rng.uniform(2.0, 8.0), 2),
                    "stop_s": round(rng.uniform(1.5, 3.0), 2),
                    "fault_kind": rng.choice(["lights", "vehicles"]),
                })
            elif family == "lead_brake":
                params.update({
                    "lead_gap_m": round(rng.uniform(10.0, 25.0), 1),
                    "lead_speed_kmh": round(rng.uniform(20.0, 40.0), 1),
                    "brake_at_s": round(rng.uniform(3.0, 8.0), 2),
                    "stop_s": round(rng.uniform(2.0, 4.0), 2),
                    "fault_kind": "vehicles",
                })
            else:
                params["fault_kind"] = "vehicles"
                params["obstacle_m"] = round(rng.uniform(20.0, args.approach_m), 1)
            ep_seed = rng.randrange(2 ** 31)
            plans.append({
                "episode_id": "%s-%s-s%d-%04d" % (args.map, family, args.seed, i),
                "family": family, "seed": ep_seed, "location": loc, "group": group,
                "split": split_for_group(group, args.split_salt),
                "fault": rng.random() < args.p_fault, "params": params,
            })
    return plans


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=2000)
    p.add_argument("--map", default="Town01")
    p.add_argument("--families", nargs="+", default=list(MAIN_FAMILIES), choices=FAMILIES)
    p.add_argument("--episodes-per-family", type=int, default=10)
    p.add_argument("--p-fault", type=float, default=0.5)
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--split-salt", default="av-safeplan-v1")
    p.add_argument("--approach-m", type=float, default=40.0)
    p.add_argument("--past-m", type=float, default=25.0)
    p.add_argument("--max-ticks", type=int, default=900)
    p.add_argument("--delta", type=float, default=0.05)
    p.add_argument("--supervisor", choices=("none", "scalar", "independent"), default="none")
    p.add_argument("--risk", choices=("model", "oracle", "random"), default="oracle")
    p.add_argument("--risk-model", type=Path)
    p.add_argument("--w-c", type=float, default=0.5)
    p.add_argument("--w-r", type=float, default=0.5)
    p.add_argument("--tau", type=float, default=0.5)
    p.add_argument("--tau-c", type=float, default=0.5)
    p.add_argument("--tau-r", type=float, default=0.5)
    p.add_argument("--brake", type=float, default=1.0)
    p.add_argument("--base-max-brake", type=float, default=1.0)
    p.add_argument("--only-splits", nargs="+", choices=[s for s, _ in SPLITS])
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    if args.supervisor != "none" and args.risk == "model" and not args.risk_model:
        p.error("--risk model needs --risk-model")

    add_agents_path()
    import carla

    client = carla.Client(args.host, args.port)
    client.set_timeout(300.0)
    world = client.get_world()
    if not world.get_map().name.endswith(args.map):
        world = client.load_world(args.map)
    client.set_timeout(60.0)
    original = world.get_settings()
    settings = world.get_settings()
    settings.synchronous_mode = True
    settings.fixed_delta_seconds = args.delta
    # No cameras are used: skip rendering so the server runs physics only.
    settings.no_rendering_mode = True
    world.apply_settings(settings)
    random.seed(args.seed)

    (args.output / "ticks").mkdir(parents=True, exist_ok=True)
    config = {k: (str(v) if isinstance(v, Path) else v) for k, v in vars(args).items()}
    config["carla_server"] = client.get_server_version()
    (args.output / "config.json").write_text(json.dumps(config, indent=2))
    plans = plan_episodes(world, args)
    if args.only_splits:
        plans = [e for e in plans if e["split"] in args.only_splits]
    supervisor, risk = build_supervisor(args)
    summary_path = args.output / "episodes.jsonl"
    done = set()
    if summary_path.exists():
        done = {json.loads(l)["episode_id"] for l in summary_path.read_text().splitlines() if l}
    started = time.time()
    try:
        with summary_path.open("a") as fh:
            for i, ep in enumerate(plans):
                if ep["episode_id"] in done:
                    continue
                try:
                    s = run_episode(world, carla, ep, args, args.output, supervisor, risk)
                except RuntimeError as exc:
                    s = {"episode_id": ep["episode_id"], "family": ep["family"], "error": str(exc),
                         "split": ep["split"], "group": ep["group"], "fault": ep["fault"]}
                fh.write(json.dumps(s) + "\n")
                fh.flush()
                print("[%d/%d %.0fs] %s fault=%s coll=%s red=%s prog=%s %s" % (
                    i + 1, len(plans), time.time() - started, ep["episode_id"], ep["fault"],
                    s.get("collision"), s.get("red_light_violation"), s.get("progress"),
                    s.get("error", "")), flush=True)
    finally:
        world.apply_settings(original)
    return 0


if __name__ == "__main__":
    sys.exit(main())
