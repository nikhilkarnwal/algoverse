import importlib.util
import unittest
from pathlib import Path

import numpy as np

_spec = importlib.util.spec_from_file_location(
    "analyze_closed_loop", Path(__file__).resolve().parents[1] / "scripts" / "analyze_closed_loop.py")
acl = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(acl)


class ClusterBootstrapTest(unittest.TestCase):
    def test_cluster_ci_wider_on_correlated_episodes(self):
        # 10 roads x 50 episodes; the paired difference is constant within a road.
        rng = np.random.default_rng(0)
        road_effect = rng.normal(0, 1, 10)
        groups = np.repeat(np.arange(10), 50)
        a, b = np.zeros(500), road_effect[groups]
        _, lo_e, hi_e = acl.paired_ci(a, b, acl.boot_weights(None, 2000, np.random.default_rng(1))(500))
        _, lo_c, hi_c = acl.paired_ci(a, b, acl.boot_weights(list(groups), 2000, np.random.default_rng(1))(500))
        self.assertGreater(hi_c - lo_c, 3 * (hi_e - lo_e))

    def test_nan_pairs_dropped(self):
        a = np.array([1.0, 2.0, np.nan, 4.0])
        b = np.array([2.0, 3.0, 5.0, np.nan])
        d, lo, hi = acl.paired_ci(a, b, acl.boot_weights(None, 500, np.random.default_rng(0))(4))
        self.assertAlmostEqual(d, 1.0)
        self.assertAlmostEqual(lo, 1.0)
        self.assertAlmostEqual(hi, 1.0)


class LabelTest(unittest.TestCase):
    def test_uncalibrated_distinguished(self):
        base = {"supervisor": "scalar", "risk": "model", "w_c": 0.5, "w_r": 0.5, "tau": 0.1}
        cal = acl.label(Path("x"), dict(base, risk_model="/m/risk_model.json"))
        uncal = acl.label(Path("x"), dict(base, risk_model="/m/risk_model_uncalibrated.json"))
        self.assertNotEqual(cal, uncal)
        self.assertIn("uncal", uncal)


if __name__ == "__main__":
    unittest.main()
