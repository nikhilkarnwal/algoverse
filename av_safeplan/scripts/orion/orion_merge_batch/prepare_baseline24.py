"""Stage original routes and preflight the authorized fixed 24-route baseline."""
import ast
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

ROOT = Path('/home/ubuntu/orion-runtime')
STAGE = ROOT / 'runs/town12-collision24-seed1-20261122-v1'
UPLOAD = Path(__file__).resolve().parent
ORDER = [23771, 2201, 23659, 11715, 17563, 17569, 17598, 17635, 28210, 28229,
         28241, 28330, 2084, 2086, 2091, 2881, 3936, 4183, 4468, 4669, 4683,
         2115, 2050, 4937]


def sha(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(8 * 1024**2), b''):
            h.update(block)
    return h.hexdigest()


assert len(ORDER) == len(set(ORDER)) == 24
assert not STAGE.exists(), 'Existing stage must not be overwritten or relaunched'
assert shutil.disk_usage(ROOT).free > 12 * 1024**3
assert not subprocess.check_output(['docker', 'ps', '-q'], text=True).strip()
assert not subprocess.check_output(['nvidia-smi', '--query-compute-apps=pid', '--format=csv,noheader'], text=True).strip()
source = UPLOAD / 'bench2drive-town12-104.xml'
nodes = {int(r.get('id')): r for r in ET.parse(source).getroot().findall('route')}
classes = set()
for f in (ROOT / 'Bench2Drive/scenario_runner/srunner/scenarios').glob('*.py'):
    classes.update(n.name for n in ast.walk(ast.parse(f.read_text())) if isinstance(n, ast.ClassDef))
for rid in ORDER:
    assert rid in nodes and nodes[rid].get('town') == 'Town12'
    for s in nodes[rid].findall('scenarios/scenario'):
        assert s.get('type') in classes, (rid, s.get('type'))
checkpoint_sha = sha(ROOT / 'models/Orion.pth')
assert checkpoint_sha == '4977a0505f05883c7d08390c925ef6519053381cb579113c318fb6c0c19d2a06'
assert (ROOT / 'logs/import-preflight-passed.json').exists()
STAGE.mkdir()
shutil.copy2(source, STAGE / source.name)
shutil.copy2(UPLOAD / 'orion-town12-50-route-crosscheck.json', STAGE / 'published-route-crosscheck.json')
for name in ['baseline24_agent.py', 'baseline24_audit.py', 'baseline24_batch.py', 'prepare_baseline24.py']:
    shutil.copy2(UPLOAD / name, STAGE / name)
entry = '''import random
import numpy as np
random.seed(1)
np.random.seed(1)
from srunner.scenariomanager.carla_data_provider import CarlaDataProvider
CarlaDataProvider._random_seed = 1
CarlaDataProvider._rng = np.random.RandomState(1)
import baseline24_audit
baseline24_audit.install()
from leaderboard.leaderboard_evaluator import main
main()
'''
(STAGE / 'baseline24_entry.py').write_text(entry)
shutil.copy2(ROOT / 'runs/qualified-early3-01-train84-seed1-v2/agent_fp16.py', STAGE / 'agent_fp16.py')
shutil.copy2(ROOT / 'orion_smoke_agent.py', STAGE / 'orion_smoke_agent.py')
rows = []
for rid in ORDER:
    run = STAGE / ('route-' + str(rid))
    run.mkdir()
    tree = ET.Element('routes')
    tree.append(copy.deepcopy(nodes[rid]))
    ET.ElementTree(tree).write(run / 'route.xml', encoding='utf-8', xml_declaration=True)
    assert ET.tostring(ET.parse(run / 'route.xml').getroot().find('route')) == ET.tostring(nodes[rid])
    rows.append(dict(route_id=str(rid), town='Town12',
                     scenarios=[dict(s.attrib) for s in nodes[rid].findall('scenarios/scenario')],
                     route_sha256=sha(run / 'route.xml')))
manifest = dict(stage=str(STAGE), routes=rows, seed=1,
                seed_scope=['TrafficManager', 'Python', 'NumPy', 'Torch', 'CARLADataProvider'],
                provider_seed_note='Explicit seed 1; older launchers left CARLADataProvider at its native default 2000.',
                policy='Frozen official ORION FP16; native controller and calibration',
                original_scenarios=True, custom_traffic=False, training=False, safeplan=False,
                reviews='deferred', masks=False, attempts_per_route=1,
                automatic_continuation='All 24 authorized; first-three recording/runtime audit then continue',
                outer_wall_seconds=7200, client_timeout=600, disk_floor_gib=8, launch_reserve_gib=12,
                bulk_backup=False, auto_shutdown=False,
                inventory_sha256=sha(source), checkpoint_sha256=checkpoint_sha,
                free_disk_bytes=shutil.disk_usage(ROOT).free)
(STAGE / 'manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
versions = {'docker_image': subprocess.check_output(['docker', 'image', 'inspect',
            'av-safeplan/carla:0.9.15-town12', '--format', '{{.Id}}'], text=True).strip()}
for name in ['Orion', 'Bench2Drive']:
    versions[name] = subprocess.check_output(['git', '-C', str(ROOT / name), 'rev-parse', 'HEAD'], text=True).strip()
versions['source_hashes'] = {str(p.relative_to(ROOT)): sha(p) for p in [
    ROOT / 'Orion/team_code/orion_b2d_agent.py', ROOT / 'Orion/adzoo/orion/configs/orion_stage3_agent.py',
    ROOT / 'Bench2Drive/leaderboard/leaderboard/leaderboard_evaluator.py',
    ROOT / 'Bench2Drive/scenario_runner/srunner/scenariomanager/scenarioatomics/atomic_criteria.py']}
(STAGE / 'versions.json').write_text(json.dumps(versions, indent=2) + '\n')
for f in STAGE.glob('*.py'):
    compile(f.read_text(), str(f), 'exec')
(STAGE / 'preflight.json').write_text(json.dumps(dict(passed=True, route_count=24,
    original_xml_verified=True, native_scenario_classes_present=True, checkpoint_verified=True,
    note='Static preflight only; actual activation/video verified per live episode.'), indent=2) + '\n')
print(json.dumps(dict(stage=str(STAGE), passed=True, routes=len(rows), free_gib=shutil.disk_usage(ROOT).free/1024**3)))
