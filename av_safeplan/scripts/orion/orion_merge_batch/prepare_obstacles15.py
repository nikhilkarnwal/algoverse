"""Freeze the fifteen authorized original Town12 obstacle/bicycle routes."""
import ast
import copy
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import xml.etree.ElementTree as ET

ROOT = Path('/home/ubuntu/orion-runtime')
BASE = ROOT/'runs/town12-collision24-seed1-20261122-v1'
STAGE = ROOT/'runs/town12-obstacles15-seed1-20261130-v1'
UPLOAD = Path(__file__).resolve().parent
GROUPS = {
    'Accident': ['2534', '2539'],
    'AccidentTwoWays': ['1852', '2643'],
    'ConstructionObstacle': ['2509', '2513'],
    'ConstructionObstacleTwoWays': ['1825', '1833', '2606', '20920'],
    'CrossingBicycleFlow': ['3086', '3090', '3093', '3099', '3100'],
}

def sha(p):
    h = hashlib.sha256()
    with p.open('rb') as f:
        for block in iter(lambda: f.read(8*1024**2), b''):
            h.update(block)
    return h.hexdigest()

assert not STAGE.exists(), 'Never overwrite or relaunch an existing batch'
assert shutil.disk_usage(ROOT).free >= 12*1024**3
old = json.loads((BASE/'manifest.json').read_text())
versions = json.loads((BASE/'versions.json').read_text())
for name, expected in versions['source_hashes'].items():
    assert sha(ROOT/name) == expected, name
for name in ['Orion', 'Bench2Drive']:
    assert subprocess.check_output(['git','-C',str(ROOT/name),'rev-parse','HEAD'], text=True).strip() == versions[name]
assert subprocess.check_output(['docker','image','inspect','av-safeplan/carla:0.9.15-town12','--format','{{.Id}}'],text=True).strip() == versions['docker_image']
assert sha(ROOT/'models/Orion.pth') == old['checkpoint_sha256']
source = BASE/'bench2drive-town12-104.xml'
assert sha(source) == old['inventory_sha256']
nodes = {r.get('id'):r for r in ET.parse(source).getroot().findall('route')}
classes = {}
for p in (ROOT/'Bench2Drive/scenario_runner/srunner/scenarios').glob('*.py'):
    for n in ast.walk(ast.parse(p.read_text())):
        if isinstance(n, ast.ClassDef): classes[n.name] = p
assert sum(map(len,GROUPS.values())) == 15
for typ, ids in GROUPS.items():
    assert typ in classes, typ
    for rid in ids:
        node = nodes[rid]
        assert node.get('town') == 'Town12'
        assert [s.get('type') for s in node.findall('scenarios/scenario')] == [typ]
previous = ROOT/'runs/town12-remaining4-seed1-20261130-v1'
assert (previous/'launch.json').exists() and (previous/'status.json').exists()
STAGE.mkdir()
for name in ['baseline24_agent.py','baseline24_audit.py','baseline24_entry.py','agent_fp16.py','orion_smoke_agent.py','versions.json']:
    shutil.copy2(BASE/name,STAGE/name)
for name in ['prepare_obstacles15.py','obstacles15_queue.py']:
    shutil.copy2(UPLOAD/name,STAGE/name)
shutil.copy2(source,STAGE/source.name)
engine=(BASE/'baseline24_batch.py').read_text()
needle="name = 'orion-b24-' + spec['route_id'] + '-20261122-v1'"
assert engine.count(needle)==1
(STAGE/'baseline24_batch.py').write_text(engine.replace(needle,"name = 'orion-obstacles15-' + spec['route_id'] + '-20261130-v1'"))
monitor=(BASE/'baseline24_monitor.py').read_text().replace("str(stage / 'baseline24_batch.py')","str(stage / 'obstacles15_queue.py')")
(STAGE/'baseline24_monitor.py').write_text(monitor)
(STAGE/'scenario-source').mkdir()
rows=[]
for typ,ids in GROUPS.items():
    shutil.copy2(classes[typ],STAGE/'scenario-source'/classes[typ].name)
    for rid in ids:
        run=STAGE/('route-'+rid);run.mkdir()
        tree=ET.Element('routes');tree.append(copy.deepcopy(nodes[rid]))
        ET.ElementTree(tree).write(run/'route.xml',encoding='utf-8',xml_declaration=True)
        assert ET.tostring(ET.parse(run/'route.xml').getroot().find('route')) == ET.tostring(nodes[rid])
        rows.append(dict(route_id=rid,town='Town12',scenario_type=typ,
                         scenarios=[dict(s.attrib) for s in nodes[rid].findall('scenarios/scenario')],
                         route_sha256=sha(run/'route.xml')))
manifest=dict(stage=str(STAGE),routes=rows,groups=GROUPS,seed=1,attempts_per_route=1,retries=0,
              wait_for=str(previous),predecessor_cases=4,
              policy='Frozen ORION FP16/current versions/native controller and calibration',
              original_scenarios=True,custom_traffic=False,training=False,safeplan=False,
              reviews='deferred',masks=False,checkpoint_sha256=old['checkpoint_sha256'],
              inventory_sha256=sha(source),outer_wall_seconds=7200,client_timeout=600,
              disk_floor_gib=8,launch_reserve_gib=12,bulk_backup=False,auto_shutdown=False,
              stop_on_infrastructure_failure=True)
(STAGE/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
for p in STAGE.glob('*.py'):compile(p.read_text(),str(p),'exec')
(STAGE/'preflight.json').write_text(json.dumps(dict(passed=True,routes=15,groups=GROUPS,
    original_route_nodes_unchanged=True,checkpoint_and_native_versions_verified=True,
    native_scenario_classes_present=True,live_activation='Must be checked from each run; static preflight is not activation proof'),indent=2)+'\n')
print(json.dumps(dict(prepared=True,stage=str(STAGE),groups=GROUPS,routes=15)))
