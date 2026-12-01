"""Prepare two explicitly authorized native-flow speed variants, no core edits."""
import hashlib
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

ROOT = Path('/home/ubuntu/orion-runtime')
BASE = ROOT/'runs/town12-collision24-seed1-20261122-v1'
STAGE = ROOT/'runs/highway-two-flowplus5-seed1-20261130-v1'
UPLOAD = Path(__file__).resolve().parent
assert not STAGE.exists(), 'Do not overwrite or relaunch an existing stage'
assert shutil.disk_usage(ROOT).free >= 12*1024**3
versions = json.loads((BASE/'versions.json').read_text())
for name, expected in versions['source_hashes'].items():
    assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == expected, name
STAGE.mkdir()
for name in ['baseline24_agent.py','baseline24_audit.py','agent_fp16.py','orion_smoke_agent.py']:
    shutil.copy2(BASE/name, STAGE/name)
for name in ['highway_plus5_batch.py','prepare_highway_plus5.py','route23771_speed_audit.py']:
    shutil.copy2(UPLOAD/name, STAGE/name)
engine = (BASE/'baseline24_batch.py').read_text()
old = "name = 'orion-b24-' + spec['route_id'] + '-20261122-v1'"
assert engine.count(old) == 1
engine = engine.replace(old, "name = 'orion-highwayplus5-' + spec['route_id'] + '-20261130-v1'")
(STAGE/'baseline24_batch.py').write_text(engine)
entry = (BASE/'baseline24_entry.py').read_text()
needle = 'baseline24_audit.install()'
assert entry.count(needle) == 1
addition = '''
import os,json
from pathlib import Path
case = json.loads((Path(os.environ['ORION_AUDIT_DIR']).parent/'case.json').read_text())
import route23771_speed_audit
route23771_speed_audit.install(case['target_speed_mps'],case['scenario'])
'''
(STAGE/'baseline24_entry.py').write_text(entry.replace(needle,needle+addition))
rows = []
for rid,scenario in [('23771','MergerIntoSlowTrafficV2'),('23659','HighwayExit')]:
    source = BASE/('route-'+rid)/'route.xml'
    tree = ET.parse(source)
    node = tree.getroot().find('route/scenarios/scenario')
    assert node.get('type') == scenario
    flow = node.find('flow_speed')
    assert float(flow.get('value')) == 10
    flow.set('value','15')
    run = STAGE/('route-'+rid)
    run.mkdir()
    tree.write(run/'route.xml',encoding='utf-8',xml_declaration=True)
    check = ET.parse(run/'route.xml')
    check.getroot().find('route/scenarios/scenario/flow_speed').set('value','10')
    assert ET.tostring(check.getroot()) == ET.tostring(ET.parse(source).getroot())
    case = dict(route_id=rid,scenario=scenario,baseline_speed_mps=10,target_speed_mps=15,
                delta_mps=5,seed=1,custom_variant=True,
                original_route_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
                route_sha256=hashlib.sha256((run/'route.xml').read_bytes()).hexdigest())
    (run/'case.json').write_text(json.dumps(case,indent=2)+'\n')
    rows.append(case)
manifest = dict(stage=str(STAGE),routes=rows,seed=1,attempts_per_route=1,retries=0,
    policy='Frozen official ORION FP16, unchanged controller/calibration/current versions',
    only_scenario_change='ActorFlow target speed 10 -> 15 m/s, original flow plus 5; not ego-relative',
    unchanged=['route','weather','source/sink','spacing','activation/spawn timing','initial population'],
    predecessor='Independent newly authorized two-route batch; does not resume blocked baseline routes',
    supersedes_unrun_pilot=str(ROOT/'runs/route23771-flow13-seed1-20261122-v1'),
    reviews='deferred',masks=False,training=False,safeplan=False,
    checkpoint_sha256=json.loads((BASE/'manifest.json').read_text())['checkpoint_sha256'],
    outer_wall_seconds=7200,client_timeout=600,disk_floor_gib=8,launch_reserve_gib=12,
    bulk_backup=False,auto_shutdown=False)
(STAGE/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
shutil.copy2(BASE/'versions.json',STAGE/'versions.json')
monitor = (BASE/'baseline24_monitor.py').read_text().replace("str(stage / 'baseline24_batch.py')", "str(stage / 'highway_plus5_batch.py')")
(STAGE/'baseline24_monitor.py').write_text(monitor)
for p in STAGE.glob('*.py'):
    compile(p.read_text(),str(p),'exec')
(STAGE/'preflight.json').write_text(json.dumps(dict(passed=True,routes=2,
    route_changes_verified='Only flow_speed 10 -> 15 in each original route XML',
    native_sources_unchanged=True),indent=2)+'\n')
print(json.dumps(dict(stage=str(STAGE),prepared=True,launched=False,routes=rows)))
