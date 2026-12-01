# Current system design: frozen ORION collection

Status: 30 November 2026. ORION is the active driving policy. SimLingo integration
is historical and remains reproducible in its separate environment. No ORION
SafePlan intervention, training or label approval is implemented in this campaign.

```mermaid
flowchart LR
  R[Versioned Town12 route XML + seed 1] --> E[Native Bench2Drive evaluator]
  E --> C[CARLA 0.9.15 synchronous world]
  C --> S[Six policy RGB cameras + navigation + ego state]
  S --> O[Frozen ORION FP16 + native temporal state]
  O --> T[Six-point predicted trajectory]
  T --> P[Native PID/controller]
  P --> C
  C -. privileged audit only .-> A[Actor identities / state / collision sensor]
  O -. passive recording .-> L[Policy trajectory / control / frame telemetry]
  A --> V[Video and event review]
  L --> V
  V --> D[Prospective causal pre-impact samples]
  D --> Q[Human / quality gates; masks false]
```

## Policy and observer boundary

The ORION wrapper subclasses the existing frozen instrumented agent and delegates
to native policy inference. It does not feed observed actor ownership, collision
events, ground-truth boxes or future state into the policy. Nearby actor telemetry
is recorded within 100 m, not a guaranteed exhaustive world inventory.

Native six-view RGB is 1600×900 per camera. The installed agent uses its official
JPEG quality-20 roundtrip, crop/resize to 640×640, normalization and padding.
Saved native PNGs are lossless *after* that JPEG roundtrip; they are not pristine
CARLA callback images. Review mosaics can be captured before that preprocessing.
Calibration/projection matrices, GNSS/compass-derived pose, navigation command and
ego-motion metadata are retained. The collected 18-value CAN-bus vector does not
establish that every field independently conditions every neural head.

Trajectory nominal times are 0.5, 1.0, 1.5, 2.0, 2.5 and 3.0 seconds. Preserve the
native coordinate transforms, PID outputs, navigation-target fallback and applied
controls; never interpret a trajectory through an unverified coordinate frame.
Native temporal feature state is reset per episode. Sparse 2 Hz PNGs cannot exactly
reconstruct the model's live 20 Hz temporal memory.

## Route and attempt state machine

Current continuation: the four pending baseline IDs, followed by the fifteen
authorized Accident / construction / bicycle routes. Route 4683's first attempt
already exists, so the continuation starts with attempt 2. Each unstarted route
has at most three attempts total; a failed route exhausts its budget then the
supervisor proceeds. A Completed collision-bearing route succeeds for collection
and is not retried merely to change the outcome. Failures and partial statistics
remain recorded, not relabeled as safe.

Every attempt gets `attempts/r<route>-a<NN>/route-<route>/`. The engine refuses
overwriting an attempt marker. Unique container names and a shared exclusive lock
prevent overlapping CARLA launches. Versions and exact route bytes are verified
at preparation; all attempts preserve seed 1. The current native 4,000-tick cap
raises TickRuntime at about 200 simulated seconds; retries do not alter that cap.
Outer attempt wall cap is 7,200 seconds, client timeout 600 seconds, launch reserve
12 GiB and hard disk floor 8 GiB. Missing CARLA/GPU cleanup or insufficient launch
space is a global blocker, not a reason to start overlapping attempts.

The read-only monitor samples every 600 seconds. `status.json` holds route and
attempt outcomes; monitor history records resources and verified supervisor
identity. `first-obstacle-collision.json` points to the first finished new-15
attempt with evaluator contact evidence and an available video. The pointer is
provisional; it is not a reviewed label or a video-relative timestamp.

## Evidence contract

| Artifact | Purpose / boundary |
| --- | --- |
| Route XML + manifest + versions | Reproducible intended setup; does not prove live activation |
| `simulation_results.json` | Native route scores/status and accepted vehicle/layout/pedestrian event entries |
| `audit/collisions.jsonl` | Raw callbacks, simulation frame/time, impulse, target identity and evaluator acceptance |
| `audit/actors.jsonl` | Ego and nearby actor poses/speeds, scenario status and observed ownership; privileged audit only |
| `audit/scenarios.jsonl` | Scenario construction and actor ownership evidence; inspect behavior/footage for activation |
| Policy telemetry | Predicted trajectory, controller metadata, applied controls and sensor-frame mapping |
| `audit/surround.mp4` | Six-camera review mosaic; simulation-time playback, not wall-clock speed |
| `native-recordings/*/rgb_*/*.png` | Six native-resolution views saved at 2 Hz with alignment metadata |
| Per-attempt logs/resources/cleanup | Setup/runtime errors, disk/GPU exposure and process cleanup evidence |

Match collision sensor frame to recorded video-frame index and FPS. Do not assume
absolute CARLA time equals the video's elapsed time. Identify actual target actor
ID/type and whether ownership is scenario-owned or unverified/background. An
Accident scene's already-crashed actors are not ego contacts without ego collision
evidence. Multiple callbacks or nearby event entries may be one physical incident.

## Sample contract

Target: observed-rollout collision in `(t,t+3s]`, not a counterfactual safety label
for an arbitrary proposed trajectory. Inputs use only observations available by
anchor `t`. At available 2 Hz native recording, nominal anchor stride is 0.5 s;
optional causal history uses `t−1.0`, `t−0.5`, `t`, six images each. This optional
history is an extraction profile, not a claim about native ORION's live history
tensor. The older converter's 0.2-second/front-image profile is a separate backend.

Event timestamps and privileged actor state are targets/audit metadata, not input
features. Require camera completeness, frame alignment, horizon validity, outcome
censoring, incident grouping and review before enabling losses. Current verified
extraction is six correlated anchors from one incident, all masks false. Global
33 evaluator events do not imply 33 independent encounters or 198 usable samples.
Keep all views, anchors, retries and weather/speed variants of the same route /
location / incident group together when assigning future train/validation/test.
Recent collection waived split exclusions; benchmark location IDs require explicit
reclassification before any generalization claim.

## SafePlan integration still required

The existing `src/av_safeplan` common interface/converter is historical foundation;
the current ORION pass-through collection is not a finished common-interface
adapter. Add a separate six-camera adapter with calibration, navigation, native
temporal lifecycle, trajectory frame/timebase and measured applied-control fields.
Validate equality to the frozen baseline before shadow risk inference. Active
control intervention, model training, threshold selection and closed-loop candidate
comparison require their own implementation and authorized experiment protocol.

## Preservation and reproducibility

Runtime isolation keeps ORION separate from SimLingo. Weights, native upstream
repositories, environments and CARLA stay external; source revisions/checkpoint
SHA are in `config/orion_stack.yaml` and per-stage manifests. Seed alone is not a
guarantee of identical physical trajectories across builds, actor order or timing.
The official sources have scoped compatibility changes documented in the smoke
test report; no claim of exact published-metric reproduction is made.

The recorded scoped checkpoint-loader compatibility change is saved as
[`orion-checkpoint-loader-compatibility.patch`](data/orion-checkpoint-loader-compatibility.patch).
It uses shared file-backed mmap while loading and restores the previous mmap
setting. Native `load_state_dict` still copies the source tensors; no learned
weights are edited. The exact recorded environment freeze and native source
hashes are in [dependency freeze](data/orion-dependencies-freeze.txt) and
[version receipt](data/orion-native-versions.json). Historical smoke launchers
show earlier setup attempts; use these receipts to distinguish the final runtime.
