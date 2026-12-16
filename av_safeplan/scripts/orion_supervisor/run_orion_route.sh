#!/usr/bin/env bash
# Closed-loop ORION (frozen, native FP16) on one Bench2Drive route on Colab, mirroring Nikhil's
# route-2273 smoke recipe (scripts/orion/prepare_orion_smoke.py + launch_orion_smoke_remote.py):
# official evaluator owns server startup through a CarlaUE4.sh shim; agent = native orion_b2d_agent.py.
# Usage: run_orion_route.sh ROUTE_ID [PORT] [VARIANT]
#   VARIANT native (default): unmodified orion_b2d_agent.py (reproduction of Nikhil's smoke)
#           none | scalar | independent: orion_supervised_agent.py with the frozen
#           Behavior-Agent-study operating points (selection_v1/primary.json)
set -euo pipefail
ROUTE=${1:?route id}; PORT=${2:-2000}; VARIANT=${3:-native}; TM=$((PORT + 6000))
R=/content/orion; SRC=$R/src
if [ "$VARIANT" = native ]; then RUN=$R/runs/route$ROUTE-seed1-colab; else RUN=$R/runs/route$ROUTE-$VARIANT-seed1; fi
[ -e "$RUN/simulation_results.json" ] && { echo "refusing: $RUN already has results"; exit 3; }
REAL_CARLA=/content/av_safeplan/external/carla-0.9.15
PY=$R/mamba/envs/orion/bin/python
mkdir -p "$RUN" "$R/carla-launch"
# one-time source prep (Nikhil's: Bench2DriveZoo -> Orion, ckpts/pretrain_qformer -> models)
[ -e $R/Bench2DriveZoo ] || ln -s $SRC/Orion $R/Bench2DriveZoo
mkdir -p $SRC/Orion/ckpts; [ -e $SRC/Orion/ckpts/pretrain_qformer ] || ln -s $R/models/pretrain_qformer $SRC/Orion/ckpts/pretrain_qformer
cat > $RUN/agent_fp16.py <<EOF
_base_ = ['$SRC/Orion/adzoo/orion/configs/orion_stage3_agent.py']
model = dict(fp16_infer=True, fp16_eval=False, fp32_infer=False)
EOF
$PY - "$SRC/Bench2Drive/leaderboard/data/bench2drive220.xml" "$ROUTE" "$RUN/route$ROUTE.xml" <<'P'
import sys, xml.etree.ElementTree as ET
src, rid, out = sys.argv[1:]
m = [r for r in ET.parse(src).getroot().findall('route') if r.get('id') == rid]
assert len(m) == 1, rid
root = ET.Element('routes'); root.append(m[0]); ET.ElementTree(root).write(out, encoding='utf-8', xml_declaration=True)
print('route', rid, m[0].get('town'), [s.get('type') for s in m[0].find('scenarios')])
P
# shim: evaluator runs $CARLA_ROOT/CarlaUE4.sh -RenderOffScreen -nosound -carla-rpc-port=N -graphicsadapter=G
cat > $R/carla-launch/CarlaUE4.sh <<EOF
#!/bin/bash
P=2000; for a in "\$@"; do case \$a in -carla-rpc-port=*) P=\${a#*=};; esac; done
H=/tmp/av-safeplan-carla
exec runuser -u carla-runner -- env HOME=\$H USER=carla-runner LOGNAME=carla-runner XDG_RUNTIME_DIR=\$H/runtime \\
  VK_ICD_FILENAMES=/usr/share/vulkan/icd.d/nvidia_icd.json \\
  $REAL_CARLA/CarlaUE4/Binaries/Linux/CarlaUE4-Linux-Shipping CarlaUE4 -RenderOffScreen -nosound \\
  -quality-level=Low -ResX=640 -ResY=360 -carla-rpc-port=\$P
EOF
chmod +x $R/carla-launch/CarlaUE4.sh
ln -sfn $REAL_CARLA/PythonAPI $R/carla-launch/PythonAPI
# evaluator reads leaderboard/data/*.xml relative to cwd; agent loads plugins from cwd/Bench2DriveZoo
[ -e $SRC/Bench2Drive/Bench2DriveZoo ] || ln -s $SRC/Orion $SRC/Bench2Drive/Bench2DriveZoo
[ -e $SRC/Bench2Drive/ckpts ] || ln -s $SRC/Orion/ckpts $SRC/Bench2Drive/ckpts  # config: ckpts/pretrain_qformer/ relative to cwd
cd $SRC/Bench2Drive
export CARLA_ROOT=$R/carla-launch SCENARIO_RUNNER_ROOT=$SRC/Bench2Drive/scenario_runner LEADERBOARD_ROOT=$SRC/Bench2Drive/leaderboard
export PYTHONPATH=$R:$SRC/Orion:$SRC/Bench2Drive/leaderboard:$SRC/Bench2Drive/scenario_runner:$REAL_CARLA/PythonAPI/carla
export IS_BENCH2DRIVE=1 SAVE_PATH=$RUN/native-recordings CUDA_VISIBLE_DEVICES=0 PYTHONHASHSEED=1 \
  TOKENIZERS_PARALLELISM=false HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 PYTHONNOUSERSITE=1
mkdir -p $SAVE_PATH
# a run killed by timeout skips the evaluator's atexit cleanup and leaves its CARLA holding GPU memory
pkill -u carla-runner || true; sleep 5; pkill -9 -u carla-runner || true; sleep 2   # pkill exits 1 when nothing matched (set -e)
nvidia-smi --query-gpu=memory.used --format=csv,noheader -l 15 > $RUN/gpu_mem.log 2>&1 &
GPUMON=$!
set +e
AGENT=$SRC/Orion/team_code/orion_b2d_agent.py
if [ "$VARIANT" != native ]; then
  AGENT=$R/supervised/orion_supervised_agent.py
  export PYTHONPATH=$PYTHONPATH:$R/av_safeplan_src ORION_TEAM_CODE=$SRC/Orion/team_code \
    SUPERVISOR=$VARIANT RISK_MODEL=$R/supervised/models_v1/risk_model.json SUP_LOG=$RUN/supervisor_ticks.jsonl SUP_ACTOR_LOG=$RUN/actors.jsonl SUP_BRAKE=1.0 \
    SUP_W_C=0.25 SUP_W_R=0.75 SUP_TAU=0.03 SUP_TAU_C=0.05 SUP_TAU_R=0.05
fi
echo "variant=$VARIANT agent=$AGENT route=$ROUTE port=$PORT start=$(date -u +%FT%TZ)" > $RUN/run_info.txt
timeout 14400 $PY -u $SRC/Bench2Drive/leaderboard/leaderboard/leaderboard_evaluator.py \
  --routes=$RUN/route$ROUTE.xml --repetitions=1 --track=SENSORS \
  --checkpoint=$RUN/simulation_results.json \
  --agent=$AGENT \
  --agent-config=$RUN/agent_fp16.py+$R/models/Orion.pth \
  --debug=0 --port=$PORT --traffic-manager-port=$TM --traffic-manager-seed=1 --timeout=600 --gpu-rank=0 \
  > $RUN/evaluator.log 2>&1
RC=$?
kill $GPUMON
echo "EVAL_EXIT $RC" >> $RUN/evaluator.log
echo "EVAL_EXIT $RC"
exit $RC
