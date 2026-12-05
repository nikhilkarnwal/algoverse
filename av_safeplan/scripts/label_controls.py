#!/usr/bin/env python3
"""Positive/negative controls for the collision and red-light labelers.

Each case drives the CARLA Behavior Agent through one controlled situation and
checks that ``SafetyEventMonitor`` emits exactly the labels it should:

  red_ignore    light frozen RED,   agent ignores lights   -> red_light_violation
  red_obey      light frozen RED,   agent obeys lights     -> no violation, ego stops
  green_ignore  light frozen GREEN, agent ignores lights   -> no violation
  car_ignore    parked car ahead,   agent ignores vehicles -> collision
  car_obey      parked car ahead,   agent obeys vehicles   -> no collision

Writes one JSON report with per-case expectations, observed events and PASS/FAIL.
Requires a running CARLA 0.9.15 server and CARLA_ROOT pointing at its install.
"""

import argparse
import json
import math
import os
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from av_safeplan.carla.observations import collect_observation  # noqa: E402
from av_safeplan.safety.events import SafetyEventMonitor  # noqa: E402

CASES = ("red_ignore", "red_obey", "green_ignore", "car_ignore", "car_obey")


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
    path = Path(root) / "PythonAPI" / "carla"
    if not path.exists():
        raise RuntimeError("CARLA PythonAPI not found at %s; set CARLA_ROOT" % path)
    sys.path.insert(0, str(path))


def pick_light_approach(world, carla, approach_m):
    """Return (light, start_waypoint, stop_waypoint) for a light with a clear approach."""
    lights = sorted(world.get_actors().filter("traffic.traffic_light*"), key=lambda a: a.id)
    for light in lights:
        for stop_wp in light.get_stop_waypoints():
            back = stop_wp.previous(approach_m)
            if not back:
                continue
            start = back[0]
            # Require the whole approach to be a single non-junction lane segment.
            if start.is_junction or start.road_id != stop_wp.road_id:
                continue
            return light, start, stop_wp
    raise RuntimeError("no traffic light with a %.0f m straight approach found" % approach_m)


def pick_straight_segment(world, length_m):
    """Return (start_waypoint, end_waypoint) on one road with no junction in between."""
    carla_map = world.get_map()
    for spawn in carla_map.get_spawn_points():
        start = carla_map.get_waypoint(spawn.location)
        ahead = start.next(length_m)
        if not ahead or start.is_junction:
            continue
        end = ahead[0]
        if end.road_id != start.road_id or end.is_junction:
            continue
        probe = start
        clear = True
        for _ in range(int(length_m // 5)):
            nxt = probe.next(5.0)
            if not nxt or nxt[0].is_junction:
                clear = False
                break
            probe = nxt[0]
        if clear:
            return start, end
    raise RuntimeError("no straight %.0f m segment found" % length_m)


def spawn_vehicle(world, carla, waypoint, role):
    blueprint = world.get_blueprint_library().find("vehicle.tesla.model3")
    blueprint.set_attribute("role_name", role)
    transform = waypoint.transform
    transform.location.z += 0.5
    actor = world.try_spawn_actor(blueprint, transform)
    if actor is None:
        raise RuntimeError("could not spawn %s at %s" % (role, transform.location))
    return actor


def run_case(client, world, carla, case, args):
    from agents.navigation.behavior_agent import BehaviorAgent

    actors = []
    monitor = None
    events = []
    min_speed = math.inf
    max_speed = 0.0
    try:
        if case.startswith(("red", "green")):
            light, start_wp, stop_wp = pick_light_approach(world, carla, args.approach_m)
            state = carla.TrafficLightState.Red if case.startswith("red") else carla.TrafficLightState.Green
            for other in world.get_actors().filter("traffic.traffic_light*"):
                other.set_state(state)
            world.freeze_all_traffic_lights(True)
            destination = stop_wp.next(args.past_m)[0].transform.location
            setup = {"traffic_light_id": int(light.id), "light_state": str(state)}
        else:
            start_wp, end_wp = pick_straight_segment(world, args.approach_m + args.past_m)
            obstacle_wp = start_wp.next(args.approach_m)[0]
            parked = spawn_vehicle(world, carla, obstacle_wp, "parked_obstacle")
            parked.apply_control(carla.VehicleControl(hand_brake=True, brake=1.0))
            actors.append(parked)
            destination = end_wp.transform.location
            setup = {"obstacle_id": int(parked.id), "obstacle_distance_m": args.approach_m}

        ego = spawn_vehicle(world, carla, start_wp, "hero")
        actors.insert(0, ego)
        for _ in range(10):
            world.tick()

        agent = BehaviorAgent(ego, behavior="normal")
        agent.set_destination(destination)
        if case == "red_ignore" or case == "green_ignore":
            agent.ignore_traffic_lights(True)
        if case == "car_ignore":
            agent.ignore_vehicles(True)

        monitor = SafetyEventMonitor(world, ego)
        monitor.start()
        for _ in range(args.max_ticks):
            ego.apply_control(agent.run_step())
            frame = world.tick()
            snapshot = world.get_snapshot()
            observation = collect_observation(
                world, ego, frame, snapshot.timestamp.elapsed_seconds, destination=destination
            )
            speed = float(observation.ego["speed_mps"])
            max_speed = max(max_speed, speed)
            if max_speed > 1.0:  # only count slowdowns after the ego has started moving
                min_speed = min(min_speed, speed)
            events.extend(monitor.update(observation))
            if agent.done():
                break
        # One extra drain so collision callbacks from the last tick are counted.
        frame = world.tick()
        snapshot = world.get_snapshot()
        events.extend(monitor.update(collect_observation(
            world, ego, frame, snapshot.timestamp.elapsed_seconds, destination=destination)))
        final_distance = float(ego.get_location().distance(destination))
    finally:
        if monitor is not None:
            monitor.close()
        world.freeze_all_traffic_lights(False)
        for actor in reversed(actors):
            if actor.is_alive:
                actor.destroy()
        world.tick()

    counts = {}
    for event in events:
        counts[event["event_type"]] = counts.get(event["event_type"], 0) + 1
    violations = counts.get("red_light_violation", 0)
    collisions = counts.get("collision", 0)
    expected = {
        "red_ignore": violations >= 1 and collisions == 0,
        "red_obey": violations == 0 and collisions == 0 and min_speed <= 0.3,
        "green_ignore": violations == 0 and collisions == 0,
        "car_ignore": collisions >= 1,
        "car_obey": collisions == 0,
    }[case]
    return {
        "case": case,
        "setup": setup,
        "event_counts": counts,
        "max_speed_mps": round(max_speed, 3),
        "min_moving_speed_mps": None if min_speed == math.inf else round(min_speed, 3),
        "final_distance_to_destination_m": round(final_distance, 2),
        "result": "PASS" if expected else "FAIL",
        "events": events,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=2000)
    parser.add_argument("--map", default="Town01")
    parser.add_argument("--cases", nargs="+", default=list(CASES), choices=CASES)
    parser.add_argument("--approach-m", type=float, default=35.0)
    parser.add_argument("--past-m", type=float, default=25.0)
    parser.add_argument("--max-ticks", type=int, default=600)
    parser.add_argument("--delta", type=float, default=0.05)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    add_agents_path()
    import carla

    client = carla.Client(args.host, args.port)
    client.set_timeout(300.0)
    world = load_town(client, carla, args.map)
    client.set_timeout(60.0)
    settings = world.get_settings()
    original = world.get_settings()
    settings.synchronous_mode = True
    settings.fixed_delta_seconds = args.delta
    # No cameras are used: skip rendering so the server runs physics only.
    settings.no_rendering_mode = True
    world.apply_settings(settings)
    results = []
    try:
        for case in args.cases:
            result = run_case(client, world, carla, case, args)
            print("%-13s %s  %s" % (case, result["result"], result["event_counts"]))
            results.append(result)
    finally:
        world.apply_settings(original)

    report = {
        "map": args.map,
        "carla_server": client.get_server_version(),
        "passed": sum(r["result"] == "PASS" for r in results),
        "total": len(results),
        "cases": results,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2))
    print("%d/%d controls passed -> %s" % (report["passed"], report["total"], args.output))
    return 0 if report["passed"] == report["total"] else 1


if __name__ == "__main__":
    sys.exit(main())
