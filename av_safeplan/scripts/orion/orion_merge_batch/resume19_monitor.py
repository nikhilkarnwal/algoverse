"""Read-only 600-second sampler and first obstacle collision-video pointer."""
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

stage=Path(__file__).resolve().parent
lock=(stage/'monitor.lock').open('a');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
(stage/'monitor.pid').write_text(str(os.getpid()))
manifest=json.loads((stage/'manifest.json').read_text())
targets={r['route_id'] for r in manifest['routes'] if r['group']=='obstacles15'}
while True:
    d=json.loads((stage/'status.json').read_text())
    receipt=json.loads((stage/'launch.json').read_text())
    proc=Path('/proc')/str(receipt['pid'])/'cmdline'
    identity=proc.exists() and str(stage/'resume19_retry_batch.py').encode() in proc.read_bytes()
    rows=[]
    for a in d.get('completed_attempts',[]):
        counts={k:sum(len(r.get('infractions',{}).get(k,[])) for r in a.get('records',[]))
                for k in ['collisions_vehicle','collisions_layout','collisions_pedestrian']}
        row=dict(route_id=a['route_id'],attempt=a['attempt_number'],statuses=a['statuses'],
                 callbacks=a.get('callbacks'),video=a['video'],blocker=a['blocker'],**counts)
        rows.append(row)
        if a['route_id'] in targets and sum(counts.values()) and (Path(a['video']).exists()) and not (stage/'first-obstacle-collision.json').exists():
            (stage/'first-obstacle-collision.json').write_text(json.dumps(dict(
                **row,attempt_root=a['attempt_root'],provisional=True,
                note='Match collision telemetry frames to video frame index before reporting timestamps; incidents are not callbacks'),indent=2)+'\n')
    snap=dict(wall=time.time(),interval_seconds=600,stage=d['stage'],current_route=d.get('current_route'),
              attempt=d.get('attempt'),remaining=d['remaining'],completed_routes=len(d['completed']),
              attempts=rows,blocker=d.get('blocker'),supervisor_identity_verified=identity,
              free_gib=shutil.disk_usage(stage).free/1024**3,
              gpu=subprocess.check_output(['nvidia-smi','--query-gpu=memory.used,utilization.gpu','--format=csv,noheader'],text=True).strip())
    p=stage/'monitor-latest.json';t=p.with_suffix('.tmp');t.write_text(json.dumps(snap,indent=2)+'\n');t.replace(p)
    with (stage/'monitor-history.jsonl').open('a') as f:f.write(json.dumps(snap)+'\n')
    print(json.dumps(snap),flush=True)
    if d['stage'] in {'finished','blocked'} or not identity:break
    time.sleep(600)
