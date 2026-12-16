# Supervisors on ORION

Code to put the two-hazard supervisors (scalar score vs. independent per-hazard thresholds,
`av_safeplan.safety.supervisor`) on top of frozen ORION in the Bench2Drive evaluator, and to
rebuild the supervisor features offline from logged ORION episodes.

## Closed loop (Colab, one L4)

ORION's `run_step` runs unchanged. After each step `orion_supervised_agent.py` computes the
14 privileged-state features (`av_safeplan.experiments.features`), scores them with a risk
model, and if the trigger fires sets throttle 0 and brake `SUP_BRAKE`, keeping ORION's steering.
`SUPERVISOR=none` logs features and risks without touching the control.

Layout the scripts expect (all under `/content`):

| path | what |
|---|---|
| `/content/av_safeplan/external/carla-0.9.15` | CARLA from `scripts/setup_colab.sh`, plus the Town12 asset package |
| `/content/orion/src/{Orion,Bench2Drive}` | pinned sources, `fetch_sources.sh` |
| `/content/orion/mamba/envs/orion` | ORION runtime, `build_orion_env.sh` (copy `docs/data/orion-dependencies-freeze.txt` and `docs/data/orion-checkpoint-loader-compatibility.patch` to `/content/orion/` first) |
| `/content/orion/models` | `Orion.pth` and `pretrain_qformer/` (`scripts/orion/download_orion_assets.py`) |
| `/content/orion/supervised/` | `orion_supervised_agent.py` and `models_v1/risk_model.json` |
| `/content/orion/av_safeplan_src` | a copy of `av_safeplan/src` |

Order: `fetch_sources.sh`, `build_orion_env.sh`, `enable_gpu_vulkan_colab.sh` (hardware
Vulkan for CARLA), then

```
run_orion_route.sh ROUTE_ID [PORT] [native|none|scalar|independent]
run_orion_queue.sh QUEUE_FILE          # lines "ROUTE VARIANT"; resumable
summarize_orion_runs.py /content/orion/runs
```

`run_orion_route.sh` sets the operating points through `SUP_W_C SUP_W_R SUP_TAU` (scalar) and
`SUP_TAU_C SUP_TAU_R` (independent); edit them there. Each run writes `simulation_results.json`
(official scores), `supervisor_ticks.jsonl` (features, risks, base and final control per tick,
collision-sensor events) and `actors.jsonl` (ego and nearby actors, same format as the
baseline24 agent).

Notes from running it:
- Town12 needs the hero actor's `role_name=hero` (the evaluator sets it).
- Runs are about 7 minutes of loading plus 1.3 to 1.6 s per tick on an L4. Bench2Drive stops a
  route at 4000 ticks (`Failed - TickRuntime`), so a stalled route takes about 105 minutes.
  The route timeout is 300 s of game time; keep the wall-clock `timeout` above 3 hours.
- ORION is not deterministic run to run (GPU inference), so the same route under two
  variants is not a paired counterfactual. Compare variants with repeats per route.

## Offline replay of logged episodes

`replay_orion_features.py` turns episodes logged by `scripts/orion/orion_merge_batch/baseline24_agent.py`
(`actors.jsonl`, `collisions.jsonl`) into tick files in the `collect_episodes.py` layout, so the
existing training and evaluation scripts can read them:

```
PYTHONPATH=src scripts/orion_supervisor/replay_orion_features.py --xodr Town12.xodr --out OUT EPISODE_DIR ...
```

It calls `compute_features` itself on the logged states (`av_safeplan.experiments.replay`), with a
`carla.Map` built from the OpenDRIVE file, so no server is needed (the `carla` 0.9.15 wheel is
Linux only). Differences from an online run:

- Traffic-light state is not logged, so the light features are always "no light". Only the
  collision predictor can be trained or evaluated on these episodes.
- `ego_accel_long` is a backward difference of the logged velocity instead of
  `get_acceleration()`.
- Collision labels are every collision-sensor callback (any other actor), attached to the first
  logged tick at or after the collision frame, as in the Behavior Agent episodes. The tick record
  keeps the other actor's type so vehicle-only labels are one filter away.

To check the replay against online features on the same ticks, run any supervised variant
(it logs both) and then

```
PYTHONPATH=src scripts/orion_supervisor/replay_orion_features.py --xodr Town12.xodr --check-online RUN_DIR
```

which prints the largest per-feature difference and exits non-zero if a lead or speed feature
differs by more than 1e-3.

Score replayed episodes with a frozen risk model:

```
PYTHONPATH=src scripts/orion_supervisor/analyze_replay.py OUT models_v1/risk_model.json REPORT_DIR
```

It labels each tick with "vehicle contact within the model's horizon" (ticks after the first
contact of any kind dropped, the last horizon of contact-free episodes dropped) and writes
`report.json` and `per_episode.csv`: AUROC of p_collision with episode and route bootstrap
intervals, speed and TTC baselines, a within-episode shuffle control, event recall and firing
rate at the frozen operating points and at matched firing budgets, a speed-only trigger at the
same budgets, and the model's firings shifted in time inside each episode as a timing control.
Light state is not logged, so the red-light half cannot be tested on these episodes.

## Analysis

- `analyze_pilot.py`: checks and summaries for a set of closed-loop runs (hook integrity,
  run-to-run divergence, braking effect, open-loop firing rates against the Behavior Agent data,
  feature shift, timelines around infractions, oncoming-traffic share of collision risk).
- `../trigger_geometry.py`: on Behavior Agent test ticks, splits every tick where the scalar and
  independent triggers disagree into "boundary shape" and "threshold allocation".
