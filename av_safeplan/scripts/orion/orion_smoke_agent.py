"""Passive instrumentation of the pinned official ORION driving agent."""
import json
import os
import random
import time
from pathlib import Path

import cv2
import numpy as np
import torch
from team_code.orion_b2d_agent import OrionAgent


def get_entry_point():
    return 'SmokeAgent'


def plain(value):
    if isinstance(value, torch.Tensor):
        return value.detach().cpu().tolist()
    if isinstance(value, np.ndarray):
        return value.tolist()
    if isinstance(value, np.generic):
        return value.item()
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [plain(v) for v in value]
    return value


class SmokeAgent(OrionAgent):
    def setup(self, config):
        random.seed(1)
        np.random.seed(1)
        torch.manual_seed(1)
        torch.cuda.manual_seed_all(1)
        self.audit_root = Path(os.environ['ORION_AUDIT_DIR'])
        self.audit_root.mkdir(parents=True, exist_ok=True)
        self.audit = (self.audit_root / 'policy.jsonl').open('x', buffering=1)
        self.videos = []
        self.audit.write(json.dumps({'event': 'setup_started', 'wall': time.time()}) + '\n')
        super().setup(config)
        by_dtype = {}
        for p in self.model.parameters():
            dtype = str(p.dtype)
            by_dtype[dtype] = by_dtype.get(dtype, 0) + p.numel() * p.element_size()
        self.audit.write(json.dumps({'event': 'setup_completed', 'wall': time.time(),
                                    'parameter_bytes_by_dtype': by_dtype,
                                    'cuda_allocated': torch.cuda.memory_allocated(),
                                    'cuda_reserved': torch.cuda.memory_reserved(),
                                    'sensors': self.sensors(),
                                    'lidar2img': plain(self.lidar2img)}) + '\n')
        self.model.register_forward_pre_hook(self.before_model)
        self.model.register_forward_hook(self.after_model)

    def before_model(self, module, args):
        data = args[0]
        def shapes(v):
            if isinstance(v, torch.Tensor):
                return {'shape': list(v.shape), 'dtype': str(v.dtype), 'device': str(v.device)}
            if isinstance(v, (list, tuple)):
                return [shapes(x) for x in v]
            return type(v).__name__
        self.audit.write(json.dumps({'event': 'model_input', 'step': self.step,
                                    'img': shapes(data.get('img'))}) + '\n')

    def after_model(self, module, args, output):
        self.audit.write(json.dumps({'event': 'trajectory', 'step': self.step,
                                    'ego_fut_preds': plain(output[0]['pts_bbox']['ego_fut_preds'])}) + '\n')

    def run_step(self, input_data, timestamp):
        start = time.monotonic()
        names = ['CAM_FRONT', 'CAM_FRONT_LEFT', 'CAM_FRONT_RIGHT',
                 'CAM_BACK', 'CAM_BACK_LEFT', 'CAM_BACK_RIGHT']
        images = [input_data[n][1][:, :, :3] for n in names]
        if not self.videos:
            for name, size in [('front', (800, 450)), ('surround', (1440, 540))]:
                writer = cv2.VideoWriter(str(self.audit_root / (name + '.mp4')),
                                         cv2.VideoWriter_fourcc(*'mp4v'), 20, size)
                if not writer.isOpened():
                    raise RuntimeError('Could not open audit video ' + name)
                self.videos.append(writer)
        self.videos[0].write(cv2.resize(images[0], (800, 450)))
        tiles = []
        for name, img in zip(names, images):
            tile = cv2.resize(img, (480, 270))
            cv2.putText(tile, name, (12, 24), cv2.FONT_HERSHEY_SIMPLEX, .6, (0, 255, 255), 1)
            tiles.append(tile)
        self.videos[1].write(np.concatenate([np.concatenate(tiles[:3], axis=1),
                                            np.concatenate(tiles[3:], axis=1)], axis=0))
        self.audit.write(json.dumps({'event': 'sensors_received', 'timestamp': timestamp,
                                    'camera_frames': {n: int(input_data[n][0]) for n in names},
                                    'camera_shapes': {n: list(input_data[n][1].shape) for n in names}}) + '\n')
        control = super().run_step(input_data, timestamp)
        self.audit.write(json.dumps(plain({'event': 'control', 'step': self.step,
                                          'timestamp': timestamp, 'wall_seconds': time.monotonic() - start,
                                          'steer': control.steer, 'throttle': control.throttle,
                                          'brake': control.brake, 'native_pid': self.pid_metadata,
                                          'metrics': self.metric_info.get(self.step),
                                          'cuda_peak_allocated': torch.cuda.max_memory_allocated(),
                                          'cuda_peak_reserved': torch.cuda.max_memory_reserved()})) + '\n')
        return control

    def destroy(self):
        for writer in getattr(self, 'videos', []):
            writer.release()
        if hasattr(self, 'audit'):
            self.audit.close()
        return super().destroy()
