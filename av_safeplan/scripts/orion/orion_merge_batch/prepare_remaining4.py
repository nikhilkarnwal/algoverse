"""Prepare the four originally selected, unattempted baseline routes unchanged."""
import hashlib
import json
from pathlib import Path
import shutil

ROOT = Path('/home/ubuntu/orion-runtime')
BASE = ROOT/'runs/town12-collision24-seed1-20261122-v1'
STAGE = ROOT/'runs/town12-remaining4-seed1-20261130-v1'
UPLOAD = Path(__file__).resolve().parent
assert not STAGE.exists(), 'Existing continuation must not be overwritten'
versions = json.loads((BASE/'versions.json').read_text())
for name, sha in versions['source_hashes'].items():
    assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest() == sha, name
old = json.loads((BASE/'manifest.json').read_text())
specs = {r['route_id']:r for r in old['routes']}
for rid in ['4683','2115','2050','4937']:
    assert not (BASE/('route-'+rid)/'attempt-started.json').exists(), 'Original route already attempted'
assert shutil.disk_usage(ROOT).free >= 12*1024**3
STAGE.mkdir()
for name in ['baseline24_agent.py','baseline24_audit.py','baseline24_entry.py','agent_fp16.py','orion_smoke_agent.py','versions.json']:
    shutil.copy2(BASE/name, STAGE/name)
shutil.copy2(UPLOAD/'remaining4_queue.py',STAGE/'remaining4_queue.py')
shutil.copy2(UPLOAD/'prepare_remaining4.py',STAGE/'prepare_remaining4.py')
engine=(BASE/'baseline24_batch.py').read_text()
needle="name = 'orion-b24-' + spec['route_id'] + '-20261122-v1'"
assert engine.count(needle)==1
(STAGE/'baseline24_batch.py').write_text(engine.replace(needle,"name = 'orion-remaining4-' + spec['route_id'] + '-20261130-v1'"))
monitor=(BASE/'baseline24_monitor.py').read_text().replace("str(stage / 'baseline24_batch.py')","str(stage / 'remaining4_queue.py')")
(STAGE/'baseline24_monitor.py').write_text(monitor)
rows=[]
for rid in ['4683','2115','2050','4937']:
    run=STAGE/('route-'+rid);run.mkdir()
    source=BASE/('route-'+rid)/'route.xml'
    shutil.copy2(source,run/'route.xml')
    assert source.read_bytes()==(run/'route.xml').read_bytes()
    rows.append(dict(specs[rid],route_sha256=hashlib.sha256(source.read_bytes()).hexdigest()))
manifest=dict(stage=str(STAGE),routes=rows,seed=1,attempts_per_route=1,retries=0,
    wait_for=str(ROOT/'runs/highway-two-flowplus5-seed1-20261130-v1'),
    policy='Unchanged frozen ORION FP16/current versions/native controller and calibration',
    original_routes_unchanged=True,custom_traffic=False,
    excluded_failed_route='4669 is not retried',reviews='deferred',masks=False,training=False,
    checkpoint_sha256=old['checkpoint_sha256'],outer_wall_seconds=7200,client_timeout=600,
    disk_floor_gib=8,launch_reserve_gib=12,bulk_backup=False,auto_shutdown=False)
(STAGE/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
for p in STAGE.glob('*.py'):compile(p.read_text(),str(p),'exec')
(STAGE/'preflight.json').write_text(json.dumps(dict(passed=True,routes=4,
    route_bytes_unchanged=True,native_sources_unchanged=True),indent=2)+'\n')
print(json.dumps(dict(prepared=True,stage=str(STAGE),routes=[r['route_id'] for r in rows])))
