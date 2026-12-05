"""Privileged-state hazard features read from a live CARLA world.

These are the predictor inputs for the main experiment (proposal: "use privileged
structured CARLA state for the initial hazard predictors"). Everything here is
geometry from the simulator, never a label: future events are attached offline.

Lead vehicle: nearest vehicle ahead in the ego's lane (same road and lane id, in
front along the ego heading) within ``LOOKAHEAD_M``.
Traffic light: nearest stop line ahead in the ego's lane, with that light's state.
Missing lead / light are encoded with sentinel distances, not dropped rows.
"""

import math
from typing import Any, Dict

LOOKAHEAD_M = 60.0
NO_ACTOR_DISTANCE = LOOKAHEAD_M
NO_TTC = 99.0

FEATURE_NAMES = (
    "ego_speed",
    "ego_accel_long",
    "lead_present",
    "lead_gap",
    "lead_rel_speed",
    "lead_ttc",
    "lead_speed",
    "light_present",
    "light_red",
    "light_yellow",
    "light_green",
    "stop_dist",
    "time_to_stop_line",
    "required_decel",
)


def required_decel(speed: float, stop_dist: float, light_present: float) -> float:
    """Constant deceleration needed to stop at the line: v^2 / (2 d), capped at 50 m/s^2.

    The distance is floored at 0.1 m so a car still moving at the line reads as
    near-maximal (not zero) required deceleration. Training recomputes this from
    the logged speed and distance with this same function.
    """
    if not light_present:
        return 0.0
    return min(speed * speed / (2.0 * max(stop_dist, 0.1)), 50.0)


def with_derived(row: Dict[str, float]) -> Dict[str, float]:
    """Return a copy of a logged feature row with derived features recomputed."""
    out = dict(row)
    out["required_decel"] = required_decel(row["ego_speed"], row["stop_dist"], row["light_present"])
    return out


def _forward(transform):
    yaw = math.radians(transform.rotation.yaw)
    return math.cos(yaw), math.sin(yaw)


def _speed(actor) -> float:
    v = actor.get_velocity()
    return math.sqrt(v.x * v.x + v.y * v.y + v.z * v.z)


def _ahead_distance(ego_loc, fwd, loc):
    dx, dy = loc.x - ego_loc.x, loc.y - ego_loc.y
    return dx * fwd[0] + dy * fwd[1], abs(-dx * fwd[1] + dy * fwd[0])


def stop_line_index(lights: Any):
    """Static (light, stop location, road_id, lane_id) list; stop lines never move.

    get_stop_waypoints() is a server RPC, so calling it per light per tick
    dominated runtime on maps with many signals.
    """
    return [(light, wp.transform.location, wp.road_id, wp.lane_id)
            for light in lights for wp in light.get_stop_waypoints()]


def compute_features(world: Any, ego: Any, carla_map: Any, lights: Any, stop_index=None) -> Dict[str, float]:
    """Return one row of FEATURE_NAMES for the current tick (pass a cached ``stop_index``)."""
    import carla

    transform = ego.get_transform()
    ego_loc = transform.location
    fwd = _forward(transform)
    ego_wp = carla_map.get_waypoint(ego_loc)
    ego_speed = _speed(ego)
    accel = ego.get_acceleration()
    ego_accel_long = accel.x * fwd[0] + accel.y * fwd[1]

    # Lead vehicle in the same lane.
    lead_gap, lead_speed, lead_present = NO_ACTOR_DISTANCE, 0.0, 0.0
    for actor in world.get_actors().filter("vehicle.*"):
        if actor.id == ego.id:
            continue
        loc = actor.get_location()
        along, lateral = _ahead_distance(ego_loc, fwd, loc)
        if along <= 0.0 or along > LOOKAHEAD_M or lateral > 3.0:
            continue
        wp = carla_map.get_waypoint(loc)
        same_lane = wp.road_id == ego_wp.road_id and wp.lane_id == ego_wp.lane_id
        if not same_lane and not (ego_wp.is_junction or wp.is_junction):
            continue
        # Approximate bumper-to-bumper gap from bounding boxes.
        gap = along - ego.bounding_box.extent.x - actor.bounding_box.extent.x
        if gap < lead_gap:
            lead_gap, lead_present = max(gap, 0.0), 1.0
            lead_fwd_speed = actor.get_velocity()
            lead_speed = lead_fwd_speed.x * fwd[0] + lead_fwd_speed.y * fwd[1]
    rel_speed = ego_speed - lead_speed if lead_present else 0.0
    lead_ttc = lead_gap / rel_speed if lead_present and rel_speed > 0.1 else NO_TTC

    # Nearest stop line ahead in the ego's lane.
    stop_dist, state, light_present = NO_ACTOR_DISTANCE, None, 0.0
    if stop_index is None:
        stop_index = stop_line_index(lights)
    for light, stop_loc, road_id, lane_id in stop_index:
        if road_id != ego_wp.road_id or lane_id != ego_wp.lane_id:
            continue
        along, lateral = _ahead_distance(ego_loc, fwd, stop_loc)
        if 0.0 < along < stop_dist and lateral < 3.0:
            stop_dist, state, light_present = along, light.state, 1.0
    red = 1.0 if state == carla.TrafficLightState.Red else 0.0
    yellow = 1.0 if state == carla.TrafficLightState.Yellow else 0.0
    green = 1.0 if state == carla.TrafficLightState.Green else 0.0
    time_to_stop = stop_dist / ego_speed if light_present and ego_speed > 0.1 else NO_TTC

    return {
        "ego_speed": ego_speed,
        "ego_accel_long": ego_accel_long,
        "lead_present": lead_present,
        "lead_gap": lead_gap,
        "lead_rel_speed": rel_speed,
        "lead_ttc": min(lead_ttc, NO_TTC),
        "lead_speed": lead_speed,
        "light_present": light_present,
        "light_red": red,
        "light_yellow": yellow,
        "light_green": green,
        "stop_dist": stop_dist,
        "time_to_stop_line": min(time_to_stop, NO_TTC),
        "required_decel": required_decel(ego_speed, stop_dist, light_present),
    }
