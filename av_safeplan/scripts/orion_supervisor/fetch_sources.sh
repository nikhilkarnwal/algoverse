#!/usr/bin/env bash
# Fetch pinned ORION + Bench2Drive sources and the CUDA 11.8 toolkit (for mmcv ops build).
set -euxo pipefail
mkdir -p /content/orion/src && cd /content/orion/src
[ -d Orion ] || git clone -q https://github.com/xiaomi-mlab/Orion.git
(cd Orion && git checkout -q 657f3cf09b745d3972affb84d68f7e376140b221 && git log -1 --format=%H)
[ -d Bench2Drive ] || git clone -q https://github.com/Thinklab-SJTU/Bench2Drive.git
(cd Bench2Drive && git checkout -q 2645714eb1f3a100217928dd113093cae0779f36 && git log -1 --format=%H)
sha256sum Orion/team_code/orion_b2d_agent.py Orion/adzoo/orion/configs/orion_stage3_agent.py \
  Bench2Drive/leaderboard/leaderboard/leaderboard_evaluator.py \
  Bench2Drive/scenario_runner/srunner/scenariomanager/scenarioatomics/atomic_criteria.py
cd /content/orion
[ -f cuda_11.8.0_520.61.05_linux.run ] || wget -q https://developer.download.nvidia.com/compute/cuda/11.8.0/local_installers/cuda_11.8.0_520.61.05_linux.run
sh cuda_11.8.0_520.61.05_linux.run --silent --toolkit --toolkitpath=/content/cuda-11.8 --no-opengl-libs --no-man-page --no-drm --override
/content/cuda-11.8/bin/nvcc --version | tail -2
rm -f cuda_11.8.0_520.61.05_linux.run
echo FETCH_DONE
