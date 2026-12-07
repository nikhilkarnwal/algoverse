#!/usr/bin/env bash
# Start CARLA 0.9.15 on Colab with NVIDIA hardware Vulkan forced (run enable_gpu_vulkan_colab.sh first).
# Usage: start_carla_gpu.sh [PORT] [QUALITY Low|Epic]
set -u
PORT=${1:-2000}; QUALITY=${2:-Low}
CARLA_ROOT=/content/av_safeplan/external/carla-0.9.15
U=carla-runner; H=/tmp/av-safeplan-carla
for p in $(ps -eo pid,args | awk -v P="rpc-port=$PORT" '$0 ~ P && /[C]arlaUE4-Linux-Shipping/ {print $1}'); do kill $p; done; sleep 3
cd "$CARLA_ROOT"
nohup runuser -u $U -- env HOME=$H USER=$U LOGNAME=$U XDG_RUNTIME_DIR=$H/runtime \
  VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/nvidia_icd.json \
  "$CARLA_ROOT/CarlaUE4/Binaries/Linux/CarlaUE4-Linux-Shipping" CarlaUE4 -RenderOffScreen -nosound \
  -quality-level=$QUALITY -ResX=640 -ResY=480 -carla-rpc-port=$PORT > /content/carla-$PORT.log 2>&1 &
for i in $(seq 1 120); do
  (echo > /dev/tcp/127.0.0.1/$PORT) 2>/dev/null && { sleep 5; echo "CARLA up on $PORT ($QUALITY)"; exit 0; }
  ps -eo args | grep -q "[r]pc-port=$PORT" || { echo "CARLA died"; tail -5 /content/carla-$PORT.log; exit 1; }
  sleep 2
done
echo "CARLA not ready"; exit 1
