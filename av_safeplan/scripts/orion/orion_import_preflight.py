"""Import/config checks only: no model construction and no simulator episode."""
import importlib
import json
from pathlib import Path
import sys

root = Path('/home/ubuntu/orion-runtime')
sys.path[:0] = [str(p) for p in [root, root / 'Orion', root / 'Bench2Drive/leaderboard', root / 'Bench2Drive/scenario_runner', root / 'carla-pythonapi/PythonAPI/carla']]
import carla
import torch
import numpy
import cv2
import flash_attn
from flash_attn.flash_attn_interface import flash_attn_varlen_kvpacked_func
from mmcv import Config
from mmcv.models import build_model
import mmcv._ext
import orion_smoke_agent
import leaderboard.leaderboard_evaluator

cfg = Config.fromfile(str(root / 'runs/route2273-seed1-v1/agent_fp16.py'))
assert cfg.model.fp16_infer and not cfg.model.fp16_eval and not cfg.model.fp32_infer
assert cfg.inference_only_pipeline
assert torch.__version__ == '2.4.1+cu118'
assert carla.Client('localhost', 2000).get_client_version() == '0.9.15'
settings = carla.WorldSettings(synchronous_mode=True, fixed_delta_seconds=.05,
                               deterministic_ragdolls=True, spectator_as_ego=False)
result = {'imports': 'passed', 'model_constructed': False, 'server_started': False,
          'torch': torch.__version__, 'numpy': numpy.__version__, 'opencv': cv2.__version__,
          'flash_attention': flash_attn.__version__, 'carla': '0.9.15',
          'pipeline_steps': len(cfg.inference_only_pipeline)}
(root / 'logs/import-preflight-passed.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result), flush=True)
