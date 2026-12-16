# Two-hazard supervisor study: runbook

This is the pipeline for the controlled supervisor experiment: a CARLA Behavior Agent
base policy, two hazards (collision, red-light violation), and two ways to trigger an
emergency brake from per-hazard risk predictions:

- **scalar**: brake when `w_c * p_collision + w_r * p_red_light > tau`
- **independent**: brake when `p_collision > tau_c` or `p_red_light > tau_r`

Both supervisors use the same intervention (throttle 0, full brake, steering kept),
so they differ only in the trigger. The predictors and supervisors read simulator
state, not the policy's internals, so the same code can sit on top of any base
policy, including ORION, once its rollouts log the same per-tick fields.

The pipeline is separate from the ORION collection code and does not change it.

## What runs where

| Step | Needs CARLA | Script |
| --- | --- | --- |
| Label sanity checks | yes | `scripts/label_controls.py` |
| Collect training episodes | yes | `scripts/collect_episodes.py` |
| Train + calibrate predictors | no | `scripts/train_state_risk.py` |
| Validation sweep | yes | `scripts/make_grid.py`, `scripts/evaluate_supervisors.py` |
| Pick operating points | no | `scripts/select_operating_points.py` |
| Freeze test grid | no | `scripts/make_test_grid.py` |
| Test run | yes | `scripts/evaluate_supervisors.py` |
| Pool + analyze + figures | no | `scripts/pool_runs.py`, `scripts/analyze_closed_loop.py`, `scripts/make_figures.py` |

Unit tests need only numpy and scikit-learn:

```sh
cd av_safeplan
PYTHONPATH=src python -m unittest discover -s tests
```

## Design choices you need to know before touching the data

- **Scenario families.** `red_light` (signal held red 4-12 s), `lead_brake` (a lead
  car brakes for 2-4 s), `red_light_lead` (both). Half the episodes inject a fault
  into the base policy (`ignore_traffic_lights` or `ignore_vehicles`) so hazards
  actually happen.
- **Splits are by road, not by episode.** Each `map:road:lane` group is hashed (salt
  `av-safeplan-v1`) into train/calibration/validation/test, so no road appears in two
  splits. Town01-04 are in-distribution; Town05 is held out entirely.
- **Labels are computed, not hand-approved.** A tick is positive for a hazard if that
  hazard's first event happens within the next 2 s. Ticks after the first event are
  dropped.
- **Calibration matters for fixed thresholds.** Predictors are trained with balanced
  class weights and then Platt-calibrated on the calibration split, which keeps the
  real positive rate (about 3% of ticks). If you train on a balanced subset, fit the
  calibrator on data at the real rate, or any threshold written as a probability will
  fire far too often.
- **Paired evaluation.** `evaluate_supervisors.py` runs every condition in a grid on
  the same planned episodes, so conditions are compared episode by episode. A
  `none-repeat` condition measures the simulator's run-to-run noise.
- **Cost is time to goal, not progress.** A crash ends an episode early, so preventing
  crashes raises progress. Report time to goal on routes completed under both
  conditions.
- **Confidence intervals resample roads.** Episodes on the same road are correlated;
  `analyze_closed_loop.py` resamples whole road groups by default (`--cluster group`).

## Commands

Paths below are examples. CARLA 0.9.15 must be running on `--port`.

```sh
# 1. Collect episodes (one town per call; repeat for Town01-05)
python scripts/collect_episodes.py --map Town01 --episodes-per-family 100 \
  --p-fault 0.5 --seed 11 --output runs/campaign/Town01

# 2. Train and calibrate (writes risk_model.json, risk_model_uncalibrated.json, report.json)
python scripts/train_state_risk.py runs/campaign/Town0* --output models/v1

# 3. Validation sweep
python scripts/make_grid.py --risk-model models/v1/risk_model.json --output grid_val.json
python scripts/evaluate_supervisors.py --map Town01 --only-splits validation \
  --grid grid_val.json --output runs/val/Town01

# 4. Choose operating points on validation only, then freeze the test grid
python scripts/select_operating_points.py runs/val/Town0* --output selection/primary.json
python scripts/make_test_grid.py selection/primary.json \
  --uncalibrated-model models/v1/risk_model_uncalibrated.json --output grid_test.json

# 5. Test run (in-distribution test split; held-out Town05 on all splits)
python scripts/evaluate_supervisors.py --map Town01 --only-splits test --seed 11 \
  --grid grid_test.json --output runs/test/seed11/Town01

# 6. Pool, analyze, plot
python scripts/pool_runs.py runs/test --set indist=Town01,Town02,Town03,Town04 \
  --set town05=Town05 --output runs/test/pooled
python scripts/analyze_closed_loop.py runs/test/pooled/indist/none \
  runs/test/pooled/indist/scalar-model runs/test/pooled/indist/independent-model \
  --by family --output analysis_indist.json
python scripts/make_figures.py --selection selection/primary.json \
  --train-report models/v1/report.json --output figures/
```

Select on validation, run the frozen grid on test once, and record any change to
the selection rule before test data is seen.

## Plugging in another base policy (e.g. ORION)

The supervisor needs, per tick: the ego state, the per-hazard features in
`src/av_safeplan/experiments/features.py`, and the logged hazard events. A rollout
from another policy that writes those fields can reuse training, calibration,
selection and analysis unchanged; only the episode runner that drives the policy
differs.
