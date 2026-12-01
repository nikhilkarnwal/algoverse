"""Read-only ten-minute status sampler for the already authorized running batch."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

stage = Path(__file__).resolve().parent
handle = (stage / 'monitor.lock').open('a')
fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
(stage / 'monitor.pid').write_text(str(os.getpid()))
while True:
    state = json.loads((stage / 'status.json').read_text())
    cases = []
    for run in state.get('completed', []):
        records = run.get('records', [])
        cases.append(dict(route_id=run['route_id'], statuses=run['statuses'],
                          vehicle_events=sum(len(r['infractions']['collisions_vehicle']) for r in records),
                          layout_events=sum(len(r['infractions']['collisions_layout']) for r in records),
                          pedestrian_events=sum(len(r['infractions']['collisions_pedestrian']) for r in records),
                          callbacks=run['callbacks'], video=run['video'],
                          blocker=run['blocker'], cleanup_confirmed=run['cleanup_confirmed']))
    snapshot = dict(wall=time.time(), interval_seconds=600, stage=state['stage'],
                    current_route=state.get('current_route'), completed=cases,
                    remaining=state.get('remaining'), blocker=state.get('blocker'),
                    free_gib=shutil.disk_usage(stage).free/1024**3,
                    gpu=subprocess.check_output(['nvidia-smi', '--query-gpu=memory.used,utilization.gpu',
                                                 '--format=csv,noheader'], text=True).strip())
    pid = json.loads((stage / 'launch.json').read_text())['pid']
    proc = Path('/proc') / str(pid) / 'cmdline'
    snapshot['supervisor_identity_verified'] = proc.exists() and str(stage / 'baseline24_batch.py').encode() in proc.read_bytes()
    if not snapshot['supervisor_identity_verified'] and state['stage'] == 'running':
        snapshot['blocker'] = 'Supervisor identity missing while status says running'
    temporary = stage / 'monitor-latest.tmp'
    temporary.write_text(json.dumps(snapshot, indent=2) + '\n')
    temporary.replace(stage / 'monitor-latest.json')
    with (stage / 'monitor-history.jsonl').open('a') as f:
        f.write(json.dumps(snapshot) + '\n')
    print(json.dumps(snapshot), flush=True)
    if state['stage'] in {'finished', 'blocked'} or snapshot['blocker']:
        break
    time.sleep(600)
