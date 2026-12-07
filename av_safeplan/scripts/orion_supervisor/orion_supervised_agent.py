"""Frozen native ORION plus an optional two-hazard safety supervisor (Bench2Drive evaluator).

ORION's own run_step is called unchanged. Afterwards the supervisor reads privileged
simulator state (the same per-tick features as the Behavior Agent study,
av_safeplan.experiments.features), scores it with the frozen risk model, and, if its
trigger fires, cuts throttle and brakes at least SUP_BRAKE while keeping ORION's steering
(av_safeplan.safety.supervisor, the code used in the Behavior Agent study).
With SUPERVISOR=none the control is returned untouched; features and risks are still logged,
so the base run is also a rollout for training/auditing predictors on ORION.

Environment:
  SUPERVISOR   none | scalar | independent
  RISK_MODEL   path to risk_model.json (required)
  SUP_W_C SUP_W_R SUP_TAU     scalar trigger (w_c * p_c + w_r * p_r > tau)
  SUP_TAU_C SUP_TAU_R         independent trigger (p_c > tau_c or p_r > tau_r)
  SUP_BRAKE    brake level of the intervention (default 1.0)
  SUP_LOG      per-tick JSONL log (required)
  SUP_ACTOR_LOG  optional: also log ego + vehicles/walkers within 100 m each tick, in the
               baseline24 actors.jsonl format, so offline replay
               (av_safeplan.experiments.replay) can be checked against the online features
  ORION_TEAM_CODE  directory holding orion_b2d_agent.py
"""
import json
import math
import os
import sys
import threading
import time

import carla

sys.path.insert(0, os.environ["ORION_TEAM_CODE"])
import orion_b2d_agent  # noqa: E402

from srunner.scenariomanager.carla_data_provider import CarlaDataProvider  # noqa: E402

from av_safeplan.experiments.features import compute_features, _ahead_distance, _forward  # noqa: E402
from av_safeplan.experiments.risk_model import load_risk_model  # noqa: E402
from av_safeplan.policies.base import VehicleControlCommand  # noqa: E402
from av_safeplan.safety.supervisor import (  # noqa: E402
    IndependentSupervisor,
    PassthroughSupervisor,
    ScalarSupervisor,
)

LIGHT_RADIUS_M = 150.0  # lights farther than this cannot have a stop line within the 60 m lookahead
LIGHT_REFRESH_TICKS = 20


def get_entry_point():
    return "SupervisedOrionAgent"


def make_supervisor():
    kind = os.environ.get("SUPERVISOR", "none")
    brake = float(os.environ.get("SUP_BRAKE", "1.0"))
    if kind == "none":
        return PassthroughSupervisor(), {"supervisor": "none"}
    if kind == "scalar":
        w_c, w_r, tau = (float(os.environ[k]) for k in ("SUP_W_C", "SUP_W_R", "SUP_TAU"))
        return ScalarSupervisor(w_c, w_r, tau, brake=brake), {
            "supervisor": "scalar", "w_c": w_c, "w_r": w_r, "tau": tau, "brake": brake}
    if kind == "independent":
        tau_c, tau_r = (float(os.environ[k]) for k in ("SUP_TAU_C", "SUP_TAU_R"))
        return IndependentSupervisor(tau_c, tau_r, brake=brake), {
            "supervisor": "independent", "tau_c": tau_c, "tau_r": tau_r, "brake": brake}
    raise ValueError("SUPERVISOR must be none, scalar or independent, got %r" % kind)


class SupervisedOrionAgent(orion_b2d_agent.OrionAgent):

    def setup(self, path_to_conf_file):
        super().setup(path_to_conf_file)
        self._sup, self._sup_cfg = make_supervisor()
        self._risk_path = os.environ["RISK_MODEL"]
        self._risk = load_risk_model(self._risk_path)
        self._log = open(os.environ["SUP_LOG"], "a")
        self._log_lock = threading.Lock()  # collision callbacks arrive on another thread
        self._stop_cache = {}  # light id -> [(light, stop_loc, road_id, lane_id)]
        self._stop_index = []
        self._sup_tick = 0
        self._collision_sensor = None
        actor_log = os.environ.get("SUP_ACTOR_LOG")
        self._actor_log = open(actor_log, "a") if actor_log else None
        self._log_json({"event": "config", "config": self._sup_cfg, "risk_model": self._risk_path,
                        "wall": time.time()})

    def _log_json(self, row):
        line = json.dumps(row) + "\n"
        with self._log_lock:
            if not self._log.closed:
                self._log.write(line)
                self._log.flush()

    def _attach_collision_logger(self, world, ego):
        bp = world.get_blueprint_library().find("sensor.other.collision")
        self._collision_sensor = world.spawn_actor(bp, carla.Transform(), attach_to=ego)

        def on_collision(event, log=self._log_json):
            other = event.other_actor
            log({"event": "collision", "frame": event.frame, "other_id": other.id,
                 "other_type": other.type_id})

        self._collision_sensor.listen(on_collision)

    def _refresh_stop_index(self, world, ego_loc):
        lights = world.get_actors().filter("traffic.traffic_light")
        index = []
        for light in lights:
            loc = light.get_location()
            if math.hypot(loc.x - ego_loc.x, loc.y - ego_loc.y) > LIGHT_RADIUS_M:
                continue
            if light.id not in self._stop_cache:  # get_stop_waypoints is a server RPC: once per light
                self._stop_cache[light.id] = [(light, wp.transform.location, wp.road_id, wp.lane_id)
                                              for wp in light.get_stop_waypoints()]
            index.extend(self._stop_cache[light.id])
        self._stop_index = index

    def _light_ahead(self, ego, carla_map):
        """Id and state of the light whose stop line compute_features used (same rule)."""
        tf = ego.get_transform()
        wp = carla_map.get_waypoint(tf.location)
        fwd = _forward(tf)
        best, best_d = None, float("inf")
        for light, stop_loc, road_id, lane_id in self._stop_index:
            if road_id != wp.road_id or lane_id != wp.lane_id:
                continue
            along, lateral = _ahead_distance(tf.location, fwd, stop_loc)
            if 0.0 < along < best_d and along < 60.0 and lateral < 3.0:
                best, best_d = light, along
        return (best.id, str(best.state)) if best is not None else (None, None)

    def run_step(self, input_data, timestamp):
        control = super().run_step(input_data, timestamp)
        world = CarlaDataProvider.get_world()
        carla_map = CarlaDataProvider.get_map()
        ego = CarlaDataProvider.get_hero_actor()
        if self._collision_sensor is None:
            self._attach_collision_logger(world, ego)
        ego_tf = ego.get_transform()
        if self._sup_tick % LIGHT_REFRESH_TICKS == 0:
            self._refresh_stop_index(world, ego_tf.location)
        self._sup_tick += 1
        feats = compute_features(world, ego, carla_map, None, stop_index=self._stop_index)
        risks = self._risk(feats)
        base = VehicleControlCommand.from_carla(control)
        decision = self._sup.supervise(None, base, risks)
        if decision.intervened:
            control.throttle = float(decision.action.throttle)
            control.brake = float(decision.action.brake)
        if self._actor_log is not None:
            self._log_actors(world, ego, timestamp)
        light_id, light_state = self._light_ahead(ego, carla_map)
        self._log_json({
            "event": "tick", "step": self.step, "frame": world.get_snapshot().frame,
            "game_time": timestamp, "x": ego_tf.location.x, "y": ego_tf.location.y,
            "yaw": ego_tf.rotation.yaw, "features": feats, "risks": risks,
            "base": {"steer": base.steer, "throttle": base.throttle, "brake": base.brake},
            "final": {"steer": float(control.steer), "throttle": float(control.throttle),
                      "brake": float(control.brake)},
            "intervened": bool(decision.intervened), "reason": decision.reason,
            "light_id": light_id, "light_state": light_state,
        })
        return control

    def _log_actors(self, world, ego, timestamp):
        def state(a):
            tf, v, bb = a.get_transform(), a.get_velocity(), a.bounding_box
            return dict(id=a.id, type=a.type_id, role=a.attributes.get("role_name"),
                        world_matrix=tf.get_matrix(), velocity=[v.x, v.y, v.z],
                        bbox_extent=[bb.extent.x, bb.extent.y, bb.extent.z],
                        bbox_location=[bb.location.x, bb.location.y, bb.location.z])
        loc = ego.get_location()
        actors = [state(a) for a in world.get_actors()
                  if a.type_id.startswith(("vehicle.", "walker.")) and a.id != ego.id
                  and a.get_location().distance(loc) <= 100]
        self._actor_log.write(json.dumps(dict(event="sample", timestamp=timestamp,
                                              frame=world.get_snapshot().frame,
                                              ego=state(ego), actors=actors)) + "\n")

    def destroy(self):
        if self._actor_log is not None:
            self._actor_log.close()
            self._actor_log = None
        if self._collision_sensor is not None:
            self._collision_sensor.stop()
            self._collision_sensor.destroy()
            self._collision_sensor = None
        with self._log_lock:
            self._log.close()
        super().destroy()
