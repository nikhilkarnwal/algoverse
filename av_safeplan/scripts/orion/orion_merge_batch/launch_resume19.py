"""Launch the prepared queue once and retain process/monitor receipts."""
import json
from pathlib import Path
import subprocess
import time

stage=Path('/home/ubuntu/orion-runtime/runs/town12-resume19-retry2-seed1-20261130-v1')
assert json.loads((stage/'preflight.json').read_text())['passed']
assert not (stage/'batch.pid').exists() and not (stage/'launch.json').exists(), 'Never relaunch'
with (stage/'batch.log').open('x') as log:
    process=subprocess.Popen(['/usr/bin/python3','-u',str(stage/'resume19_retry_batch.py')],
                             cwd=stage,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
receipt=dict(pid=process.pid,stage=str(stage),routes=[r['route_id'] for r in json.loads((stage/'manifest.json').read_text())['routes']],
             seed=1,max_total_attempts_per_route=3,retries=2,wall=time.time(),
             resume_from=['town12-remaining4-seed1-20261130-v1','town12-obstacles15-seed1-20261130-v1'],original_scenarios=True)
(stage/'launch.json').write_text(json.dumps(receipt,indent=2)+'\n')
deadline=time.monotonic()+10
while not (stage/'status.json').exists() and process.poll() is None and time.monotonic()<deadline:
    time.sleep(.1)
assert (stage/'status.json').exists(), 'Supervisor failed before writing status; inspect logs, do not relaunch'
status=json.loads((stage/'status.json').read_text())
assert status['stage']!='blocked',status
assert str(stage/'resume19_retry_batch.py').encode() in (Path('/proc')/str(process.pid)/'cmdline').read_bytes()
with (stage/'monitor.log').open('x') as log:
    monitor=subprocess.Popen(['/usr/bin/python3','-u',str(stage/'resume19_monitor.py')],
                             cwd=stage,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
deadline=time.monotonic()+10
while not (stage/'monitor-latest.json').exists() and monitor.poll() is None and time.monotonic()<deadline:
    time.sleep(.1)
assert (stage/'monitor-latest.json').exists(), 'Read-only monitor did not write its first snapshot'
snapshot=json.loads((stage/'monitor-latest.json').read_text())
assert snapshot['supervisor_identity_verified'],snapshot
assert str(stage/'resume19_monitor.py').encode() in (Path('/proc')/str(monitor.pid)/'cmdline').read_bytes()
print(json.dumps(dict(launch=receipt,monitor_pid=monitor.pid,status=status,monitor=snapshot)))
