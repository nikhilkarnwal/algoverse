"""Prepare one revised Run1, preserving all prior source and evidence."""
from pathlib import Path
import ast
import difflib
import hashlib
import json
import shutil

root = Path('/home/ubuntu/orion-runtime')
baseline = root / 'runs/rear-left-run01-seed1-v1'
run = root / 'runs/rear-left-run01-earlier3s-seed1-v1'
run.mkdir(exist_ok=False)
for name in ['route.xml', 'agent_fp16.py']:
    shutil.copy2(str(baseline / name), str(run / name))
original = (baseline / 'traffic_wrapper.py').read_text()
text = original.replace('import xml.etree.ElementTree as ET',
                        'import xml.etree.ElementTree as ET\nfrom earlier_merge_support import extend_flow, shifted_positions')
def replace_once(old, new):
    global text
    assert text.count(old) == 1, old
    text = text.replace(old, new)
replace_once('self.flow, self.distances, merge, gate, placements = layout(planner, route, carla, cases)',
             'self.flow, self.distances, merge, gate, placements = layout(planner, route, carla, cases)\n'
             '            self.flow = extend_flow(self.flow, 45.)\n'
             '            self.distances = stations(self.flow)\n'
             '            self.original_positions = list(placements[case])\n'
             '            CarlaDataProvider._earlier_flow_lane_keys = {(w.road_id, w.lane_id) for w in self.flow}')
replace_once('if loc is None or loc.distance(self.gate) > 5:',
             'if loc is None or GameTime.get_time() < 31.7:')
replace_once('self._speed = ego_speed + 5.0 if fast else SPEED',
             'self._speed = ego_speed + 5.0 if fast else SPEED\n'
             '                self.positions, shift_audit = shifted_positions(self.flow, self.original_positions, self._speed, 3.)\n'
             '                emit("earlier_placement_resolved", baseline_spawn_s=34.7, earlier_spawn_s=31.7, lead_s=3., shift_audit=shift_audit)')
replace_once('                emit("staged", expected=len(self.positions), actor_ids=[a.id for a in self._actor_list],',
             '                CarlaDataProvider._earlier_targets = list(self._actor_list)\n'
             '                emit("staged", expected=len(self.positions), actor_ids=[a.id for a in self._actor_list],')
replace_once('if len(self._actor_list) not in (3, 4):', 'if len(self._actor_list) != 4:')
ast.parse(text)
(run / 'traffic_wrapper.py').write_text(text)
(run / 'traffic-change.diff').write_text(''.join(difflib.unified_diff(original.splitlines(True), text.splitlines(True), fromfile='baseline/traffic_wrapper.py', tofile='earlier3s/traffic_wrapper.py')))
launch = (baseline / 'launch.py').read_text().replace('rear-left-run01-seed1-v1', 'rear-left-run01-earlier3s-seed1-v1')
launch = launch.replace("str(root / 'orion_smoke_agent.py')", "str(run / 'orion_earlier_agent.py')")
launch = launch.replace("os.killpg(process.pid, signal.SIGTERM)", "os.kill(process.pid, signal.SIGINT)")
launch = launch.replace("assert (root / 'logs/model-assets-verified.json').exists(), 'Unverified weights'",
                        "assert (root / 'logs/model-assets-verified.json').exists(), 'Unverified weights'\n"
                        "assert json.loads((run/'preflight/result.json').read_text())['primary_meets_3s_preflight'], 'Visibility preflight failed'")
ast.parse(launch)
(run / 'launch.py').write_text(launch)
manifest = {'baseline': str(baseline), 'run': str(run), 'policy': 'unchanged frozen official ORION FP16',
            'seed': 1, 'count': 4, 'baseline_spawn_s': 34.7, 'spawn_s': 31.7,
            'upstream_rule': '3.0 * target_speed_mps along extended traffic lane',
            'speed_rule': 'ego horizontal speed at new staging+5m/s held as target',
            'extra_observer': 'rear-left320x180 depth, passive, not a policy input',
            'visibility_target': 'primary rank3 >=3s continuous depth-confirmed and RGB-reviewed before first sampled ego target-lane overlap',
            'source_route_sha256': hashlib.sha256((baseline / 'route.xml').read_bytes()).hexdigest(),
            'new_route_sha256': hashlib.sha256((run / 'route.xml').read_bytes()).hexdigest(),
            'new_policy_attempts': 0, 'training': False, 'safeplan': False}
(run / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
print(json.dumps(manifest, indent=2))
