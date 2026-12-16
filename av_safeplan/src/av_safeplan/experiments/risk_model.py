"""Frozen per-hazard risk models: one export format, one scoring path.

train_state_risk.py writes the JSON with ``export_hazard``; the closed-loop
collector scores live features with ``load_risk_model``. Both paths go through
``score_hazard`` so the numbers reported offline are the numbers the supervisor
sees online (checked by tests/test_risk_model.py).
"""

import json
from pathlib import Path
from typing import Callable, Dict, Mapping

import numpy as np

from av_safeplan.training.calibration import PlattCalibrator


def export_hazard(features, coef, intercept, mean, std, calibrator=None) -> Dict:
    spec = {
        "features": list(features),
        "coef": [float(c) for c in coef],
        "intercept": float(intercept),
        "mean": [float(m) for m in mean],
        "std": [float(s) for s in std],
    }
    if calibrator is not None:
        spec["calibration"] = calibrator.to_dict()
    return spec


def score_hazard(spec: Mapping, X) -> np.ndarray:
    """Probability for each row of X (n x len(features)), calibrated if the spec says so."""
    X = np.atleast_2d(np.asarray(X, dtype=float))
    z = (X - np.asarray(spec["mean"])) / np.asarray(spec["std"]) @ np.asarray(spec["coef"]) + spec["intercept"]
    p = 1.0 / (1.0 + np.exp(-np.clip(z, -50.0, 50.0)))
    if spec.get("calibration"):
        p = PlattCalibrator.from_dict(spec["calibration"]).transform(p)
    return p


def load_risk_model(path) -> Callable[[Mapping[str, float]], Dict[str, float]]:
    hazards = json.loads(Path(path).read_text())["hazards"]

    def score(features: Mapping[str, float]) -> Dict[str, float]:
        return {
            key: float(score_hazard(spec, [[features[name] for name in spec["features"]]])[0])
            for key, spec in hazards.items()
        }

    return score
