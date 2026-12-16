"""Unit tests for calibration diagnostics and the Platt calibrator."""

import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from av_safeplan.training.calibration import (  # noqa: E402
    PlattCalibrator,
    brier_score,
    calibration_report,
    expected_calibration_error,
    reliability_bins,
)


class DiagnosticsTest(unittest.TestCase):
    def test_perfectly_calibrated_bins_have_zero_ece(self):
        # In each bin the observed frequency equals the predicted probability.
        p = np.array([0.25] * 4 + [0.75] * 4)
        y = np.array([1, 0, 0, 0, 1, 1, 1, 0])
        self.assertAlmostEqual(expected_calibration_error(y, p, n_bins=4), 0.0)

    def test_overconfident_predictions_have_known_ece(self):
        p = np.full(10, 0.9)
        y = np.array([1] * 5 + [0] * 5)
        self.assertAlmostEqual(expected_calibration_error(y, p), 0.4)

    def test_reliability_bins_cover_all_samples(self):
        rng = np.random.default_rng(0)
        p = rng.uniform(size=200)
        y = (rng.uniform(size=200) < p).astype(int)
        bins = reliability_bins(y, p, n_bins=10)
        self.assertEqual(len(bins), 10)
        self.assertEqual(sum(b["count"] for b in bins), 200)

    def test_edges_land_in_first_and_last_bins(self):
        bins = reliability_bins([0, 1], [0.0, 1.0], n_bins=5)
        self.assertEqual(bins[0]["count"], 1)
        self.assertEqual(bins[-1]["count"], 1)

    def test_brier(self):
        self.assertAlmostEqual(brier_score([1, 0], [0.8, 0.2]), 0.04)

    def test_invalid_inputs_raise(self):
        with self.assertRaises(ValueError):
            expected_calibration_error([0, 1], [0.5, 1.2])
        with self.assertRaises(ValueError):
            expected_calibration_error([0, 2], [0.5, 0.5])
        with self.assertRaises(ValueError):
            expected_calibration_error([0, 1], [0.5])

    def test_report_shape(self):
        report = calibration_report([0, 1, 1], [0.1, 0.8, 0.6])
        self.assertEqual(report["n"], 3)
        self.assertEqual(report["positives"], 2)
        self.assertIn("ece", report)


class PlattCalibratorTest(unittest.TestCase):
    def setUp(self):
        rng = np.random.default_rng(1)
        true_p = rng.uniform(0.02, 0.98, size=4000)
        self.y = (rng.uniform(size=true_p.size) < true_p).astype(int)
        # Overconfident raw model: logit stretched by 3x.
        logit = np.log(true_p / (1 - true_p)) * 3.0
        self.raw = 1 / (1 + np.exp(-logit))

    def test_calibration_reduces_ece(self):
        cal = PlattCalibrator().fit(self.y, self.raw)
        before = expected_calibration_error(self.y, self.raw)
        after = expected_calibration_error(self.y, cal.transform(self.raw))
        self.assertLess(after, before / 2)
        self.assertAlmostEqual(cal.slope, 1 / 3, delta=0.05)

    def test_round_trip_freezes_mapping(self):
        cal = PlattCalibrator().fit(self.y, self.raw)
        frozen = PlattCalibrator.from_dict(cal.to_dict())
        np.testing.assert_allclose(frozen.transform(self.raw), cal.transform(self.raw))

    def test_single_class_fit_raises(self):
        with self.assertRaises(ValueError):
            PlattCalibrator().fit([0, 0, 0], [0.1, 0.2, 0.3])

    def test_unfitted_transform_raises(self):
        with self.assertRaises(RuntimeError):
            PlattCalibrator().transform([0.5])


if __name__ == "__main__":
    unittest.main()
