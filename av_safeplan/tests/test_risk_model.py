import json
import tempfile
import unittest
from pathlib import Path

import numpy as np

from av_safeplan.experiments.risk_model import export_hazard, load_risk_model, score_hazard
from av_safeplan.training.calibration import PlattCalibrator


class RiskModelParityTest(unittest.TestCase):
    """Offline scoring (sklearn + calibrator) must equal the exported online scorer."""

    def setUp(self):
        from sklearn.linear_model import LogisticRegression

        rng = np.random.default_rng(0)
        self.X = rng.normal(size=(400, 3)) * [1.0, 5.0, 0.2] + [0.0, 10.0, 1.0]
        y = (self.X[:, 0] + 0.1 * self.X[:, 1] + rng.normal(size=400) > 1.0).astype(float)
        self.mean, self.std = self.X.mean(0), self.X.std(0)
        self.model = LogisticRegression(class_weight="balanced").fit((self.X - self.mean) / self.std, y)
        self.raw = self.model.predict_proba((self.X - self.mean) / self.std)[:, 1]
        self.cal = PlattCalibrator().fit(y, self.raw)
        self.names = ("a", "b", "c")

    def test_uncalibrated_matches_sklearn(self):
        spec = export_hazard(self.names, self.model.coef_[0], self.model.intercept_[0], self.mean, self.std)
        np.testing.assert_allclose(score_hazard(spec, self.X), self.raw, atol=1e-10)

    def test_calibrated_matches_calibrator(self):
        spec = export_hazard(self.names, self.model.coef_[0], self.model.intercept_[0],
                             self.mean, self.std, self.cal)
        np.testing.assert_allclose(score_hazard(spec, self.X), self.cal.transform(self.raw), atol=1e-10)

    def test_loaded_scorer_reads_features_by_name(self):
        spec = export_hazard(self.names, self.model.coef_[0], self.model.intercept_[0],
                             self.mean, self.std, self.cal)
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "m.json"
            path.write_text(json.dumps({"hazards": {"p_collision": spec}}))
            score = load_risk_model(path)
            row = {"c": self.X[7, 2], "a": self.X[7, 0], "b": self.X[7, 1], "extra": 123.0}
            self.assertAlmostEqual(score(row)["p_collision"], self.cal.transform(self.raw[7:8])[0], places=10)


if __name__ == "__main__":
    unittest.main()


class DerivedFeatureTest(unittest.TestCase):
    def test_required_decel_spikes_at_line_and_is_zero_when_stopped(self):
        from av_safeplan.experiments.features import required_decel

        self.assertGreater(required_decel(3.0, 0.3, 1.0), 10.0)   # moving at the line: not safe
        self.assertEqual(required_decel(0.0, 0.3, 1.0), 0.0)       # stopped at the line
        self.assertEqual(required_decel(8.0, 20.0, 0.0), 0.0)      # no light ahead
        self.assertAlmostEqual(required_decel(8.0, 16.0, 1.0), 2.0)
