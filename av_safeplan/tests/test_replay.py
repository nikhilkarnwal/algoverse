"""Offline feature replay from logged actor telemetry (no CARLA needed)."""
import math
import sys
import types
import unittest

if "carla" not in sys.modules:  # compute_features imports carla only for light states
    stub = types.ModuleType("carla")
    stub.TrafficLightState = types.SimpleNamespace(Red="Red", Yellow="Yellow", Green="Green")
    sys.modules["carla"] = stub

from av_safeplan.experiments.features import NO_ACTOR_DISTANCE, NO_TTC  # noqa: E402
from av_safeplan.experiments.replay import (  # noqa: E402
    assign_collisions, episode_ticks, replay_samples, transform_from_matrix)


def carla_matrix(x, y, z, yaw, pitch=0.0, roll=0.0):
    """carla.Transform.get_matrix() (LibCarla geom/Transform.h)."""
    cy, sy = math.cos(math.radians(yaw)), math.sin(math.radians(yaw))
    cr, sr = math.cos(math.radians(roll)), math.sin(math.radians(roll))
    cp, sp = math.cos(math.radians(pitch)), math.sin(math.radians(pitch))
    return [[cp * cy, cy * sp * sr - sy * cr, -cy * sp * cr - sy * sr, x],
            [cp * sy, sy * sp * sr + cy * cr, -sy * sp * cr + cy * sr, y],
            [sp, -cp * sr, cp * cr, z],
            [0.0, 0.0, 0.0, 1.0]]


class Waypoint:
    def __init__(self, road_id, lane_id, is_junction):
        self.road_id, self.lane_id, self.is_junction = road_id, lane_id, is_junction


class StraightRoadMap:
    """Road 1 along +x: lane -1 is y in [-3.5, 0), lane 1 (oncoming) y in [0, 3.5).
    x in [100, 120] is a junction. Road 2 runs along +y at x > 200."""

    def get_waypoint(self, loc):
        if loc.x > 200:
            return Waypoint(2, -1, False)
        return Waypoint(1, -1 if loc.y < 0 else 1, 100 <= loc.x <= 120)


def state(id_, x, y, yaw, vx=0.0, vy=0.0, type_="vehicle.tesla.model3", ext=(2.4, 1.0, 0.8)):
    return dict(id=id_, type=type_, role=None, world_matrix=carla_matrix(x, y, 0.0, yaw),
                velocity=[vx, vy, 0.0], bbox_extent=list(ext), bbox_location=[0, 0, 0.8])


def sample(frame, t, ego, actors=()):
    return dict(event="sample", frame=frame, timestamp=t, ego=ego, actors=list(actors))


class TransformTest(unittest.TestCase):
    def test_location_and_yaw_from_matrix(self):
        tf = transform_from_matrix(carla_matrix(12.0, -3.0, 0.5, yaw=-150.0, pitch=4.0, roll=2.0))
        self.assertAlmostEqual(tf.location.x, 12.0)
        self.assertAlmostEqual(tf.location.y, -3.0)
        self.assertAlmostEqual(tf.location.z, 0.5)
        self.assertAlmostEqual(tf.rotation.yaw, -150.0)


class ReplayFeatureTest(unittest.TestCase):
    def setUp(self):
        self.map = StraightRoadMap()

    def features(self, ego, actors=(), prev=None):
        samples = ([prev] if prev else []) + [sample(10, 1.05, ego, actors)]
        return replay_samples(samples, self.map)[-1]

    def test_same_lane_lead(self):
        f = self.features(state(1, 0, -1.7, 0, vx=10.0), [state(2, 20, -1.7, 0, vx=4.0)])
        self.assertEqual(f["lead_present"], 1.0)
        self.assertAlmostEqual(f["lead_gap"], 20 - 2.4 - 2.4)
        self.assertAlmostEqual(f["lead_speed"], 4.0)
        self.assertAlmostEqual(f["lead_rel_speed"], 6.0)
        self.assertAlmostEqual(f["lead_ttc"], (20 - 4.8) / 6.0)

    def test_heading_is_respected(self):
        # Ego on road 2 heading +y; a car 15 m ahead along +y, and one 15 m "ahead" along +x.
        f = self.features(state(1, 210, 0, 90, vy=8.0),
                          [state(2, 210, 15, 90, vy=8.0), state(3, 225, 0, 90)])
        self.assertEqual(f["lead_present"], 1.0)
        self.assertAlmostEqual(f["lead_gap"], 15 - 4.8)
        self.assertAlmostEqual(f["lead_speed"], 8.0)
        self.assertEqual(f["lead_ttc"], NO_TTC)

    def test_other_lane_and_walkers_ignored_outside_junction(self):
        f = self.features(state(1, 0, -1.7, 0, vx=10.0),
                          [state(2, 20, 1.2, 180, vx=-10.0),
                           state(3, 10, -1.7, 0, type_="walker.pedestrian.0001", ext=(0.3, 0.3, 0.9))])
        self.assertEqual(f["lead_present"], 0.0)
        self.assertEqual(f["lead_gap"], NO_ACTOR_DISTANCE)

    def test_oncoming_car_in_junction_counts_as_lead(self):
        # Documented behaviour of the junction rule in features.py.
        f = self.features(state(1, 104, -1.7, 0, vx=3.0), [state(2, 112, 0.5, 180, vx=-9.0)])
        self.assertEqual(f["lead_present"], 1.0)
        self.assertAlmostEqual(f["lead_speed"], -9.0)
        self.assertAlmostEqual(f["lead_rel_speed"], 12.0)

    def test_acceleration_from_logged_velocity(self):
        prev = sample(9, 1.0, state(1, 0, -1.7, 0, vx=5.0))
        f = self.features(state(1, 0.3, -1.7, 0, vx=6.0), prev=prev)
        self.assertAlmostEqual(f["ego_accel_long"], 20.0)
        self.assertAlmostEqual(f["ego_speed"], 6.0)
        first = replay_samples([prev], self.map)[0]
        self.assertEqual(first["ego_accel_long"], 0.0)

    def test_lights_always_absent(self):
        f = self.features(state(1, 0, -1.7, 0, vx=10.0))
        self.assertEqual(f["light_present"], 0.0)
        self.assertEqual(f["stop_dist"], NO_ACTOR_DISTANCE)
        self.assertEqual(f["required_decel"], 0.0)


class CollisionLabelTest(unittest.TestCase):
    def test_collision_goes_to_first_sample_at_or_after_its_frame(self):
        samples = [sample(f, f * 0.05, state(1, 0, -1.7, 0)) for f in (100, 101, 102)]
        hits = assign_collisions(samples, [dict(frame=101, other_type="vehicle.a"),
                                           dict(frame=99, other_type="static.guardrail"),
                                           dict(frame=150, other_type="vehicle.b")])
        self.assertEqual([len(h) for h in hits], [1, 1, 1])
        self.assertEqual(hits[0][0]["other_type"], "static.guardrail")
        self.assertEqual(hits[2][0]["other_type"], "vehicle.b")

    def test_episode_ticks_layout(self):
        samples = [sample(100 + i, 2.0 + 0.05 * i, state(1, i, -1.7, 0, vx=5.0)) for i in range(3)]
        ticks = episode_ticks(samples, [dict(frame=102, other_type="vehicle.a")], StraightRoadMap())
        self.assertEqual([t["tick"] for t in ticks], [0, 1, 2])
        self.assertEqual([t["t"] for t in ticks], [0.0, 0.05, 0.1])
        self.assertEqual([t["events"] for t in ticks], [[], [], ["collision"]])
        self.assertEqual(sorted(ticks[0]["features"]), sorted(ticks[1]["features"]))


if __name__ == "__main__":
    unittest.main()
