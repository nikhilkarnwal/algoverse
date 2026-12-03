# AV SafePlan — current ORION experiments

## TL;DR

AV SafePlan is a research project to detect collision risk early and build a safety
supervisor for autonomous driving. We currently run **frozen ORION**, a six-camera
driving model, in **CARLA / Bench2Drive** to collect collision and non-collision
scenarios, videos and telemetry. These recordings support review and extraction
of pre-impact samples for future safety-model training and closed-loop evaluation.
**SafePlan intervention and model training are not active yet.**

**The current driving policy is frozen ORION FP16, not SimLingo.** SimLingo and
Behavior Agent code/results are retained for historical reproducibility. Their
older setup instructions are in [the historical runbook](README_legacy_simlingo.md).

This project collects and audits closed-loop driving evidence for a future
multi-hazard safety supervisor. Current ORION collection uses the native
Bench2Drive evaluator/controller with passive instrumentation. SafePlan is not
intervening in these runs. No ORION training, fine-tuning or label approval has
been performed.

## Current status — 30 November 2026, America/Los_Angeles

This is a dated snapshot, not a live dashboard. [Week 2 tracker](https://av-safeplan-weekly-todo.smi-ni.chatgpt.site/#week2)
contains the route taxonomy; the checked-in [run snapshot](docs/data/orion-run-snapshot-20261130.json)
and [104-route CSV](docs/data/town12-route-status-20261130.csv) support the counts below.

| Route group | Current state | Evaluator collision evidence |
| --- | --- | --- |
| Original 24 selected Town12 routes | 19 completed; 4669 failed; 4683 on final retry; 2115, 2050, 4937 pending | Completed subset: 14 vehicle + 1 static-object event across 13 episodes. Failed 4669: 1 vehicle + 1 static event, separate partial evidence. |
| Highway speed variants: 23771, 23659 | Both completed, flow target 10 → 15 m/s (+5 above original traffic, not ego-relative) | 23771: 2 vehicle events; 23659: 1 vehicle event. These reuse existing route IDs. |
| Route 4683 retries | Original and first retry reached native 4,000-tick cap; second/final retry running | First retry: 1 Mercedes Coupe 2020 event, actor 3915, 3 raw callbacks. Not part of the new 15. |
| New obstacle/bicycle collection | 15 selected, none started at snapshot | No collision events or videos from these 15 yet. |
| Other Town12 routes | 65 outside the current 24 + 15 route selection | Not claimed never used in earlier custom trials. |

Original-route coverage is **19 completed unique routes / 104**; **21 unique
original routes attempted** including 4669 and 4683. Retries and speed variants
do not increase unique-route coverage. Current execution order is 4683 → 2115 →
2050 → 4937 → the 15 routes below.

| New scenario type | Route IDs | Count |
| --- | --- | ---: |
| Accident | 2534, 2539 | 2 |
| AccidentTwoWays | 1852, 2643 | 2 |
| ConstructionObstacle | 2509, 2513 | 2 |
| ConstructionObstacleTwoWays | 1825, 1833, 2606, 20920 | 4 |
| CrossingBicycleFlow | 3086, 3090, 3093, 3099, 3100 | 5 |

The latest authorized policy allows **two retries after a failed first attempt**,
then continues to the next route. Existing attempts remain separate and immutable.
Completed runs with collisions are retained; a collision is not itself a reason
to rerun a completed route. Global disk/cleanup failures still prevent unsafe
launches. Route 4683 has only its final retry left. The separate failed route
4669 is not in this continuation.

## Collision events and actual sample counts

Counts below cover the ORION evaluator records currently saved on EC2, including
earlier custom merge trials, the baseline24 campaign, highway variants and finished
retry attempts. They exclude SimLingo, published-paper results, and the active
attempt before it writes final statistics. Attempts failing before a result record
are not included in the 74-record denominator. Records are deduplicated by
`save_name`, with file path + record index as fallback; no duplicates were found.

| Quantity | Verified count / status |
| --- | ---: |
| Saved ORION evaluator records | 74 |
| Records with any evaluator collision | 28 |
| Vehicle collision events | 30 |
| Static-object/layout collision events | 3 |
| Pedestrian collision events | 0 |
| Total evaluator collision events | **33** |
| Completed records only | 30 records; 23 collision-bearing; 26 vehicle + 1 static event |
| Other outcomes | 44 records; 5 collision-bearing; 4 vehicle + 2 static events |
| Reviewed staged-contact prospective subset | 6 incidents listed for review; nominal 36 anchors, not all extracted |
| Verified native extraction | **6 decision anchors from 1 incident**, sharing 48 unique six-camera PNGs including past context |
| Approved ORION positive training labels | **0**; loss masks remain false |

At 2 Hz, a 3-second pre-impact interval provides nominally six anchors per event:
33 × 6 = **198 prospective anchors** (vehicle-only: 30 × 6 = 180). This is an
estimate before source-frame availability, causal timing, overlap, event grouping
and review. It is **not** a count of extracted samples or independent collisions.
Do not add the six-contact subset again: it overlaps the historical event inventory.
Raw collision callbacks are also not independent incidents. Partial/runtime-failed
records require separate inspection; no collision does not make an incomplete
episode a safe negative.

## Current ORION runtime and design

| Component | Recorded version / setting |
| --- | --- |
| Policy | Official ORION checkpoint, frozen, native FP16 inference |
| ORION source | `657f3cf09b745d3972affb84d68f7e376140b221` |
| Checkpoint SHA256 | `4977a0505f05883c7d08390c925ef6519053381cb579113c318fb6c0c19d2a06` |
| Bench2Drive source | `2645714eb1f3a100217928dd113093cae0779f36` |
| Simulator / map | CARLA 0.9.15 / Town12, synchronous 20 Hz |
| Current campaign seeds | 1: Python, NumPy, Torch, Traffic Manager and CARLADataProvider |
| ORION environment | Python 3.8.20, torch 2.4.1+cu118, torchvision 0.19.1+cu118, transformers 4.31.0, FlashAttention 2.7.0.post2 |
| Hardware | NVIDIA L4; smoke-test combined GPU peak 22,266 MiB of 23,034 MiB |
| Recording | Six-camera review video and state/control telemetry at 20 Hz; native PNGs at 2 Hz |

Current inputs are six RGB cameras, calibration/projection matrices, navigation,
ego-motion metadata and native temporal features. ORION predicts six trajectory
points with nominal 0.5-second spacing over 3 seconds; its native controller
produces steering/throttle/brake. Ground-truth actor ownership, future contacts
and observer views are privileged audit data, not policy inputs. See the
[current system design](docs/orion_design.md) and [input audit](docs/data/current-orion-inputs.md).

The [ORION stack snapshot](config/orion_stack.yaml) documents this separate runtime;
legacy `config/stack.yaml` still serves the historical SimLingo tools. No single-front
SimLingo adapter has been silently substituted into ORION. Full integration with
SafePlan's common policy/supervisor interface remains pending.

## Code and execution

- [ORION collection, audit, retry and review scripts](scripts/orion/README.md)
- [Current implementation status and historical milestones](implementation.md)
- [ORION temporal/data contract](docs/orion_design.md#sample-contract)
- [Historical dataset converter contract](docs/dataset_spec.md) — its original front-camera profile is not the ORION profile
- [Original 220-route inventory](docs/data/bench2drive220.xml) and [Town12 subset](docs/data/bench2drive-town12-104.xml)
- [Historical SimLingo / Behavior Agent setup](README_legacy_simlingo.md)

The research launchers stage code into isolated Linux runtime folders. They are
not an installation recipe for a fresh machine; inspect their declared paths and
existing environment requirements before use. Preparing or importing a script
does not authorize a new simulation. The simulator/model are not run during local
validation. Validate the retry supervisor without CARLA/GPU:

```bash
cd av_safeplan
python3 scripts/orion/orion_merge_batch/test_resume19_retry_policy.py
```

Runs, recordings, model weights and environments remain outside Git. Full run
evidence stays on EC2; requested Mac review media belongs under
`~/Downloads/algoverse_data/av-safeplan-dataset-campaign/`. Bulk backup is stopped
at the user's request. Preserve original evidence; do not infer that a historical
backup still exists locally. No automatic EC2 shutdown is enabled.

## Pending work

1. Complete the remaining original-route attempts and new 15-route batch; inspect scenario activation, moving actors and outcome censoring.
2. Deliver the first collision-bearing video from the new 15 with frame-aligned video timestamp and actual target actor identity.
3. Group callbacks into provisional incidents and review visibility, ownership and collision category; retain safe counterparts and partial outcomes.
4. Extract and verify further pre-impact anchors; review labels before enabling loss masks.
5. Assign route/location/incident groups before training or evaluation. Recent collection waived split exclusions, so it must not be described as a clean held-out evaluation set.
6. Implement the six-camera ORION → SafePlan adapter and validate trajectory frames/timebase before any shadow or active supervisor experiment.

These runs use current local builds and seed 1; they are not a reproduction of
published ORION/Bench2Drive aggregate metrics.
