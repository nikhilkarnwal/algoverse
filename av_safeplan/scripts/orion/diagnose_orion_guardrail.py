"""Offline calibration/controller audit. Reads an existing live map, never ticks it."""
import ast
import importlib.util
import json
import math
from pathlib import Path
from types import SimpleNamespace
import sys

import numpy as np

root = Path('/home/ubuntu/orion-runtime')
run = root / 'runs/route2273-seed1-v3'
out = root / 'diagnosis/route2273-guardrail'
out.mkdir(parents=True, exist_ok=True)
source = (root / 'Orion/team_code/orion_b2d_agent.py').read_text()
tree = ast.parse(source)
agent = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'OrionAgent')
setup = next(n for n in agent.body if isinstance(n, ast.FunctionDef) and n.name == 'setup')
names = {'lidar2img', 'lidar2cam', 'lidar2ego'}
assignments = [n for n in setup.body if isinstance(n, ast.Assign)
               and any(isinstance(t, ast.Attribute) and t.attr in names for t in n.targets)]
holder = SimpleNamespace()
exec(compile(ast.Module(body=assignments, type_ignores=[]), '<calibration constants>', 'exec'), {'np': np, 'self': holder})
sensors_method = next(n for n in agent.body if isinstance(n, ast.FunctionDef) and n.name == 'sensors')
ns = {'IS_BENCH2DRIVE': True}
exec(compile(ast.Module(body=[sensors_method], type_ignores=[]), '<sensor constants>', 'exec'), ns)
sensors = {s['id']: s for s in ns['sensors'](None) if s['type'] == 'sensor.camera.rgb' and s['id'] != 'bev'}

rows = [json.loads(line) for line in (run / 'audit/policy.jsonl').open()]
controls = [r for r in rows if r['event'] == 'control']
recorded_setup = next(r for r in rows if r['event'] == 'setup_completed')
calibration = {}
# Model ego is forward/left/up; CARLA ego is forward/right/up.
model_ego_to_carla = np.diag([1., -1., 1., 1.])
unreal_to_optical = np.array([[0., 1., 0., 0.], [0., 0., -1., 0.], [1., 0., 0., 0.], [0., 0., 0., 1.]])
for name, s in sensors.items():
    yaw = math.radians(s['yaw'])
    camera_to_ego = np.eye(4)
    camera_to_ego[:3, :3] = [[math.cos(yaw), -math.sin(yaw), 0.], [math.sin(yaw), math.cos(yaw), 0.], [0., 0., 1.]]
    camera_to_ego[:3, 3] = [s['x'], s['y'], s['z']]
    analytic_ext = unreal_to_optical @ np.linalg.inv(camera_to_ego) @ model_ego_to_carla @ holder.lidar2ego
    k = np.eye(4)
    f = s['width'] / (2 * math.tan(math.radians(s['fov']) / 2))
    k[0, 0] = k[1, 1] = f
    k[0, 2], k[1, 2] = s['width'] / 2, s['height'] / 2
    analytic_projection = k @ analytic_ext
    calibration[name] = {'focal_px': f,
                         'max_extrinsic_abs_error': float(np.max(abs(analytic_ext - holder.lidar2cam[name]))),
                         'max_projection_abs_error': float(np.max(abs(analytic_projection - holder.lidar2img[name]))),
                         'logged_projection_matches_source': bool(np.allclose(recorded_setup['lidar2img'][name], holder.lidar2img[name]))}

spec = importlib.util.spec_from_file_location('native_orion_pid_audit', root / 'Orion/team_code/pid_controller.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
pid = module.PIDController()
errors = {'steer': [], 'throttle': [], 'brake': []}
for r in controls:
    m = r['native_pid']
    steer, throttle, brake, _ = pid.control_pid(np.asarray(m['plan'], dtype=np.float32),
                                             np.asarray(m['speed']), np.asarray(m['local_command_xy ']))
    if brake < .05:
        brake = 0.
    if throttle > brake:
        brake = 0.
    if m['speed'] > 5:
        throttle = 0.
    replay = {'steer': float(np.clip(steer, -1, 1)),
              'throttle': float(np.clip(throttle, 0, .75)), 'brake': float(np.clip(brake, 0, 1))}
    for key in errors:
        errors[key].append(abs(replay[key] - r[key]))

selected = []
for t in [0.05, 5, 10, 15, 17, 18, 19, 20, 21, 21.5, 22, 22.5, 22.75, 23, 24, 30, 80]:
    r = min(controls, key=lambda r: abs(r['timestamp'] - t))
    m = r['native_pid']
    selected.append({'time': r['timestamp'], 'speed': m['speed'],
                     'steer': r['steer'], 'throttle': r['throttle'], 'brake': r['brake'],
                     'desired_speed': m['desired_speed'], 'aim': m['aim'],
                     'aim_angle_deg': 90 * m['angle'], 'far_plan_heading_deg': 90 * m['angle_last'],
                     'navigation_target_angle_deg': 90 * m['angle_target'],
                     'plan': m['plan'], 'location': r['metrics']['location'], 'yaw_deg': r['metrics']['rotation'][2]})

result = {'calibration': calibration,
          'controller_replay_max_abs_error': {k: max(v) for k, v in errors.items()},
          'controller_replay_mean_abs_error': {k: float(np.mean(v)) for k, v in errors.items()},
          'selected_frames': selected, 'policy_steps': len(controls)}

# Static lane geometry only, from the already running comparison server.
try:
    import carla
    import xml.etree.ElementTree as ET
    sys.path.insert(0, str(root / 'carla-pythonapi/PythonAPI/carla'))
    from agents.navigation.global_route_planner import GlobalRoutePlanner
    client = carla.Client('127.0.0.1', 2000)
    client.set_timeout(15)
    road_map = client.get_world().get_map()
    assert road_map.name.split('/')[-1] == 'Town12', road_map.name
    planner = GlobalRoutePlanner(road_map, 1.)
    points = [carla.Location(**{k: float(p.get(k)) for k in ['x', 'y', 'z']})
              for p in ET.parse(str(run / 'route2273.xml')).findall('route/waypoints/position')]
    route = [wp for a, b in zip(points, points[1:]) for wp, _ in planner.trace_route(a, b)]
    route_xy = np.asarray([[w.transform.location.x, w.transform.location.y] for w in route])
    route_yaw = np.radians([w.transform.rotation.yaw for w in route])
    widths = np.asarray([w.lane_width for w in route])
    result['route_geometry'] = {'xy': route_xy.tolist(), 'yaw': route_yaw.tolist(), 'widths': widths.tolist()}
    for r in selected:
        xy = np.asarray(r['location'][:2])
        i = int(np.argmin(np.linalg.norm(route_xy - xy, axis=1)))
        right = np.asarray([-math.sin(route_yaw[i]), math.cos(route_yaw[i])])
        r['lane_heading_deg'] = float(np.degrees(route_yaw[i]))
        r['ego_heading_minus_lane_deg'] = float((r['yaw_deg'] - r['lane_heading_deg'] + 180) % 360 - 180)
        r['ego_cross_track_right_m'] = float((xy - route_xy[i]) @ right)
        r['lane_width_m'] = float(widths[i])
        angle = math.radians(r['yaw_deg'])
        rotation = np.asarray([[math.cos(angle), -math.sin(angle)], [math.sin(angle), math.cos(angle)]])
        # Native model trajectory frame: right/forward, origin at virtual LiDAR.
        local = np.asarray([[p[1] - .39, p[0]] for p in r['plan']])
        r['plan_world'] = (xy + local @ rotation.T).tolist()
except Exception as exc:
    result['geometry_error'] = repr(exc)

(out / 'diagnosis.json').write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps({k: v for k, v in result.items() if k not in ['selected_frames', 'route_geometry']}, indent=2))
for r in selected:
    print(json.dumps({k: v for k, v in r.items() if k not in ['plan', 'plan_world']}))
