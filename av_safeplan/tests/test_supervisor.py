"""Unit tests for the scalar and independent safety supervisors (no CARLA needed)."""

import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from av_safeplan.policies.base import PolicyObservation, VehicleControlCommand  # noqa: E402
from av_safeplan.safety.supervisor import (  # noqa: E402
    IndependentSupervisor,
    PassthroughSupervisor,
    ScalarSupervisor,
)

OBS = PolicyObservation(frame=0, timestamp_seconds=0.0, ego={})
BASE = VehicleControlCommand(steer=0.3, throttle=0.6, brake=0.0)


def risks(collision, red_light):
    return {"p_collision": collision, "p_red_light": red_light}


class InterventionShapeTest(unittest.TestCase):
    def test_intervention_is_longitudinal_only(self):
        for sup in (ScalarSupervisor(1.0, 1.0, 0.5), IndependentSupervisor(0.5, 0.5)):
            decision = sup.supervise(OBS, BASE, risks(0.9, 0.0))
            self.assertTrue(decision.intervened)
            self.assertEqual(decision.action.steer, BASE.steer)
            self.assertEqual(decision.action.throttle, 0.0)
            self.assertEqual(decision.action.brake, 1.0)

    def test_base_brake_is_never_weakened(self):
        hard = VehicleControlCommand(steer=0.0, throttle=0.0, brake=0.9)
        decision = IndependentSupervisor(0.5, 0.5, brake=0.4).supervise(OBS, hard, risks(0.9, 0.0))
        self.assertEqual(decision.action.brake, 0.9)

    def test_no_trigger_returns_base_action(self):
        for sup in (ScalarSupervisor(1.0, 1.0, 0.5), IndependentSupervisor(0.5, 0.5)):
            decision = sup.supervise(OBS, BASE, risks(0.1, 0.1))
            self.assertFalse(decision.intervened)
            self.assertIs(decision.action, BASE)

    def test_passthrough_ignores_signals(self):
        decision = PassthroughSupervisor().supervise(OBS, BASE, {})
        self.assertFalse(decision.intervened)
        self.assertIs(decision.action, BASE)


class TriggerLogicTest(unittest.TestCase):
    def test_scalar_score_and_strict_threshold(self):
        sup = ScalarSupervisor(0.7, 0.3, threshold=0.5)
        self.assertAlmostEqual(sup.score(risks(0.5, 0.5)), 0.5)
        self.assertFalse(sup.supervise(OBS, BASE, risks(0.5, 0.5)).intervened)
        self.assertTrue(sup.supervise(OBS, BASE, risks(0.6, 0.5)).intervened)

    def test_independent_reports_which_hazard_fired(self):
        sup = IndependentSupervisor(0.5, 0.4)
        self.assertEqual(sup.supervise(OBS, BASE, risks(0.6, 0.0)).reason, "collision")
        self.assertEqual(sup.supervise(OBS, BASE, risks(0.0, 0.5)).reason, "red_light")
        self.assertEqual(sup.supervise(OBS, BASE, risks(0.6, 0.5)).reason, "collision+red_light")

    def test_scalar_masks_single_hazard_that_independent_catches(self):
        # The research question's core case: one hazard high, the other low.
        scalar = ScalarSupervisor(0.5, 0.5, threshold=0.4)
        independent = IndependentSupervisor(0.5, 0.5)
        high_collision_only = risks(0.7, 0.0)
        self.assertFalse(scalar.supervise(OBS, BASE, high_collision_only).intervened)
        self.assertTrue(independent.supervise(OBS, BASE, high_collision_only).intervened)

    def test_details_are_logged(self):
        details = ScalarSupervisor(1.0, 0.0, 0.5).supervise(OBS, BASE, risks(0.2, 0.9)).details
        self.assertEqual(details["p_collision"], 0.2)
        self.assertEqual(details["p_red_light"], 0.9)
        self.assertAlmostEqual(details["score"], 0.2)


class InputValidationTest(unittest.TestCase):
    def test_missing_signal_raises_instead_of_defaulting_safe(self):
        for sup in (ScalarSupervisor(1.0, 1.0, 0.5), IndependentSupervisor(0.5, 0.5)):
            with self.assertRaises(KeyError):
                sup.supervise(OBS, BASE, {"p_collision": 0.1})

    def test_out_of_range_or_nan_signal_raises(self):
        sup = IndependentSupervisor(0.5, 0.5)
        for bad in (-0.1, 1.1, math.nan, math.inf):
            with self.assertRaises(ValueError):
                sup.supervise(OBS, BASE, risks(bad, 0.0))

    def test_bad_constructor_arguments_raise(self):
        with self.assertRaises(ValueError):
            ScalarSupervisor(-1.0, 1.0, 0.5)
        with self.assertRaises(ValueError):
            ScalarSupervisor(0.0, 0.0, 0.5)
        with self.assertRaises(ValueError):
            IndependentSupervisor(0.5, 0.5, brake=1.5)


if __name__ == "__main__":
    unittest.main()
