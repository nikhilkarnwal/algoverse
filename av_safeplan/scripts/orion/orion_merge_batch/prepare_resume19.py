"""Prepare an isolated retry continuation without changing old attempts."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

ROOT=Path('/home/ubuntu/orion-runtime')
STAGE=ROOT/'runs/town12-resume19-retry2-seed1-20261130-v1'
OLD4=ROOT/'runs/town12-remaining4-seed1-20261130-v1'
OLD15=ROOT/'runs/town12-obstacles15-seed1-20261130-v1'
UPLOAD=Path(__file__).resolve().parent
assert not STAGE.exists(),'Never overwrite an existing continuation'
assert not subprocess.check_output(['docker','ps','-q'],text=True).strip()
assert not subprocess.check_output(['nvidia-smi','--query-compute-apps=pid','--format=csv,noheader'],text=True).strip()
assert shutil.disk_usage(ROOT).free>=12*1024**3
for p in [OLD4,OLD15]:
    assert json.loads((p/'status.json').read_text())['stage']=='blocked'
    pid=json.loads((p/'launch.json').read_text())['pid']
    assert not (Path('/proc')/str(pid)/'cmdline').exists(),'Old supervisor still exists'
versions=json.loads((OLD15/'versions.json').read_text())
for name,expected in versions['source_hashes'].items():
    assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==expected,name
for name in ['Orion','Bench2Drive']:
    assert subprocess.check_output(['git','-C',str(ROOT/name),'rev-parse','HEAD'],text=True).strip()==versions[name]
assert subprocess.check_output(['docker','image','inspect','av-safeplan/carla:0.9.15-town12','--format','{{.Id}}'],text=True).strip()==versions['docker_image']
model=ROOT/'models/Orion.pth'
assert model.stat().st_mtime_ns < (OLD15/'preflight.json').stat().st_mtime_ns,'Checkpoint modified since full-hash preflight'
prior=json.loads((OLD4/'route-4683/finished.json').read_text())
assert prior['statuses']==['Failed - TickRuntime'] and prior['cleanup_confirmed']
assert json.loads((OLD15/'status.json').read_text())['completed']==[]
STAGE.mkdir();(STAGE/'routes').mkdir()
for name in ['baseline24_agent.py','baseline24_audit.py','baseline24_entry.py','agent_fp16.py','orion_smoke_agent.py','versions.json']:
    shutil.copy2(OLD15/name,STAGE/name)
for name in ['resume19_retry_batch.py','resume19_monitor.py','prepare_resume19.py']:
    shutil.copy2(UPLOAD/name,STAGE/name)
engine=(OLD15/'baseline24_batch.py').read_text()
needle="name = 'orion-obstacles15-' + spec['route_id'] + '-20261130-v1'"
assert engine.count(needle)==1
engine=engine.replace(needle,"name = 'orion-resume19-' + STAGE.name + '-20261130-v1'")
engine=engine.replace('attempt=1, route_id=',"attempt=spec['attempt_number'], route_id=")
engine=engine.replace('no_retry=True)',"no_retry=False)")
(STAGE/'baseline24_batch.py').write_text(engine)
rows=[]
for old,group in [(OLD4,'remaining4'),(OLD15,'obstacles15')]:
    for spec in json.loads((old/'manifest.json').read_text())['routes']:
        rid=spec['route_id'];source=old/('route-'+rid)/'route.xml'
        assert hashlib.sha256(source.read_bytes()).hexdigest()==spec['route_sha256']
        if rid!='4683':assert not (source.parent/'attempt-started.json').exists(),'Unexpected attempted route'
        shutil.copy2(source,STAGE/'routes'/('route-'+rid+'.xml'))
        rows.append(dict(spec,scenario_type=spec['scenarios'][0]['type'],group=group,
                         prior_attempts=1 if rid=='4683' else 0))
assert len(rows)==len({r['route_id'] for r in rows})==19
manifest=dict(stage=str(STAGE),routes=rows,seed=1,max_total_attempts_per_route=3,
              max_retries=2,continue_after_exhausted_route=True,
              policy='Frozen ORION FP16/current versions/unchanged native 4000-tick cap',
              original_scenarios=True,custom_traffic=False,training=False,safeplan=False,
              masks=False,reviews='deferred',bulk_backup=False,auto_shutdown=False,
              checkpoint_sha256=json.loads((OLD15/'manifest.json').read_text())['checkpoint_sha256'],
              checkpoint_full_hash_receipt=str(OLD15/'preflight.json'),
              checkpoint_stat=dict(size=model.stat().st_size,mtime_ns=model.stat().st_mtime_ns),
              global_blockers=['GPU or container cleanup missing','disk below 12GiB launch reserve'],
              original_4683_attempt=str(OLD4/'route-4683'),monitor_seconds=600)
(STAGE/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
for p in STAGE.glob('*.py'):compile(p.read_text(),str(p),'exec')
(STAGE/'preflight.json').write_text(json.dumps(dict(passed=True,routes=19,
    original_xml_verified=True,native_versions_verified=True,
    checkpoint_unchanged_since_full_hash_preflight=True,original_attempts_preserved=True),indent=2)+'\n')
print(json.dumps(dict(prepared=True,stage=str(STAGE),routes=19,route4683_attempts_remaining=2)))
