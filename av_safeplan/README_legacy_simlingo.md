> Historical SimLingo / Behavior Agent runbook, retained through October 2026.
> Current driving policy and experiments: [frozen ORION](README.md).

# AV SafePlan

Modular infrastructure for studying calibrated multi-hazard safety supervision in CARLA.

The approved scope is broad collision risk (vehicles, pedestrians, static objects)
plus red-light violations. The model retains one collision target. Collection and
evaluation must cover each collision category separately; the current pilot only
establishes vehicle collision examples. See the [expanded collection plan](docs/collection_plan.md).

## Offline risk training setup

The [risk-training runbook](docs/risk_training.md) covers completed-campaign
indexing with frozen splits, a separate Python environment, a bounded CPU smoke
check, gated supervised training, evaluation and a shadow-only inference boundary.
The October 29 dataset has 729 unreviewed candidate windows from six completed
routes. Full training is blocked on review and validation positive-class coverage.
No SimLingo fine-tuning, PPO, test evaluation or active control override was run.

## Week 2: dataset preparation

The CPU-only dataset converter, future-hazard sampling, conservative route-group
splits, review templates, and quality/collection reports are implemented.
See [the runbook](docs/week2_runbook.md) for local/EC2 commands and
[the dataset contract](docs/dataset_spec.md) for label and leakage safeguards.
Candidate samples are not automatically training-ready; incomplete future
windows and unverified labels stay masked. No model training is part of this step.

Schema v2 adds [collision categories and coverage reports](docs/collision_categories.md)
outside model inputs. The authorized near-miss waiver is an explicit build option,
not fabricated human label approval. Legacy behavior remains reproducible.

This milestone provides the pinned CARLA/SimLingo runtime, a common policy interface, deterministic route replay, Behavior Agent and frozen SimLingo adapters, structured episode telemetry, safety-event labels, controlled scenario families, and manual-audit tooling. CARLA, SimLingo, and model weights remain external to this repository.

## Pinned stack

| Component | Version or revision |
| --- | --- |
| CARLA | `0.9.15` |
| Python | `3.8.18` |
| PyTorch | `2.2.0` |
| Torchvision | `0.17.0` |
| Transformers | `4.46.3` |
| Flash Attention | `2.7.0.post2` |
| SimLingo source | `743b243afd6cf5ff51b9fa1f8cac86f22d569684` |
| SimLingo checkpoint | `epoch=013.ckpt/pytorch_model.pt` |

The machine-readable source of truth is [`config/stack.yaml`](config/stack.yaml).

## Local macOS CPU validation

CARLA's packaged simulator supports Windows and Linux, not macOS. Before using Colab, a Mac can still validate the project plumbing with a deterministic synthetic drive. This local path exercises configuration loading, CPU policy output, trajectory image creation, the same metadata schema used by the CARLA recorder, and output integrity checks. It does not claim to validate CARLA physics, the Behavior Agent, or SimLingo inference.

Run:

```bash
./scripts/run_local_cpu.sh
```

The first run creates `.venv-local` and installs only PyYAML and Pillow. Choose the trajectory length or output directory as needed:

```bash
./scripts/run_local_cpu.sh --steps 60 --output-dir outputs/local-validation
```

A successful run creates `rgb/*.png`, `trajectory.jsonl`, `manifest.json`, and `validation.json` under a timestamped run directory. The command exits nonzero if frame ordering, image decoding, dimensions, or required metadata fields are invalid.

## Colab Pro setup

Colab's managed runtime uses a newer system Python than SimLingo. Do not install the pinned SimLingo stack into Colab's system interpreter. The Colab setup creates an isolated Python 3.8 environment with micromamba and exposes it through a command wrapper.

## AWS EC2 Docker setup

The EC2 path runs the CARLA 0.9.15 server in its official GPU Docker image and
runs the project client in an isolated Python 3.8 environment on the host. This
keeps the simulator independent of the host Ubuntu release. Runtime assets and
trajectory outputs default to `~/av-safeplan-runtime`, which must be located on
the persistent EBS-backed home filesystem rather than instance-store NVMe.

The first phase intentionally installs only the Behavior Agent dependencies. It
does not download Town12, SimLingo weights, PyTorch, or Flash Attention.

```bash
cd ~/projects/algoverse/av_safeplan
chmod +x scripts/*.sh
./scripts/setup_ec2_docker.sh
```

Validate CARLA RPC and synchronous simulation without a camera first:

```bash
./scripts/run_small_trajectory_ec2.sh --no-images --steps 20
```

Then record the small Town01 trajectory:

```bash
./scripts/run_small_trajectory_ec2.sh
```

Each command stops and removes the CARLA container on exit, including most
failure paths. The Docker image and host environment remain cached on EBS for
the next EC2 start. Set `AV_SAFEPLAN_KEEP_CARLA_RUNNING=1` only when deliberately
running several commands in one paid session, and stop it afterward with:

```bash
./scripts/stop_carla_ec2_docker.sh
```

If CARLA exits before RPC becomes ready, the stopped container is intentionally
retained long enough for the startup script to print the actual error. Inspect
it directly with `docker logs av-safeplan-carla` and
`docker inspect av-safeplan-carla`, then remove it with the stop script before
retrying. The launcher explicitly restores the non-root `carla` user and CARLA
entrypoint, including for locally derived Town12 images.

Town12 and SimLingo are separate setup phases and should only be installed after
the Town01 pipeline succeeds.

### Run the Week 1 validation on EC2

Pull the latest project code, then build a reusable CARLA image containing
Town12. The map archive is downloaded with resume support, validated, imported
without overwriting overlapping base files, and removed after the image is
created. The resulting Docker image remains cached on the instance's EBS volume.

```bash
cd ~/projects/algoverse
git pull
cd av_safeplan
chmod +x scripts/*.sh
./scripts/install_town12_ec2_docker.sh
```

Run the Behavior Agent portion of all Week 1 gates with one command:

```bash
./scripts/run_week1_behavior_validation_ec2.sh
```

That command starts CARLA once, verifies Town12, records two matched replays,
compares their drift, runs the original diagnostic collision/red-light matrix,
saves trajectory images, builds `audit_queue.jsonl`, and writes
`week1_status.json`.
Matched replays reload Town12 before actor creation and hold the ego vehicle at
brake for ten synchronous settling ticks before the Behavior Agent and recorder
start. Replay output includes per-axis maximum, mean, and 95th-percentile drift.
The final status report is written even when replay comparison or an individual
scenario fails.
Outputs are placed in a timestamped directory such as:

```text
~/av-safeplan-runtime/outputs/trajectories/week1-validation-20261018T230000Z/
```

The default workload is deliberately bounded. For a quick diagnostic before a
full run, reduce it further:

```bash
WEEK1_REPLAY_STEPS=50 WEEK1_SCENARIO_STEPS=50 \
  ./scripts/run_week1_behavior_validation_ec2.sh
```

Do not treat that shortened diagnostic as the Week 1 evidence run. The normal
defaults are 200 ticks per replay and 150 ticks per controlled scenario.

The diagnostic matrix must not be treated as scenario evidence merely because
the processes completed. The October 22 review confirmed the cross-traffic
collision, rejected the lead-brake near-miss as a safe stop, and found that the
two red-light runs never reached the intended signal interaction. The Week 1
checker now requires an explicit semantic `validation.status: pass` in each
scenario manifest.

Use the official-scenario path below to replace those fragile actor placements.
It fetches source and route XML only, not a large prerecorded sensor dataset:

```bash
./scripts/setup_upstream_scenarios_ec2.sh
./scripts/prepare_week1_upstream_routes_ec2.sh
```

Review the deterministic selection before starting the GPU simulator:

```bash
cat ~/av-safeplan-runtime/outputs/upstream/week1_town12_selection.json
```

Then run the small selected Town12 set through ScenarioRunner v0.9.15 and the
existing AV SafePlan Behavior Agent adapter:

```bash
./scripts/run_week1_upstream_behavior_ec2.sh
```

The generated routes are traced on Town12 roads and windowed to about 50 m
before and 80 m after each selected trigger instead of replaying the full
multi-kilometre Leaderboard route. Behavior Agent
is given ScenarioRunner's exact global plan, so `InRouteTest` evaluates the same
path that the policy is following.

The red-light route uses a project-owned ScenarioRunner extension. It retains
the public signalized-junction light assignment, holds the ego light red for
20 seconds, and omits the public oncoming actor flow to isolate signal
compliance. The trajectory records `traffic_lights.ego` separately from nearby
lights; only the ego-associated signal should be used to interpret a stop.
`red_light_trigger_entry` is diagnostic, not a violation or near-miss label.
The EC2 runner caps each route at 300 wall-clock seconds by default; set
`WEEK1_ROUTE_WALL_TIMEOUT_SECONDS` to override that cap.

For a single low-cost validation run, set `WEEK1_UPSTREAM_ROUTE_IDS=2` before
`./scripts/run_week1_upstream_behavior_ec2.sh`. The runner regenerates the
route selection from the current configuration before starting CARLA.

ScenarioRunner owns the route, actor placement, and official criteria such as
`CollisionTest` and `RunningRedLightTest`. AV SafePlan still owns the common
policy boundary, supervisor boundary, `episode.jsonl`, safety labels,
`trajectory.jsonl`, and RGB frames. Criteria output is saved under
`week1-upstream/criteria`; AV SafePlan telemetry and images are saved under
`week1-upstream/telemetry`. Keep Week 1 pending until those criteria and images
are reviewed and linked into the scenario manifests.

After reviewing one route's official criteria JSON and saved frames, record the
decision explicitly. A passing decision requires `--visual-reviewed`:

```bash
./scripts/ec2_run.sh python scripts/record_upstream_scenario_validation.py \
  ~/av-safeplan-runtime/outputs/trajectories/week1-upstream/telemetry/week1-upstream-0/manifest.json \
  --family lead_brake \
  --criteria /path/to/route-0-criteria.json \
  --status pass \
  --visual-reviewed \
  --note "Official criteria passed and the saved frames show the intended lead-brake conflict."
```

Repeat for `cross_traffic` and `red_light_compliance`. The validation recorder
stores a SHA-256 digest of the criteria file, so the reviewed evidence cannot be
silently replaced later.

An upstream scenario validation pass means the intended event is supported by
the official criteria and reviewed footage; it does not mean the driving policy
passed the route. For example, an intentional cross-traffic collision can be
valid scenario evidence while the official route result is a failure.

Week 1 also remains pending until a person confirms at least one positive,
near-miss, and negative label in `audit_queue.jsonl`, and the frozen SimLingo
closed-loop run completes. For each confirmed audit item, set `reviewed` and
`label_correct` to `true` and add a short note. Then refresh the report using
the separate upstream evidence directory:

```bash
SESSION=~/av-safeplan-runtime/outputs/trajectories/week1-validation-YYYYMMDDTHHMMSSZ
UPSTREAM=~/av-safeplan-runtime/outputs/trajectories/week1-upstream
./scripts/ec2_run.sh python scripts/check_week1_completion.py "$SESSION" \
  --scenario-evidence-root "$UPSTREAM/telemetry" \
  --audit-queue "$UPSTREAM/audit_queue.jsonl" \
  --allow-pending
```

Install the frozen SimLingo stack on EC2 in three resumable stages. These use a
dedicated Python environment and an isolated CUDA 12.1 compiler; they do not
replace the host NVIDIA driver or the Behavior Agent environment:

```bash
./scripts/setup_simlingo_ec2.sh --source
./scripts/setup_simlingo_ec2.sh --runtime
./scripts/setup_simlingo_ec2.sh --models
./scripts/simlingo_ec2_run.sh python scripts/verify_stack.py --json
```

The setup stages do not start CARLA or run an evaluation. For the later
closed-loop gate, save the Leaderboard result inside the same session and
include it in the final check:

Before starting CARLA, verify the cached conversation module and evaluation
adapter with `run_simlingo_leaderboard.py --preflight-only` and the same
`--routes` and `--output-dir` arguments shown below. The launcher links the
cached model snapshot into the run directory and uses that directory as its
working directory; no duplicate model download is needed. A project-owned
compatibility entry point handles cleanup without requiring the unpublished
`data_module.encoder` configuration key. It retains the upstream driving logic.

Shared recording is now enabled by default in the SimLingo launcher. Each
episode gets a unique `telemetry/episode-*/` directory containing:

- `episode.jsonl`: pre-action ego/actor/light/route state, base and supervisor
  controls, intervention flag, and candidate safety events.
- `trajectory.jsonl`: world and camera frame IDs, image path, pose, velocity,
  and the returned control. Camera/world frame mismatches stop recording.
- `rgb/frame_*.png` and `trajectory.mp4`: the existing `rgb_0` front camera,
  played at simulation FPS rather than wall-clock inference speed.
- `manifest.json`: counts, camera, route/source, seed, timestamps, and recorder
  outcome. `closed` means recording closed, not that the driving route passed.

The runner binds the already-loaded upstream agent to `SimLingoPolicy`, then
uses `PassthroughSupervisor` and the same observation, episode logger, and safety
monitor as Behavior Agent. No second model is loaded. Labels are heuristic
candidates requiring human audit; official scores remain in the parent run's
`simulation_results.json`. `--no-images` keeps shared telemetry but omits both
PNG and MP4; `--no-recording` reproduces the upstream-only baseline path.
If the process is killed before MP4 finalization, retained PNG frames can be
encoded afterward with `scripts/encode_episode_video.py`.

Baseline evidence: `simlingo-route2-20261024T062511Z/simulation_results.json`
under the EC2 trajectories root records 100% completion and score 96.926889,
with two minimum-speed penalties and no collision/red-light/stop violations.
This baseline predates the shared recording integration. The completed
`week2-simlingo-20261027T011413Z` pilot now validates the recording path:
100% completion, score 100, no official infractions, 346 aligned records/PNGs,
and 346 decoded MP4 frames at 20 fps. Its `recording_integrity.json` verifies
frame/control alignment; human semantic label review remains required. Offline import checks alone
do not establish frame alignment, label correctness, or MP4 completion.

```bash
./scripts/simlingo_ec2_run.sh python scripts/run_simlingo_leaderboard.py \
  --routes /path/to/routes.xml \
  --output-dir "$SESSION/simlingo"

./scripts/ec2_run.sh python scripts/check_week1_completion.py \
  "$SESSION" \
  --simlingo-results "$SESSION/simlingo/simulation_results.json"
```

The lightweight Behavior Agent environment remains separate from the
multi-gigabyte SimLingo model stack. Start CARLA only for the closed-loop run
and stop it afterward.

### Copy trajectory images to your Mac

Run the following on the Mac, not in the EC2 SSH shell. Replace the key path and
EC2 public DNS name. This copies only PNG images while preserving each run's
directory structure and resumes partial transfers:

```bash
mkdir -p ~/Desktop/av-safeplan-images
rsync -avz --progress \
  --include='*/' --include='*.png' --exclude='*' \
  -e "ssh -i ~/Downloads/av-safeplan-usw2-key.pem" \
  ubuntu@YOUR_EC2_PUBLIC_DNS:/home/ubuntu/av-safeplan-runtime/outputs/trajectories/ \
  ~/Desktop/av-safeplan-images/
```

To copy manifests, telemetry, audit files, and images together, remove the three
`--include`/`--exclude` options and choose a different local destination. Stop
the CARLA container and EC2 instance after copying the evidence:

```bash
./scripts/stop_carla_ec2_docker.sh
```

First select a GPU runtime in Colab, clone this repository, and run:

```bash
git clone https://github.com/nikhilkarnwal/algoverse.git /content/algoverse
cd /content/algoverse/av_safeplan
chmod +x scripts/*.sh
./scripts/setup_colab.sh
```

The setup script:

- Checks that an NVIDIA GPU is attached.
- Installs the Linux libraries required by CARLA.
- Creates an isolated Python 3.8.18 environment.
- Installs the CUDA 12.1 PyTorch 2.2 stack before other dependencies.
- Builds Flash Attention against that exact stack.
- Clones SimLingo at the pinned Git revision.
- Downloads CARLA 0.9.15 and imports the Additional Maps package required for Town12.
- Downloads only the inference checkpoint and Hydra configuration rather than the training optimizer shards.
- Caches InternVL2-1B.
- Writes the local `.env` consumed by the project scripts.

Run project Python commands through the wrapper:

```bash
./scripts/colab_run.sh python scripts/verify_stack.py
```

Start the CARLA server in off-screen mode and perform live verification:

```bash
./scripts/start_carla_colab.sh
./scripts/colab_run.sh python scripts/verify_stack.py --live
./scripts/colab_run.sh python scripts/smoke_behavior_agent.py --steps 50
```

To start CARLA and record a complete Behavior Agent trajectory in one command:

```bash
./scripts/run_behavior_trajectory_colab.sh --steps 200
```

Before attempting Town12, validate the complete CARLA-to-image pipeline with the reduced preset:

```bash
./scripts/run_small_trajectory_colab.sh
```

This restarts CARLA cleanly, uses the small built-in Town01 map, runs 50 ticks, records at 640×360, and saves every second frame. Once this succeeds, increase the step count or move back to Town12.

For an even smaller simulator-only check, skip the camera and run 20 ticks:

```bash
./scripts/run_small_trajectory_colab.sh --no-images --steps 20
```

Colab notebook processes run as root, but Unreal Engine refuses to run with root privileges. `start_carla_colab.sh` therefore creates a restricted `carla-runner` account when needed and launches only the CARLA server under that account. The notebook, environment setup, and Python client continue running normally.

Server readiness is checked through the CARLA RPC API rather than only by testing whether port 2000 is open. Town12 is a large tiled map, so map loading uses a separate five-minute timeout. Override the defaults with `CARLA_STARTUP_TIMEOUT_SECONDS` and `CARLA_MAP_LOAD_TIMEOUT_SECONDS` if a slower Colab runtime needs more time.

Each run creates a separate directory containing ordered RGB images and frame-aligned vehicle state/control metadata:

```text
/content/av_safeplan/outputs/trajectories/
  Town12_seed2026_20261004T120000Z/
    rgb/
      frame_000123.png
      frame_000124.png
    trajectory.jsonl
    manifest.json
```

The manifest records the seed, stable route ID, spawn and destination indices, endpoint transforms, fixed simulation step, policy settings, CARLA versions, recording configuration, and final outcome. A seeded route can be replayed directly from its manifest values:

```bash
./scripts/run_behavior_trajectory_colab.sh \
  --seed 2026 \
  --spawn-index 12 \
  --destination-index 87 \
  --run-name replay-a

./scripts/run_behavior_trajectory_colab.sh \
  --seed 2026 \
  --spawn-index 12 \
  --destination-index 87 \
  --run-name replay-b
```

Compare the two recorded trajectories for pose, velocity, and control drift:

```bash
./scripts/colab_run.sh python scripts/compare_replays.py \
  /content/av_safeplan/outputs/trajectories/replay-a \
  /content/av_safeplan/outputs/trajectories/replay-b
```

When the endpoint indices are omitted, the seed selects a stable spawn point and a deterministic farthest destination. The selected route ID and endpoint indices are printed and saved in `manifest.json`, so subsequent runs can make the route explicit.

Colab's local filesystem disappears with the runtime. To keep recordings, mount Google Drive and set the output root before running setup (or edit the generated `.env`):

```bash
export AV_SAFEPLAN_OUTPUT_ROOT=/content/drive/MyDrive/av_safeplan_runs
./scripts/setup_colab.sh
```

CARLA and the model downloads are large. To reuse downloaded archives and the Hugging Face cache from a mounted Google Drive directory, set `AV_SAFEPLAN_CACHE_ROOT` before setup. Runtime execution should still use `/content` where possible because direct reads from Drive can be slower. Set `AV_SAFEPLAN_EXTERNAL_ROOT` to a Drive directory only if persistent extracted assets are more important than runtime speed.

```bash
export AV_SAFEPLAN_CACHE_ROOT=/content/drive/MyDrive/av_safeplan_cache
./scripts/setup_colab.sh
```

Optional setup controls:

| Variable | Default | Purpose |
| --- | --- | --- |
| `AV_SAFEPLAN_DOWNLOAD_CARLA` | `1` | Set to `0` when CARLA is already available. |
| `AV_SAFEPLAN_DOWNLOAD_ADDITIONAL_MAPS` | `1` | Install the map assets required for Town12. |
| `AV_SAFEPLAN_DOWNLOAD_MODELS` | `1` | Set to `0` when model assets are already available. |
| `AV_SAFEPLAN_INSTALL_FLASH_ATTN` | `1` | Set to `0` only for environment diagnosis. |
| `AV_SAFEPLAN_KEEP_DOWNLOAD_ARCHIVES` | `0` | Keep large CARLA archives after successful extraction. |
| `AV_SAFEPLAN_CARLA_MIN_FREE_GB` | `30` | Minimum free space required before CARLA extraction. |
| `AV_SAFEPLAN_MAPS_MIN_FREE_GB` | `20` | Minimum free space required before importing Town12 assets. |
| `AV_SAFEPLAN_COLAB_ROOT` | `/content/av_safeplan` | Runtime environment and cache root. |
| `AV_SAFEPLAN_EXTERNAL_ROOT` | `/content/av_safeplan/external` | CARLA, SimLingo, and model location. |
| `AV_SAFEPLAN_OUTPUT_ROOT` | `/content/av_safeplan/outputs/trajectories` | Recorded RGB trajectories and metadata. |

Colab hardware and runtime lifetimes are not guaranteed. Save experiment outputs to Drive or another persistent store before the runtime terminates.

If CARLA extraction was interrupted, rerun `./scripts/setup_colab.sh`. The installer now validates or resumes the archive and extracts through a separate staging directory. It will not delete an incomplete directory automatically; inspect and remove or rename the path printed in the error first. Keep extracted runtime files under `/content`; Google Drive is better used for download caches and recorded trajectories.

If CARLA starts but reports that Town12 is unavailable, install only the missing map package—without reinstalling CARLA, Python dependencies, or model weights—then rerun the trajectory command:

```bash
./scripts/install_carla_maps_colab.sh
./scripts/run_behavior_trajectory_colab.sh --steps 200
```

The focused installer deliberately does not call CARLA 0.9.15's `ImportAssets.sh`. That upstream script treats same-age files shared by the base and Additional Maps packages as fatal errors. The project installer preserves those existing base files, extracts missing assets, and still propagates genuine archive or disk failures.

## Platform expectations

Closed-loop SimLingo evaluation requires Linux with an NVIDIA GPU. The environment uses CUDA 12.1 packages. CARLA and the SimLingo checkpoint are large external assets and should live outside the Git checkout.

## 1. Prepare external dependencies

Install CARLA 0.9.15 and clone SimLingo at the pinned revision:

```bash
git clone https://github.com/RenzKa/simlingo.git /opt/simlingo
git -C /opt/simlingo checkout 743b243afd6cf5ff51b9fa1f8cac86f22d569684
```

Download the official SimLingo `epoch=013` checkpoint and InternVL2-1B model into a persistent model directory. Do not commit either asset.

## 2. Create the environment

```bash
cd av_safeplan
./scripts/bootstrap_environment.sh
conda activate av-safeplan-simlingo
```

The bootstrap script creates the pinned environment, installs Flash Attention after PyTorch, and installs this package in editable mode.

## 3. Configure paths

```bash
cp .env.example .env
```

Edit `.env`, then export it in the current shell:

```bash
set -a
source .env
set +a
```

Required variables:

- `CARLA_ROOT`
- `SIMLINGO_ROOT`
- `SIMLINGO_CHECKPOINT`
- `HF_HOME`

Connection values can be overridden with `CARLA_HOST`, `CARLA_PORT`, and `CARLA_TRAFFIC_MANAGER_PORT`.

## 4. Verify the offline stack

```bash
python scripts/verify_stack.py
```

Use `--json` for machine-readable output. The verifier checks exact dependency versions, CUDA, external paths, the SimLingo revision, the checkpoint, and Behavior Agent imports. Heavy imports are lazy so all setup failures are reported together.

## 5. Verify a running CARLA server

Start CARLA 0.9.15, then run:

```bash
python scripts/verify_stack.py --live
```

The live check compares CARLA client/server versions and verifies that Town12 is available.

## 6. Run the Behavior Agent smoke route

```bash
python scripts/smoke_behavior_agent.py
```

The runner loads Town12, enables synchronous execution at 20 Hz, seeds the Traffic Manager, spawns a deterministic ego vehicle, and executes a short route. By default, a rigid RGB camera saves one PNG per simulator tick plus a `trajectory.jsonl` record containing the matching frame ID, timestamp, ego pose, velocity, and control command. Original world settings are restored and all spawned actors are destroyed even on failure.

For a shorter diagnostic run:

```bash
python scripts/smoke_behavior_agent.py --steps 50
```

Choose an output directory or a stable run name with `--output-dir` and `--run-name`. Use `--no-images` for a route-only diagnostic. Camera resolution, pose, field of view, and frame stride are configured under `recording` in `config/stack.yaml`.

The runner uses the common `BasePolicy` observation-to-control interface through `BehaviorAgentPolicy`. Every tick also writes `episode.jsonl` with ego state, nearby actors, traffic lights, route state, the base-policy and safety-supervisor actions, safety events, and run context.

## 7. Run controlled safety scenarios

The original deterministic scenario catalog is stored in
`config/scenarios.yaml`. It is useful for short diagnostics, but its actor and
traffic-light placement is not accepted as Week 1 evidence unless the resulting
manifest contains a reviewed semantic validation. Run a diagnostic through the
same policy, logging, and event-label pipeline with:

```bash
python scripts/smoke_behavior_agent.py \
  --scenario lead_brake_default \
  --steps 120
```

Use a different route with `--spawn-index` and `--destination-index` to inspect
intersection-geometry variations. Scenario parameters and the resolved route
are saved in the run manifest.

The evidence path is configured in `config/upstream_scenarios.yaml`. It pins
ScenarioRunner v0.9.15, points to public Leaderboard 2.0 route definitions, and
selects a small Town12 subset for lead braking, cross traffic, and red-light
compliance. This keeps the scientific scope small while relying on upstream
scenario placement and official route criteria.

Collision events come from CARLA's collision sensor. Red-light labels track entry and exit while the signal remains red. Low time-to-collision encounters and moving entries into a red-light trigger are retained as near-miss audit candidates.

Build a deterministic manual-review queue across saved runs:

```bash
python scripts/audit_episodes.py \
  /content/av_safeplan/outputs/trajectories \
  --output /content/av_safeplan/outputs/audit_queue.jsonl
```

The queue contains positive, near-miss, and sampled negative windows plus empty reviewer fields. A person must still inspect those windows and complete the audit fields before the label checkpoint is accepted.

## 8. Run frozen SimLingo

`SimLingoPolicy` wraps the pinned upstream `LingoAgent` behind the same `BasePolicy` action contract while preserving its official Leaderboard sensor dictionary and global-plan inputs. For full closed-loop execution, use the upstream Leaderboard evaluator wrapper with a route XML file:

```bash
./scripts/colab_run.sh python scripts/run_simlingo_leaderboard.py \
  --routes /path/to/routes.xml \
  --output-dir /content/av_safeplan/outputs/simlingo-eval
```

The adapter loads the frozen checkpoint configured by `SIMLINGO_CHECKPOINT`; training and gradient computation are not part of this pipeline.

## Design boundaries

- Versions and upstream revisions live in one manifest.
- Machine-specific paths come only from environment variables.
- Heavy framework imports occur only inside verification or execution functions.
- CARLA synchronous state is restored on exit.
- Weights, CARLA distributions, logs, and generated datasets stay outside Git.

### Custom training encounters

Six opt-in custom ScenarioRunner configurations (lead braking, pedestrian
crossing, and parked obstacles; two each) are documented in
[Custom encounters](docs/custom_encounters.md). They support three to five early,
sequential encounters and stop the episode on first collision. These are not
official benchmark cases. Live placement and driving validation remain pending;
implementation does not authorize or automatically launch collection.
