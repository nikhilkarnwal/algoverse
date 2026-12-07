"""Rebuild supervisor features offline from logged actor telemetry.

The ORION baseline agent (scripts/orion/orion_merge_batch/baseline24_agent.py) logs, every
tick, the ego and every vehicle/walker within 100 m: transform matrix, velocity and
bounding box. That is everything ``compute_features`` reads except the map and the
traffic lights. This module wraps each logged state in a small object with the same
methods as a CARLA actor and calls ``compute_features`` itself, so offline and online
features come from one code path.

What differs from an online run:
- ``ego_accel_long`` comes from a backward difference of the logged ego velocity,
  not from ``get_acceleration()``.
- Traffic lights are not logged, so the light features are always "no light"
  (``light_present`` 0). Only the collision predictor can be evaluated.
- The map is a ``carla.Map`` built from the town's OpenDRIVE file (no server).
"""

import fnmatch
import math
from typing import Any, Dict, Iterable, List, Optional

from av_safeplan.experiments.features import FEATURE_NAMES, compute_features


class Vec:
    __slots__ = ("x", "y", "z")

    def __init__(self, x: float, y: float, z: float = 0.0):
        self.x, self.y, self.z = float(x), float(y), float(z)

    def distance(self, other: "Vec") -> float:
        return math.sqrt((self.x - other.x) ** 2 + (self.y - other.y) ** 2 + (self.z - other.z) ** 2)


class Rotation:
    __slots__ = ("yaw",)

    def __init__(self, yaw: float):
        self.yaw = yaw


class Transform:
    __slots__ = ("location", "rotation")

    def __init__(self, location: Vec, rotation: Rotation):
        self.location, self.rotation = location, rotation


class BoundingBox:
    __slots__ = ("extent", "location")

    def __init__(self, extent: Vec, location: Vec):
        self.extent, self.location = extent, location


def transform_from_matrix(m) -> Transform:
    """Location and yaw from ``carla.Transform.get_matrix()`` (row-major 4x4).

    Column 0 is the forward vector (cos(p)cos(y), cos(p)sin(y), sin(p)); column 3 is
    the location.
    """
    yaw = math.degrees(math.atan2(m[1][0], m[0][0]))
    return Transform(Vec(m[0][3], m[1][3], m[2][3]), Rotation(yaw))


class LoggedActor:
    """A logged actor state with the CARLA actor methods compute_features uses."""

    def __init__(self, state: Dict[str, Any], acceleration: Optional[Vec] = None):
        self.id = state["id"]
        self.type_id = state.get("type", "")
        self._transform = transform_from_matrix(state["world_matrix"])
        self._velocity = Vec(*state["velocity"])
        self._acceleration = acceleration or Vec(0.0, 0.0, 0.0)
        self.bounding_box = BoundingBox(Vec(*state["bbox_extent"]), Vec(*state.get("bbox_location", (0, 0, 0))))

    def get_transform(self) -> Transform:
        return self._transform

    def get_location(self) -> Vec:
        return self._transform.location

    def get_velocity(self) -> Vec:
        return self._velocity

    def get_acceleration(self) -> Vec:
        return self._acceleration


class ActorList(list):
    def filter(self, pattern: str) -> "ActorList":
        return ActorList(a for a in self if fnmatch.fnmatch(a.type_id, pattern))


class LoggedWorld:
    def __init__(self, actors: Iterable[LoggedActor]):
        self._actors = ActorList(actors)

    def get_actors(self) -> ActorList:
        return self._actors


class CarlaMapAdapter:
    """Lets compute_features call get_waypoint on a carla.Map with logged locations."""

    def __init__(self, carla_map: Any):
        import carla
        self._map, self._location = carla_map, carla.Location

    def get_waypoint(self, loc: Vec):
        return self._map.get_waypoint(self._location(x=loc.x, y=loc.y, z=loc.z))


def load_opendrive_map(xodr_path: str) -> CarlaMapAdapter:
    """Build a carla.Map from an OpenDRIVE file; no simulator needed."""
    import carla
    from pathlib import Path
    path = Path(xodr_path)
    return CarlaMapAdapter(carla.Map(path.stem, path.read_text()))


def _backward_accel(prev: Optional[Dict[str, Any]], cur: Dict[str, Any]) -> Vec:
    if prev is None:
        return Vec(0.0, 0.0, 0.0)
    dt = float(cur["timestamp"]) - float(prev["timestamp"])
    if dt <= 0.0:
        return Vec(0.0, 0.0, 0.0)
    (px, py, pz), (cx, cy, cz) = prev["ego"]["velocity"], cur["ego"]["velocity"]
    return Vec((cx - px) / dt, (cy - py) / dt, (cz - pz) / dt)


def replay_samples(samples: List[Dict[str, Any]], carla_map: Any) -> List[Dict[str, float]]:
    """Feature rows, one per logged 'sample' row (same order), lights treated as absent."""
    rows, prev = [], None
    for s in samples:
        ego = LoggedActor(s["ego"], acceleration=_backward_accel(prev, s))
        world = LoggedWorld([ego] + [LoggedActor(a) for a in s.get("actors", [])])
        rows.append(compute_features(world, ego, carla_map, lights=(), stop_index=[]))
        prev = s
    return rows


def assign_collisions(samples: List[Dict[str, Any]], collisions: List[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    """Attach each collision callback to the first sample at or after its frame.

    Every collision-sensor callback counts, as in the Behavior Agent episodes
    (av_safeplan.safety.events.CollisionMonitor), whatever the other actor is.
    A collision after the last sample goes on the last sample.
    """
    out: List[List[Dict[str, Any]]] = [[] for _ in samples]
    if not samples:
        return out
    frames = [int(s["frame"]) for s in samples]
    for c in sorted(collisions, key=lambda c: int(c["frame"])):
        i = next((k for k, f in enumerate(frames) if f >= int(c["frame"])), len(frames) - 1)
        out[i].append({"frame": int(c["frame"]), "other_type": c.get("other_type"),
                       "evaluator_accepted": c.get("evaluator_accepted")})
    return out


def episode_ticks(samples: List[Dict[str, Any]], collisions: List[Dict[str, Any]], carla_map: Any) -> List[Dict[str, Any]]:
    """Tick records in the collect_episodes.py layout (features + events)."""
    feats = replay_samples(samples, carla_map)
    hits = assign_collisions(samples, collisions)
    t0 = float(samples[0]["timestamp"]) if samples else 0.0
    ticks = []
    for i, (s, f, h) in enumerate(zip(samples, feats, hits)):
        ticks.append({
            "tick": i, "frame": int(s["frame"]), "t": round(float(s["timestamp"]) - t0, 3),
            "features": {k: round(float(f[k]), 4) for k in FEATURE_NAMES},
            "base": None, "applied": None, "intervened": False, "reason": "offline_replay",
            "risk": {}, "events": ["collision"] if h else [], "collisions": h,
            "light_state_logged": False,
        })
    return ticks


def read_jsonl(path) -> List[Dict[str, Any]]:
    import json
    rows = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except ValueError:
                continue  # a run killed mid-write leaves a partial last line
    return rows
