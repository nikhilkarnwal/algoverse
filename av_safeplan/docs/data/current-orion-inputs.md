# Installed ORION input audit — 2026-11-22

Read-only inspection of /home/ubuntu/orion-runtime/Orion/team_code/orion_b2d_agent.py, configs/orion_stage3_agent.py and mmcv/datasets/pipelines/transforms_3d.py on current EC2.

- Six live RGB views: front, front-left, front-right, rear, rear-left, rear-right. Native 1600x900; official agent JPEG quality-20 encode/decode before pipeline crop/resize to 640x640, RGB normalization, padding; six-view image batch.
- Navigation command and one-hot ego_fut_cmd, camera calibration/projection matrices, timestamps and ego pose/inverse derived from GNSS and compass are supplied in the live inference pipeline.
- Agent packs an 18-value can_bus vector with position, orientation, speed, acceleration and angular velocity. This is collected in the inference batch; direct consumption of every field by neural heads was not established. The detector file has no explicit can_bus reference. Do not claim all fields independently condition the network.
- Native text loader use_gen_token=True, desc_qa=False discards descriptive questions and constructs planning request: Please provide the planning trajectory for the ego car without reasons. Includes waypoint token. Not an interactive user instruction stream.
- Controller uses predicted trajectory, measured speed and local route target to produce steering/throttle/brake.
- Temporal features persist internally; current six images per call does not mean an explicit one-second RGB history tensor.
- Overhead BEV and passive observer depth/actor/collision telemetry are recording/audit inputs, not policy camera inputs. No LiDAR point cloud despite lidar2img naming.

Correction for extracted dataset provenance: native PNG images are saved losslessly AFTER the official JPEG quality-20 roundtrip, before neural resize/crop. They are not pristine pre-JPEG CARLA callback images. Existing checksum-verified sample package is unchanged; this note clarifies its provenance. Review video capture can precede native JPEG preprocessing.
