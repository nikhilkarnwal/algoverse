"""Geometry and passive visibility measurement for the earlier Run1 pilot."""
import ast
import math
from pathlib import Path
import carla
import numpy as np


def rig_specs(root):
    tree = ast.parse((Path(root) / 'Orion/team_code/orion_b2d_agent.py').read_text())
    method = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'sensors')
    ns = {'IS_BENCH2DRIVE': True}
    exec(compile(ast.Module(body=[method], type_ignores=[]), '<official sensor rig>', 'exec'), ns)
    return [s for s in ns['sensors'](None) if s['type'] == 'sensor.camera.rgb']


def extend_flow(flow, metres=45):
    prefix = []
    current = flow[0]
    total = 0.
    while total < metres:
        candidates = [w for w in current.previous(1.) if w.lane_type == carla.LaneType.Driving]
        heading = current.transform.get_forward_vector()
        candidates = [w for w in candidates if w.transform.get_forward_vector().dot(heading) > .85]
        if not candidates:
            raise RuntimeError('No continuous upstream driving lane')
        candidates.sort(key=lambda w: (w.road_id != current.road_id,
                                      -w.transform.get_forward_vector().dot(heading)))
        if len(candidates) > 1 and candidates[0].road_id != current.road_id:
            raise RuntimeError('Ambiguous upstream predecessor; placement not certified')
        previous = candidates[0]
        distance = previous.transform.location.distance(current.transform.location)
        if not .1 < distance < 2.5:
            raise RuntimeError('Invalid upstream geometry step')
        prefix.append(previous)
        total += distance
        current = previous
    return list(reversed(prefix)) + list(flow)


def arc_stations(flow):
    result = [0.]
    for a, b in zip(flow, flow[1:]):
        result.append(result[-1] + a.transform.location.distance(b.transform.location))
    return result


def shifted_positions(flow, base_positions, speed, lead=3.):
    distances = arc_stations(flow)
    positions, audit = [], []
    for base in base_positions:
        i = min(range(len(flow)), key=lambda j: flow[j].transform.location.distance(base.transform.location))
        target = distances[i] - speed * lead
        if not 2 < target < distances[-1] - 4:
            raise RuntimeError('Earlier staging exceeds certified upstream corridor')
        j = min(range(len(flow)), key=lambda j: abs(distances[j] - target))
        positions.append(flow[j])
        audit.append({'requested_upstream_m': speed * lead,
                      'resolved_upstream_m': distances[i] - distances[j],
                      'station_m': distances[j], 'road': flow[j].road_id, 'lane': flow[j].lane_id})
    if any(a.transform.location.distance(b.transform.location) < 8 for a, b in zip(positions, positions[1:])):
        raise RuntimeError('Earlier spawn points overlap or are bunched')
    return positions, audit


def depth_visibility(actor, depth, camera_transform, width=320, height=180, fov=70):
    """Depth/OBB surface agreement, constrained to ORION's retained crop.

    This measures rendered surfaces, not mere bounding-box presence. It remains
    a conservative geometric certificate; saved RGB footage is also reviewed.
    """
    if not actor.is_alive:
        return {'visible': False, 'reason': 'actor not alive'}
    camera = np.asarray(camera_transform.get_matrix(), dtype=float)
    inv_camera = np.linalg.inv(camera)
    transform = actor.get_transform()
    bbox = actor.bounding_box
    box_to_world = np.asarray(transform.get_matrix()) @ np.asarray(carla.Transform(bbox.location, bbox.rotation).get_matrix())
    camera_to_box = np.linalg.inv(box_to_world) @ camera
    focal = width / (2 * math.tan(math.radians(fov) / 2))
    vertices = np.asarray([[v.x, v.y, v.z, 1.] for v in bbox.get_world_vertices(transform)])
    points = (inv_camera @ vertices.T).T
    if np.any(points[:, 0] < .1):
        return {'visible': False, 'reason': 'bbox crosses camera plane'}
    u = focal * points[:, 1] / points[:, 0] + width / 2
    v = -focal * points[:, 2] / points[:, 0] + height / 2
    raw_box = [float(min(u)), float(min(v)), float(max(u)), float(max(v))]
    # Native input crops top100/900pixels:20rows at this depth resolution.
    x0, x1 = max(0, int(np.floor(min(u)))), min(width - 1, int(np.ceil(max(u))))
    y0, y1 = max(20, int(np.floor(min(v)))), min(height - 1, int(np.ceil(max(v))))
    if x1 - x0 < 6 or y1 - y0 < 4:
        return {'visible': False, 'reason': 'outside retained crop or too small', 'bbox': raw_box}
    area = max(1., (max(u) - min(u)) * (max(v) - min(v)))
    retained = min(1., (x1 - x0) * (y1 - y0) / area)
    xx, yy = np.meshgrid(np.arange(x0, x1 + 1), np.arange(y0, y1 + 1))
    rays = np.stack([np.ones_like(xx), (xx - width / 2) / focal,
                     -(yy - height / 2) / focal], axis=-1)
    directions = rays @ camera_to_box[:3, :3].T
    origin = camera_to_box[:3, 3]
    extent = np.asarray([bbox.extent.x, bbox.extent.y, bbox.extent.z])
    safe = np.where(abs(directions) < 1e-10, 1e-10, directions)
    ta, tb = (-extent - origin) / safe, (extent - origin) / safe
    near = np.max(np.minimum(ta, tb), axis=-1)
    far = np.min(np.maximum(ta, tb), axis=-1)
    valid = (far >= np.maximum(near, 0)) & (far > 0)
    rendered = depth[y0:y1 + 1, x0:x1 + 1]
    matches = valid & (rendered >= near - .25) & (rendered <= far + .25)
    pixels = int(matches.sum())
    fraction = pixels / max(1, int(valid.sum()))
    return {'visible': bool(pixels >= 25 and fraction >= .5 and retained >= .5),
            'pixels': pixels, 'surface_fraction': fraction, 'retained_fraction': retained,
            'bbox': [x0, y0, x1, y1], 'model_bbox': [2*x0, 4*y0-80, 2*x1, 4*y1-80],
            'actor_id': actor.id, 'actor_type': actor.type_id}


def decode_depth(image):
    raw = np.frombuffer(image.raw_data, np.uint8).reshape(image.height, image.width, 4)
    return raw, (raw[:, :, 2].astype(float) + 256 * raw[:, :, 1] + 65536 * raw[:, :, 0]) / 16777215 * 1000


def lane_overlap(ego, road_map, target_keys):
    transform = ego.get_transform()
    vertices = list(ego.bounding_box.get_world_vertices(transform))
    xy = sorted(set((round(v.x, 5), round(v.y, 5)) for v in vertices))
    centre = transform.location
    # Corners plus samples toward each corner catch the first footprint overlap.
    samples = [(centre.x + f*(x-centre.x), centre.y + f*(y-centre.y))
               for x, y in xy for f in [.5, .75, 1.]]
    hits = []
    for x, y in samples:
        w = road_map.get_waypoint(carla.Location(x=x, y=y, z=centre.z),
                                 project_to_road=False, lane_type=carla.LaneType.Driving)
        if w is not None and (w.road_id, w.lane_id) in target_keys:
            hits.append({'x': x, 'y': y, 'road': w.road_id, 'lane': w.lane_id})
    return bool(hits), hits
