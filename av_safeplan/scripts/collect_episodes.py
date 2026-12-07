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
from av_safeplan.experiments.features import FEATURE_NAMES, compute_features, stop_line_index  # noqa: E402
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


def load_town(client, carla, town):
    """Load ``town`` as its layered _Opt variant with no visual layers.

    Roads, traffic lights and physics are kept; buildings, foliage and props are
    not loaded. On Colab (software Vulkan) a full load_world() of Town02+ segfaults
    the 0.9.15 server; the layer-free load does not, and no camera is used here.
    """
    world = client.get_world()
    current = world.get_map().name.split("/")[-1]
    if current in (town, town + "_Opt"):
        return world
    name = town if town.endswith("_Opt") else town + "_Opt"
    return client.load_world(name, map_layers=carla.MapLayer.NONE)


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

MAX_DETOUR = 1.3  # traced route may be at most this much longer than the nominal path


def exit_goal(stop_wp, after_m, step=2.0, max_m=80.0):
    """First waypoint ``after_m`` past the far side of the junction behind ``stop_wp``.

    A goal inside a junction lane makes the route planner loop around the block.
    Returns (goal_waypoint, nominal_distance_from_stop) or (None, None).
    """
    wp, walked, entered = stop_wp, 0.0, False
    while walked < max_m:
        nxt = wp.next(step)
        if not nxt:
            return None, None
        wp, walked = nxt[0], walked + step
        entered = entered or wp.is_junction
        if entered and not wp.is_junction:
            goal = wp.next(after_m)
            if not goal or goal[0].is_junction:
                return None, None
            return goal[0], walked + after_m
    return None, None


def trace(grp, start_wp, goal_wp):
    """Planner route from start to goal as (xy array, cumulative arc length array)."""
    import numpy as np

    pts = [start_wp.transform.location] + [w.transform.location for w, _ in grp.trace_route(
        start_wp.transform.location, goal_wp.transform.location)]
    xy = np.array([[l.x, l.y] for l in pts])
    s = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(xy, axis=0), axis=1))])
    return xy, s


def route_planner(world):
    from agents.navigation.global_route_planner import GlobalRoutePlanner

    return GlobalRoutePlanner(world.get_map(), 2.0)


def light_approaches(world, approach_m, past_m, grp):
    """(light, start, stop, goal, route_xy, route_s) for approaches with a direct route."""
    out = []
    for light in sorted(world.get_actors().filter("traffic.traffic_light*"), key=lambda a: a.id):
        for stop_wp in light.get_stop_waypoints():
            back = stop_wp.previous(approach_m)
            if not back or back[0].is_junction or back[0].road_id != stop_wp.road_id:
                continue
            goal, past = exit_goal(stop_wp, past_m)
            if goal is None:
                continue
            xy, arc = trace(grp, back[0], goal)
            if arc[-1] <= MAX_DETOUR * (approach_m + past):
                out.append((light, back[0], stop_wp, goal, xy, arc))
    return out


def straight_segments(world, length_m, grp):
    """(start, end, route_xy, route_s) for junction-free single-road segments."""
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
            xy, arc = trace(grp, start, probe)
            if arc[-1] <= MAX_DETOUR * length_m:
                seen.add(key)
                out.append((start, probe, xy, arc))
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

    Collision risk rises as time-to-collision to the lead drops below ``ttc_s`` and
    is 1 inside ``hold_m`` of the lead; red-light risk rises as the deceleration
    needed to stop at a red/amber line exceeds ``comfort_decel`` and is 1 inside
    ``hold_m`` of that line. The hold zones are speed-independent so a supervisor
    keeps a stopped car stopped; otherwise braking releases as soon as risk drops
    and a faulty base policy creeps through (observed in the smoke test).
    """

    def __init__(self, ttc_s=3.0, comfort_decel=3.0, hold_m=2.0):
        self.ttc_s, self.comfort_decel, self.hold_m = ttc_s, comfort_decel, hold_m

    def __call__(self, f):
        p_c = 0.0
        if f["lead_present"]:
            if f["lead_ttc"] < 99:
                p_c = max(0.0, min(1.0, 1.0 - f["lead_ttc"] / self.ttc_s))
            if f["lead_gap"] < self.hold_m:
                p_c = 1.0
        p_r = 0.0
        if f["light_present"] and (f["light_red"] or f["light_yellow"]):
            p_r = max(0.0, min(1.0, f["required_decel"] / (2.0 * self.comfort_decel)))
            if f["stop_dist"] < self.hold_m:
                p_r = 1.0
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
    stop_index = stop_line_index(lights)
    fam, rng = ep["family"], random.Random(ep["seed"])
    try:
        if fam in LIGHT_FAMILIES:
            light, start_wp, stop_wp, goal_wp, route_xy, route_s = ep["location"]
            for other in lights:
                other.set_state(carla.TrafficLightState.Green)
            light.set_state(carla.TrafficLightState.Red)
            world.freeze_all_traffic_lights(True)
            destination = goal_wp.transform.location
            ego_start = start_wp
            if fam == "red_light_lead":
                lead = spawn(world, start_wp, "lead", forward_m=ep["params"]["lead_gap_m"])
                actors.append(lead)
            lead_end = goal_wp.next(LEAD_OVERRUN_M)
        else:
            start_wp, end_wp, route_xy, route_s = ep["location"]
            destination = end_wp.transform.location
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
        route_len = float(route_s[-1])
        plan = [w.transform.location for w, _ in agent.get_local_planner().get_plan()]
        plan_len = sum(a.distance(b) for a, b in zip(plan, plan[1:]))
        if plan_len > MAX_DETOUR * route_len:
            raise RuntimeError("agent route %.0f m vs traced %.0f m" % (plan_len, route_len))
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
        prev_loc = ego.get_location()
        path_m, arc_best, k_best = 0.0, 0.0, 0
        released = False
        collided_at = None
        n_intervene = 0
        for tick in range(args.max_ticks):
            # Episode time from the tick count, not server elapsed time: the latter is a
            # large float on a long-running server, and rounding shifted timed events
            # (red release, lead brake) by a tick between otherwise identical runs.
            t = tick * args.delta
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
            feats = compute_features(world, ego, carla_map, lights, stop_index)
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
            loc = ego.get_location()
            path_m += loc.distance(prev_loc)
            prev_loc = loc
            # Progress = arc length of the nearest route point, searched forward only.
            hi = min(len(route_xy), k_best + 40)
            d = (route_xy[k_best:hi, 0] - loc.x) ** 2 + (route_xy[k_best:hi, 1] - loc.y) ** 2
            k = k_best + int(d.argmin())
            if d.min() < 4.0 ** 2:
                k_best, arc_best = k, max(arc_best, float(route_s[k]))
            if collided_at is not None and tick - collided_at > 20:
                break
            if agent.done() or route_len - arc_best < 3.0:
                break
        travelled = path_m
        remaining = route_len - arc_best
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
    progress = max(0.0, min(1.0, arc_best / route_len)) if route_len > 0 else 0.0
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
    grp = route_planner(world)
    lights = light_approaches(world, args.approach_m, args.past_m, grp)
    segments = straight_segments(world, args.approach_m + args.past_m, grp)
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
    p.add_argument("--past-m", type=float, default=15.0, help="goal distance past the junction exit")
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
    world = load_town(client, carla, args.map)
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
