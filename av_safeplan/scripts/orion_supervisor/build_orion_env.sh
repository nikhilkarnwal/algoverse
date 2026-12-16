#!/usr/bin/env bash
# Build Nikhil's recorded ORION runtime on Colab: py3.8.20, torch 2.4.1+cu118, his pip freeze,
# flash-attn 2.7.0.post2, ORION's in-tree mmcv compiled with CUDA 11.8 / gcc-11 for sm_89 (L4),
# plus his recorded mmap checkpoint-loader patch. Needs fetch_sources.sh done.
set -euxo pipefail
export MAMBA_ROOT_PREFIX=/content/orion/mamba
MM=/content/av_safeplan/bin/micromamba
[ -x "$MM" ] || { mkdir -p /content/orion/bin; curl -Ls https://micro.mamba.pm/api/micromamba/linux-64/latest | tar -xj -C /content/orion/bin --strip-components=1 bin/micromamba; MM=/content/orion/bin/micromamba; }
[ -d $MAMBA_ROOT_PREFIX/envs/orion ] || $MM create -y -q -n orion -c conda-forge python=3.8.20
PY=$MAMBA_ROOT_PREFIX/envs/orion/bin/python
$PY --version
apt-get install -y -qq gcc-11 g++-11 > /dev/null
$PY -m pip install -q --upgrade "pip<24.1" "setuptools<70" wheel
$PY -m pip install -q torch==2.4.1+cu118 torchvision==0.19.1+cu118 torchaudio==2.4.1+cu118 --index-url https://download.pytorch.org/whl/cu118
grep -v -E "^-e |^(torch|torchvision|torchaudio|flash-attn|flash_attn)==" /content/orion/orion-dependencies-freeze.txt > /content/orion/req.txt
$PY -m pip install -q -r /content/orion/req.txt --extra-index-url https://download.pytorch.org/whl/cu118
$PY -m pip install -q https://github.com/Dao-AILab/flash-attention/releases/download/v2.7.0.post2/flash_attn-2.7.0.post2+cu11torch2.4cxx11abiFALSE-cp38-cp38-linux_x86_64.whl
cd /content/orion/src/Orion
git apply --check /content/orion/orion-checkpoint-loader-compatibility.patch && git apply /content/orion/orion-checkpoint-loader-compatibility.patch
export CUDA_HOME=/content/cuda-11.8 PATH=/content/cuda-11.8/bin:$PATH CC=gcc-11 CXX=g++-11 TORCH_CUDA_ARCH_LIST=8.9 MAX_JOBS=10
time $PY -m pip install -v -e . --no-deps --no-build-isolation > /content/orion/logs/mmcv_build.log 2>&1
$PY - <<'P'
import torch, mmcv, flash_attn, transformers
print("torch", torch.__version__, "cuda", torch.cuda.is_available(), torch.cuda.get_device_name(0))
print("flash_attn", flash_attn.__version__, "transformers", transformers.__version__)
from mmcv.ops import MultiScaleDeformableAttention  # compiled CUDA op
print("mmcv ops OK")
P
$PY -m pip freeze > /content/orion/logs/freeze_colab.txt
echo BUILD_DONE
