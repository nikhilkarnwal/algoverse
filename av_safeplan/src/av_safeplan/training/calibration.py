"""Per-hazard probability calibration and calibration diagnostics.

Fit a calibrator on the dedicated calibration split only, freeze it with
``to_dict``, and apply the frozen mapping to validation/test. Diagnostics are
reported per hazard on masked (reviewed) samples:

* ``reliability_bins`` -- equal-width bins of predicted probability with mean
  prediction, observed frequency and count (for reliability plots).
* ``expected_calibration_error`` -- count-weighted mean |frequency - confidence|.

A calibrator needs both classes in its fitting data; with one class it raises
rather than silently returning an identity map.
"""

from typing import Dict, List, Optional

import numpy as np

_EPS = 1e-6


def _clean(targets, probabilities):
    y = np.asarray(targets, dtype=float).ravel()
    p = np.asarray(probabilities, dtype=float).ravel()
    if y.shape != p.shape:
        raise ValueError("targets and probabilities must have the same length")
    if not np.all(np.isfinite(p)) or np.any((p < 0) | (p > 1)):
        raise ValueError("probabilities must be finite and in [0, 1]")
    if not np.all(np.isin(y, (0.0, 1.0))):
        raise ValueError("targets must be binary 0/1")
    return y, p


def reliability_bins(targets, probabilities, n_bins: int = 10) -> List[Dict[str, Optional[float]]]:
    y, p = _clean(targets, probabilities)
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    index = np.clip(np.digitize(p, edges[1:-1], right=True), 0, n_bins - 1)
    bins = []
    for b in range(n_bins):
        keep = index == b
        count = int(keep.sum())
        bins.append({
            "lower": float(edges[b]),
            "upper": float(edges[b + 1]),
            "count": count,
            "mean_probability": float(p[keep].mean()) if count else None,
            "observed_frequency": float(y[keep].mean()) if count else None,
        })
    return bins


def expected_calibration_error(targets, probabilities, n_bins: int = 10) -> Optional[float]:
    y, _ = _clean(targets, probabilities)
    if len(y) == 0:
        return None
    total = 0.0
    for b in reliability_bins(targets, probabilities, n_bins):
        if b["count"]:
            total += b["count"] * abs(b["observed_frequency"] - b["mean_probability"])
    return float(total / len(y))


def brier_score(targets, probabilities) -> Optional[float]:
    y, p = _clean(targets, probabilities)
    return float(np.mean((p - y) ** 2)) if len(y) else None


class PlattCalibrator:
    """Logistic recalibration on the logit of the raw probability (Platt scaling)."""

    def __init__(self, slope: float = 1.0, intercept: float = 0.0, fitted: bool = False):
        self.slope = float(slope)
        self.intercept = float(intercept)
        self.fitted = fitted

    @staticmethod
    def _logit(p):
        p = np.clip(np.asarray(p, dtype=float), _EPS, 1 - _EPS)
        return np.log(p / (1 - p))

    def fit(self, targets, probabilities) -> "PlattCalibrator":
        from sklearn.linear_model import LogisticRegression

        y, p = _clean(targets, probabilities)
        if len(np.unique(y)) < 2:
            raise ValueError("calibration split needs both positive and negative samples")
        model = LogisticRegression(C=1e6, solver="lbfgs", max_iter=1000)
        model.fit(self._logit(p).reshape(-1, 1), y)
        self.slope = float(model.coef_[0, 0])
        self.intercept = float(model.intercept_[0])
        self.fitted = True
        return self

    def transform(self, probabilities) -> np.ndarray:
        if not self.fitted:
            raise RuntimeError("calibrator must be fitted (or loaded) before use")
        z = self.slope * self._logit(probabilities) + self.intercept
        return 1.0 / (1.0 + np.exp(-z))

    def to_dict(self) -> Dict[str, float]:
        return {"method": "platt", "slope": self.slope, "intercept": self.intercept}

    @classmethod
    def from_dict(cls, data: Dict[str, float]) -> "PlattCalibrator":
        if data.get("method") != "platt":
            raise ValueError("unsupported calibrator: %r" % data.get("method"))
        return cls(data["slope"], data["intercept"], fitted=True)


def calibration_report(targets, probabilities, n_bins: int = 10) -> Dict[str, object]:
    y, p = _clean(targets, probabilities)
    return {
        "n": int(len(y)),
        "positives": int(y.sum()),
        "brier": brier_score(y, p),
        "ece": expected_calibration_error(y, p, n_bins),
        "reliability": reliability_bins(y, p, n_bins),
    }
