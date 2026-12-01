"""Camera-only placement/visibility check. Replays saved poses; no policy data."""
import json
from pathlib import Path
import queue
import subprocess
import sys
import time
import xml.etree.ElementTree as ET

import carla
import numpy as np
from earlier_merge_support import rig_specs, extend_flow, shifted_positions, depth_visibility, decode_depth, arc_stations, lane_overlap

run = Path(sys.argv[1])
root = Path('/home/ubuntu/orion-runtime')
sys.path.insert(0, str(root / 'carla-pythonapi/PythonAPI/carla'))
from agents.navigation.global_route_planner import GlobalRoutePlanner
from traffic_wrapper import layout

baseline = root / 'runs/rear-left-run01-seed1-v1'
controls = [json.loads(l) for l in (baseline / 'audit/policy.jsonl').open() if '"event": "control"' in l]
first = min(controls, key=lambda d: abs(d['timestamp'] - 31.7))
speed = first['native_pid']['speed'] + 5
client = None
deadline = time.monotonic() + 300
while time.monotonic() < deadline:
    try:
        client = carla.Client('127.0.0.1', 2000)
        client.set_timeout(2)
        client.get_server_version()
        break
    except RuntimeError:
        time.sleep(1)
else:
    raise RuntimeError('CARLA readiness timeout')
client.set_timeout(180)
world = client.load_world('Town12')
before = world.get_settings()
settings = world.get_settings()
settings.synchronous_mode = True
settings.fixed_delta_seconds = .05
settings.spectator_as_ego = True
settings.tile_stream_distance = 650
world.apply_settings(settings)
route = ET.parse(str(run / 'route.xml')).find('route')
weather = world.get_weather()
for k, v in route.find('weathers/weather').attrib.items():
    if hasattr(weather, k):
        setattr(weather, k, float(v))
world.set_weather(weather)
flow, _, merge, old_gate, placements = layout(GlobalRoutePlanner(world.get_map(), 2.), route, carla, {'4-fast': (-52, -37, -22, 7)})
flow = extend_flow(flow, 45)
positions, shifts = shifted_positions(flow, placements['4-fast'], speed, 3)
distances = arc_stations(flow)
initial_stations = [d['station_m'] for d in shifts]
owned = []
buffers = {}
sensors = {}
samples = []
peaks = []
out = run / 'preflight'
out.mkdir(exist_ok=True)

def ego_pose(t):
    r = min(controls, key=lambda d: abs(d['timestamp'] - t))
    p, a = r['metrics']['location'], r['metrics']['rotation']
    return carla.Transform(carla.Location(x=p[0], y=p[1], z=p[2]), carla.Rotation(roll=a[0], pitch=a[1], yaw=a[2]))

try:
    bp = world.get_blueprint_library().find('vehicle.lincoln.mkz_2020')
    bp.set_attribute('role_name', 'hero')
    ego = world.try_spawn_actor(bp, ego_pose(31.7))
    if ego is None:
        raise RuntimeError('Preflight ego spawn failed')
    ego.set_simulate_physics(False)
    owned.append(ego)
    world.get_spectator().set_transform(carla.Transform(ego.get_location() + carla.Location(z=30), carla.Rotation(pitch=-60)))
    for _ in range(5):
        world.tick(30)
    target_types = ['vehicle.lincoln.mkz_2020', 'vehicle.audi.tt', 'vehicle.lincoln.mkz_2017', 'vehicle.lincoln.mkz_2020']
    targets = []
    for wp, kind in zip(positions, target_types):
        bp = world.get_blueprint_library().find(kind)
        bp.set_attribute('role_name', 'placement-only')
        tf = wp.transform
        tf.location.z += .2
        actor = world.try_spawn_actor(bp, tf)
        if actor is None:
            raise RuntimeError('Preflight target spawn failed: %s at %s; ego %s' % (kind, tf, ego.get_transform()))
        actor.set_simulate_physics(False)
        targets.append(actor)
        owned.append(actor)
    for spec in rig_specs(root) + [dict(next(s for s in rig_specs(root) if s['id'] == 'CAM_BACK_LEFT'),
                                        id='DEPTH_BACK_LEFT', width=320, height=180, type='sensor.camera.depth')]:
        bp = world.get_blueprint_library().find(spec['type'])
        for k, v in {'image_size_x': spec['width'], 'image_size_y': spec['height'], 'fov': spec['fov'], 'sensor_tick': .05}.items():
            bp.set_attribute(k, str(v))
        pose = carla.Transform(carla.Location(x=spec['x'], y=spec['y'], z=spec['z']),
                               carla.Rotation(pitch=spec['pitch'], yaw=spec['yaw'], roll=spec['roll']))
        sensor = world.spawn_actor(bp, pose, attach_to=ego)
        q = queue.Queue()
        sensor.listen(q.put)
        sensors[spec['id']], buffers[spec['id']] = sensor, q
        owned.append(sensor)
    for _ in range(5):
        world.tick(30)
    visible_since = None
    maximum = 0.
    first_overlap = None
    before_overlap = None
    target_keys = {(w.road_id, w.lane_id) for w in flow}
    for index in range(101):
        elapsed = index * .05
        ego.set_transform(ego_pose(31.7 + elapsed))
        for actor, station in zip(targets, initial_stations):
            j = min(range(len(flow)), key=lambda j: abs(distances[j] - (station + elapsed*speed)))
            tf = flow[j].transform
            tf.location.z += .2
            actor.set_transform(tf)
        frame = world.tick(30)
        images = {}
        for name, q in buffers.items():
            image = q.get(timeout=20)
            while image.frame < frame:
                image = q.get(timeout=20)
            if image.frame != frame:
                raise RuntimeError('Preflight camera frame mismatch')
            images[name] = image
        _, depth = decode_depth(images['DEPTH_BACK_LEFT'])
        values = [depth_visibility(a, depth, sensors['DEPTH_BACK_LEFT'].get_transform()) for a in targets]
        if values[2]['visible']:
            if visible_since is None:
                visible_since = elapsed
            maximum = max(maximum, elapsed - visible_since)
        else:
            visible_since = None
        overlap, _ = lane_overlap(ego, world.get_map(), target_keys)
        if overlap and first_overlap is None:
            first_overlap, before_overlap = elapsed, maximum
        samples.append({'elapsed': elapsed, 'frame': frame, 'targets': values, 'lane_overlap': overlap})
        if index in [0, 30, 60, 100]:
            for name in ['CAM_BACK_LEFT', 'CAM_BACK', 'CAM_FRONT_LEFT']:
                images[name].save_to_disk(str(out / ('%s-%.2fs.png' % (name, elapsed))))
            peaks.append(int(subprocess.check_output(['nvidia-smi', '--query-gpu=memory.used', '--format=csv,noheader,nounits'], text=True).strip()))
    primary = [r['targets'][2]['visible'] for r in samples]
    eligible_duration = maximum if first_overlap is None else before_overlap
    result = {'policy_episode': False, 'method': 'render-only replay of saved baseline ego poses and shifted traffic along certified lane',
              'staging_speed_reference_mps': speed, 'shift_audit': shifts,
              'primary_meets_3s_preflight': eligible_duration >= 3,
              'primary_max_continuous_s_before_entry': eligible_duration,
              'first_sampled_lane_overlap_elapsed_s': first_overlap,
              'visible_frames_primary': sum(primary),
              'frames': len(samples), 'sampled_peak_gpu_mib': max(peaks), 'samples': samples}
    (out / 'result.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps({k: v for k, v in result.items() if k != 'samples'}), flush=True)
    if eligible_duration < 3:
        raise RuntimeError('Earlier primary target failed continuous3s preflight visibility')
finally:
    for actor in reversed(owned):
        if actor.is_alive:
            if actor.type_id.startswith('sensor.'):
                actor.stop()
            actor.destroy()
    world.apply_settings(before)
