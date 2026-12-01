# ORION collection and review code

Current policy is frozen ORION FP16. These are the latest project-owned research
launchers, passive recording/audit wrappers, route preparation and review scripts.
They preserve existing native ORION control/calibration and require an already
provisioned Linux ORION/CARLA runtime. No weights, model environment or raw media
are bundled. They are not automatically invoked by the legacy SimLingo package.

| Code | Role |
| --- | --- |
| `orion_smoke_agent.py` | Passive six-camera, trajectory and controller recording |
| `orion_merge_batch/baseline24_agent.py`, `baseline24_audit.py` | Nearby-actor/scenario observations and native collision acceptance audit |
| `orion_merge_batch/prepare_resume19.py` | Current isolated continuation preparation and original-route/version checks |
| `orion_merge_batch/resume19_retry_batch.py` | Current serial retry-two-then-continue supervisor |
| `orion_merge_batch/resume19_monitor.py` | Current read-only 600-second monitor and first-new-15 collision pointer |
| `orion_merge_batch/launch_resume19.py` | One-time launcher with process identity receipts |
| `orion_merge_batch/prepare_obstacles15.py` | Frozen five-type/15-route original inventory preparation |
| `orion_merge_batch/highway_plus5_batch.py`, `route23771_speed_audit.py` | Completed native-flow +5 m/s variant runner/passive speed audit |
| `orion_merge_batch/extract_route84_native_samples.py` | Six-camera causal native-frame extraction for one reviewed prospective incident |
| Other preparation/merge/review scripts | Historical smoke, staging, early-spawn and camera/guardrail diagnosis evidence |

Some scripts contain explicit research-stage paths, unique launch guards and
previously approved case IDs. Preparation scripts consume files staged together
and reject existing stages. Preserve those guards; inspect dependencies and
manifests before executing. Never run all launchers as a batch. The media-deletion
helper is a historical, explicit-scope utility, not a setup/cleanup dependency.

Run the meaningful supervisor regression check without CARLA, Torch or GPU:

```bash
python3 scripts/orion/orion_merge_batch/test_resume19_retry_policy.py
```

It checks first-attempt success, recovery on retry, exhausting the budget, counting
the prior 4683 attempt, continuation to later routes and global cleanup guards.
Code compilation alone does not certify scenario activation or safe driving.
See `../../docs/orion_design.md` for evidence and model-input boundaries.
