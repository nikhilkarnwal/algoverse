"""Prepare, but do not launch, one explicitly selected route-23771 speed pilot."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import xml.etree.ElementTree as ET

ROOT = Path('/home/ubuntu/orion-runtime')
BASE = ROOT / 'runs/town12-collision24-seed1-20261122-v1'
UPLOAD = Path(__file__).resolve().parent
assert sys.argv[1:] == ['fixed13'], 'Only the explicitly selected 13m/s variant is supported'
STAGE = ROOT / 'runs/route23771-flow13-seed1-20261122-v1'
assert not STAGE.exists(), 'Do not overwrite a stage or relaunch a pilot'
assert shutil.disk_usage(ROOT).free >= 12*1024**3
versions = json.loads((BASE / 'versions.json').read_text())
for name, expected in versions['source_hashes'].items():
    assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == expected, name
STAGE.mkdir()
for name in ['baseline24_agent.py', 'baseline24_audit.py', 'agent_fp16.py', 'orion_smoke_agent.py']:
    shutil.copy2(BASE/name, STAGE/name)
for name in ['route23771_speed_audit.py', 'route23771_speed_queue.py', 'prepare_route23771_speed.py']:
    shutil.copy2(UPLOAD/name, STAGE/name)
engine = (BASE/'baseline24_batch.py').read_text()
original = "name = 'orion-b24-' + spec['route_id'] + '-20261122-v1'"
assert engine.count(original) == 1
engine = engine.replace(original, "name = 'orion-23771-flow13-seed1-20261122-v1'")
(STAGE/'baseline24_batch.py').write_text(engine)
entry = (BASE/'baseline24_entry.py').read_text()
needle = 'baseline24_audit.install()'
assert entry.count(needle) == 1
entry = entry.replace(needle, needle + '\nimport route23771_speed_audit\nroute23771_speed_audit.install(13.0)')
(STAGE/'baseline24_entry.py').write_text(entry)
source = BASE/'route-23771/route.xml'
tree = ET.parse(source)
flow = tree.getroot().find('route/scenarios/scenario/flow_speed')
assert flow is not None and float(flow.get('value')) == 10
assert tree.getroot().find('route').get('id') == '23771'
assert len(tree.getroot().findall('route/scenarios/scenario')) == 1
flow.set('value', '13')
run = STAGE/'route-23771'
run.mkdir()
tree.write(run/'route.xml', encoding='utf-8', xml_declaration=True)
check = ET.parse(run/'route.xml')
check.getroot().find('route/scenarios/scenario/flow_speed').set('value', '10')
assert ET.tostring(check.getroot()) == ET.tostring(ET.parse(source).getroot())
manifest = dict(stage=str(STAGE), baseline=str(BASE), seed=1, custom_variant=True,
    official_benchmark_result=False, attempts_per_route=1, retries=0,
    policy='Same frozen ORION FP16/current controller/calibration and versions',
    change=dict(field='MergerIntoSlowTrafficV2.flow_speed', baseline_mps=10, pilot_mps=13),
    unchanged=['route','weather','spawn source/sink','spacing interval','spawn/activation timing',
               'initial actor population','scenario controls','ego policy','seed'],
    routes=[dict(route_id='23771', town='Town12', scenario='MergerIntoSlowTrafficV2')],
    queue_rule='Wait for all 24 baseline cases to finish without infrastructure blockers and idle GPU/containers',
    original_route_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
    pilot_route_sha256=hashlib.sha256((run/'route.xml').read_bytes()).hexdigest(),
    checkpoint_sha256=json.loads((BASE/'manifest.json').read_text())['checkpoint_sha256'],
    reviews='deferred', masks=False, training=False, safeplan=False,
    recording='Six-camera video/native frames, collision/state/trajectory/control telemetry and flow-speed audit',
    outer_wall_seconds=7200, client_timeout=600, disk_floor_gib=8, launch_reserve_gib=12,
    bulk_backup=False, auto_shutdown=False)
(STAGE/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
shutil.copy2(BASE/'versions.json', STAGE/'versions.json')
monitor = (BASE/'baseline24_monitor.py').read_text()
assert "str(stage / 'baseline24_batch.py')" in monitor
monitor = monitor.replace("str(stage / 'baseline24_batch.py')", "str(stage / 'route23771_speed_queue.py')")
(STAGE/'baseline24_monitor.py').write_text(monitor)
for p in STAGE.glob('*.py'):
    compile(p.read_text(),str(p),'exec')
(STAGE/'preflight.json').write_text(json.dumps(dict(passed=True, only_route_change='flow_speed 10 -> 13 m/s',
    live_activation_and_actual_speeds='Must be verified from saved flow audit, not assumed'),indent=2)+'\n')
print(json.dumps(dict(stage=str(STAGE), prepared=True, launched=False, target_speed_mps=13)))
