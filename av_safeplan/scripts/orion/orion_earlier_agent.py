"""Frozen ORION plus a passive rear-left depth visibility observer."""
import json
import queue
from pathlib import Path

import carla
import cv2
import numpy as np
from orion_smoke_agent import SmokeAgent, plain
from srunner.scenariomanager.carla_data_provider import CarlaDataProvider as CDP
from earlier_merge_support import decode_depth, depth_visibility, lane_overlap


def audit_dumps(value):
    return json.dumps(plain(value))


def get_entry_point():
    return 'EarlierAgent'


class EarlierAgent(SmokeAgent):
    def setup(self, config):
        super().setup(config)
        self.visibility_log = (self.audit_root / 'visibility.jsonl').open('x', buffering=1)
        self.depth_queue = queue.Queue(maxsize=12)
        self.depth_sensor = None
        self.visibility_since = {}
        self.maximum = {}
        self.partial_since = {}
        self.partial_maximum = {}
        self.last_frame = None
        self.merge_entry = None
        self.before_merge = {}
        self.depth_dir = self.audit_root / 'rear-left-depth'
        self.depth_dir.mkdir()
        ego = CDP.get_hero_actor()
        if ego is None:
            raise RuntimeError('No ego available for passive depth observer')
        self.ego_observed = ego
        self.map_observed = CDP.get_map()
        spec = next(s for s in self.sensors() if s['id'] == 'CAM_BACK_LEFT')
        bp = CDP.get_world().get_blueprint_library().find('sensor.camera.depth')
        for k, v in {'image_size_x': 320, 'image_size_y': 180, 'fov': spec['fov'], 'sensor_tick': .05}.items():
            bp.set_attribute(k, str(v))
        pose = carla.Transform(carla.Location(x=spec['x'], y=spec['y'], z=spec['z']),
                               carla.Rotation(pitch=spec['pitch'], yaw=spec['yaw'], roll=spec['roll']))
        self.depth_sensor = CDP.get_world().spawn_actor(bp, pose, attach_to=ego)
        def receive(image):
            try:
                self.depth_queue.put_nowait(image)
            except queue.Full:
                try:
                    self.depth_queue.get_nowait()
                except queue.Empty:
                    pass
                try:
                    self.depth_queue.put_nowait(image)
                except queue.Full:
                    pass
        self.depth_sensor.listen(receive)
        self.visibility_log.write(audit_dumps({'event': 'observer_setup', 'policy_input': False,
                                              'camera': 'CAM_BACK_LEFT', 'depth_size': [320, 180],
                                              'depth_actor_id': self.depth_sensor.id}) + '\n')

    def observe(self, input_data, timestamp):
        frame = int(input_data['CAM_BACK_LEFT'][0])
        image = None
        try:
            while True:
                candidate = self.depth_queue.get(timeout=2)
                if candidate.frame == frame:
                    image = candidate
                    break
                if candidate.frame > frame:
                    break
        except queue.Empty:
            pass
        continuous = self.last_frame is not None and frame == self.last_frame + 1
        self.last_frame = frame
        targets = list(getattr(CDP, '_earlier_targets', []))
        keys = getattr(CDP, '_earlier_flow_lane_keys', set())
        overlap, samples = lane_overlap(self.ego_observed, self.map_observed, keys) if keys else (False, [])
        values = []
        raw = depth = None
        if image is not None:
            raw, depth = decode_depth(image)
        camera_transform = self.depth_sensor.get_transform()
        for rank, actor in enumerate(targets, 1):
            v = depth_visibility(actor, depth, camera_transform) if depth is not None else {
                'visible': False, 'reason': 'same-frame depth missing', 'actor_id': actor.id}
            if v['visible'] and continuous:
                self.visibility_since.setdefault(actor.id, timestamp)
            elif v['visible']:
                self.visibility_since[actor.id] = timestamp
            else:
                self.visibility_since.pop(actor.id, None)
            duration = timestamp - self.visibility_since.get(actor.id, timestamp)
            self.maximum[actor.id] = max(self.maximum.get(actor.id, 0.), duration)
            partial = bool(v.get('pixels', 0) >= 25 and v.get('surface_fraction', 0.) >= .2 and v.get('retained_fraction', 0.) >= .5)
            if partial and continuous:
                self.partial_since.setdefault(actor.id, timestamp)
            elif partial:
                self.partial_since[actor.id] = timestamp
            else:
                self.partial_since.pop(actor.id, None)
            partial_duration = timestamp - self.partial_since.get(actor.id, timestamp)
            self.partial_maximum[actor.id] = max(self.partial_maximum.get(actor.id, 0.), partial_duration)
            v.update(partially_visible=partial, partial_continuous_seconds=partial_duration,
                     partial_maximum_continuous_seconds=self.partial_maximum[actor.id])
            v.update(rank_from_rear=rank, continuous_seconds=duration,
                     maximum_continuous_seconds=self.maximum[actor.id])
            if actor.is_alive:
                tf = actor.get_transform()
                v['actor_world_matrix'] = tf.get_matrix()
                v['bbox_extent'] = [actor.bounding_box.extent.x, actor.bounding_box.extent.y, actor.bounding_box.extent.z]
            values.append(v)
        if self.merge_entry is None and overlap and targets:
            self.merge_entry = timestamp
            self.before_merge = {str(a.id): self.maximum.get(a.id, 0.) for a in targets}
            self.visibility_log.write(audit_dumps({'event': 'first_target_lane_overlap', 'timestamp': timestamp,
                                                  'frame': frame, 'sampled_footprint_hits': samples,
                                                  'max_visibility_before_entry': self.before_merge,
                                                  'max_partial_visibility_at_entry': {str(a.id): self.partial_maximum.get(a.id, 0.) for a in targets},
                                                  'primary_rank': 3, 'primary_actor_id': targets[2].id,
                                                  'primary_meets_3s': self.maximum.get(targets[2].id, 0.) >= 3}) + '\n')
        if targets and raw is not None:
            cv2.imwrite(str(self.depth_dir / ('%08d.png' % frame)), raw)
        self.visibility_log.write(audit_dumps({'event': 'visibility', 'timestamp': timestamp,
                                              'frame': frame, 'depth_frame': image.frame if image is not None else None,
                                              'camera_world_matrix': camera_transform.get_matrix(),
                                              'ego_world_matrix': self.ego_observed.get_transform().get_matrix(),
                                              'lane_overlap': overlap, 'first_overlap_time': self.merge_entry,
                                              'targets': values}) + '\n')

    def run_step(self, input_data, timestamp):
        self.observe(input_data, timestamp)
        # No observer data, overlay, depth or control modification enters ORION.
        return super().run_step(input_data, timestamp)

    def destroy(self):
        if getattr(self, 'depth_sensor', None) is not None and self.depth_sensor.is_alive:
            self.depth_sensor.stop()
            self.depth_sensor.destroy()
        if hasattr(self, 'visibility_log'):
            self.visibility_log.write(audit_dumps({'event': 'visibility_summary',
                                                  'first_target_lane_overlap_s': self.merge_entry,
                                                  'max_visibility_before_entry': self.before_merge,
                                                  'max_visibility_total': self.maximum,
                                                  'max_partial_visibility_total': self.partial_maximum,
                                                  'method': 'same-frame depth/OBB surface match plus RGB review'}) + '\n')
            self.visibility_log.close()
        return super().destroy()
