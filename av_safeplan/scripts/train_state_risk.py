#!/usr/bin/env python3
"""Train per-hazard risk predictors on privileged-state features from collected episodes.

Labels (computed by code from logged events, no manual approval step):
  y_collision(t) = 1 if a collision event occurs in (t, t + H]
  y_red_light(t) = 1 if a red_light_violation event occurs in (t, t + H]
Ticks after the episode's first hazard event are dropped (post-event state is not
a prediction target). Ticks whose horizon runs past the end of an episode without
an event are masked (censored), never labeled safe.

Splits come from the collector's location groups: fit on ``train``, calibrate
(Platt) on ``calibration`` only, report on ``validation`` (and ``test`` only with
--report-test, once thresholds are frozen). Exports a frozen JSON that
collect_episodes.py loads with --risk model.
"""

import argparse
import gzip
import json
import sys
from pathlib import Path

import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from av_safeplan.experiments.features import FEATURE_NAMES, with_derived  # noqa: E402
from av_safeplan.training.calibration import PlattCalibrator, calibration_report  # noqa: E402
from av_safeplan.experiments.risk_model import export_hazard, score_hazard  # noqa: E402

HAZARDS = {"p_collision": "collision", "p_red_light": "red_light_violation"}


def load_runs(run_dirs, horizon_s):
    data = {}
    for run in run_dirs:
        for line in (run / "episodes.jsonl").read_text().splitlines():
            ep = json.loads(line)
            if "error" in ep:
                continue
            rows = [json.loads(l) for l in gzip.open(run / "ticks" / (ep["episode_id"] + ".jsonl.gz"), "rt")]
            if not rows:
                continue
            times = np.array([r["t"] for r in rows])
            first_event = {h: None for h in HAZARDS.values()}
            for r in rows:
                for e in r["events"]:
                    if e in first_event and first_event[e] is None:
                        first_event[e] = r["t"]
            any_first = min([t for t in first_event.values() if t is not None], default=None)
            end_t = times[-1]
            for r in rows:
                t = r["t"]
                if any_first is not None and t >= any_first:
                    break
                feats = with_derived(r["features"])  # same derivation as the online path
                x = [feats[k] for k in FEATURE_NAMES]
                y, m = [], []
                for event in HAZARDS.values():
                    te = first_event[event]
                    positive = te is not None and t < te <= t + horizon_s
                    censored = (not positive) and (t + horizon_s > end_t) and te is None
                    y.append(1.0 if positive else 0.0)
                    m.append(0.0 if censored else 1.0)
                bucket = data.setdefault(ep["split"], {"X": [], "Y": [], "M": [], "ep": []})
                bucket["X"].append(x)
                bucket["Y"].append(y)
                bucket["M"].append(m)
                bucket["ep"].append(ep["episode_id"])
    return {s: {k: np.array(v) for k, v in d.items()} for s, d in data.items()}


def metrics(y, p):
    from sklearn.metrics import average_precision_score, roc_auc_score

    both = len(np.unique(y)) == 2
    report = calibration_report(y, p)
    report.update({
        "auroc": float(roc_auc_score(y, p)) if both else None,
        "average_precision": float(average_precision_score(y, p)) if both else None,
    })
    # reliability bins kept for the reliability-diagram figure
    return report


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("runs", nargs="+", type=Path)
    ap.add_argument("--horizon-s", type=float, default=2.0)
    ap.add_argument("--C", type=float, default=1.0)
    ap.add_argument("--report-test", action="store_true")
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args()

    from sklearn.linear_model import LogisticRegression

    data = load_runs(args.runs, args.horizon_s)
    for needed in ("train", "calibration"):
        if needed not in data:
            raise SystemExit("split %r has no ticks; collect more episodes" % needed)
    tr = data["train"]
    mean, std = tr["X"].mean(0), tr["X"].std(0)
    std[std < 1e-6] = 1.0

    spec = {"horizon_s": args.horizon_s, "features": list(FEATURE_NAMES), "hazards": {}}
    report = {"horizon_s": args.horizon_s, "splits": {s: int(len(d["X"])) for s, d in data.items()}, "hazards": {}}
    for j, (key, event) in enumerate(HAZARDS.items()):
        keep = tr["M"][:, j] > 0
        y = tr["Y"][keep, j]
        if len(np.unique(y)) < 2:
            raise SystemExit("train split has one class for %s (%d positives)" % (event, int(y.sum())))
        model = LogisticRegression(C=args.C, class_weight="balanced", max_iter=2000)
        model.fit((tr["X"][keep] - mean) / std, y)

        def predict(split, raw=False):
            d = data[split]
            k = d["M"][:, j] > 0
            p = model.predict_proba((d["X"][k] - mean) / std)[:, 1]
            return d["Y"][k, j], p

        yc, pc = predict("calibration")
        if len(np.unique(yc)) < 2:
            raise SystemExit("calibration split has one class for %s (%d positives of %d); collect more"
                             % (event, int(yc.sum()), len(yc)))
        calibrator = PlattCalibrator().fit(yc, pc)
        hazard_report = {}
        splits = ["train", "calibration", "validation"] + (["test"] if args.report_test else [])
        for split in splits:
            if split not in data:
                continue
            ys, ps = predict(split)
            hazard_report[split] = {
                "positives": int(ys.sum()), "n": int(len(ys)),
                "raw": metrics(ys, ps),
                "calibrated": metrics(ys, calibrator.transform(ps)),
            }
        report["hazards"][key] = hazard_report
        spec["hazards"][key] = export_hazard(
            FEATURE_NAMES, model.coef_[0], model.intercept_[0], mean, std, calibrator)
        spec.setdefault("uncalibrated", {})[key] = export_hazard(
            FEATURE_NAMES, model.coef_[0], model.intercept_[0], mean, std)
        # The exported spec must reproduce the probabilities reported above.
        yv, pv = predict("calibration")
        Xc = data["calibration"]["X"][data["calibration"]["M"][:, j] > 0]
        assert np.allclose(score_hazard(spec["hazards"][key], Xc), calibrator.transform(pv), atol=1e-9)

    args.output.mkdir(parents=True, exist_ok=True)
    (args.output / "risk_model.json").write_text(json.dumps(
        {"horizon_s": spec["horizon_s"], "hazards": spec["hazards"]}, indent=2))
    (args.output / "risk_model_uncalibrated.json").write_text(json.dumps(
        {"horizon_s": spec["horizon_s"], "hazards": spec["uncalibrated"]}, indent=2))
    (args.output / "report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
