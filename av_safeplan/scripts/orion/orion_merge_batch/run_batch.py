"""Finite sequential queue. No repeated policy attempts or EC2 shutdown."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import time

root=Path('/home/ubuntu/orion-runtime')
stage=root/'runs/qualified-merges-early3-seed1-20261119-v1'
queue=json.loads((stage/'queue.json').read_text())
with (stage/'batch-started.json').open('x') as f:json.dump({'wall':time.time(),'pid':os.getpid(),'cases':len(queue)},f)
(stage/'batch.pid').write_text(str(os.getpid()))
outcomes=[];blocked=None
for value in queue:
    run=Path(value)
    if shutil.disk_usage(str(root)).free < 14*1024**3:
        blocked='Less than14GiB free before next case (8GiB floor plus6GiB recording reserve)';break
    if subprocess.check_output(['docker','ps','-q'],text=True).strip():
        blocked='Another container is active; refusing shared-GPU launch';break
    print('START',str(run),flush=True)
    with (run/'launcher.log').open('x') as log:
        p=subprocess.run(['/usr/bin/python3','-u',str(run/'launch.py')],stdout=log,stderr=subprocess.STDOUT,timeout=7500)
    record=None
    if (run/'simulation_results.json').exists():
        records=json.loads((run/'simulation_results.json').read_text()).get('_checkpoint',{}).get('records',[])
        if records:record=records[0]
    finish=json.loads((run/'finished.json').read_text()) if (run/'finished.json').exists() else {}
    audit=run/'audit/policy.jsonl'
    steps=sum(1 for line in audit.open() if '"event": "control"' in line) if audit.exists() else 0
    result=dict(run=str(run),launcher_exit=p.returncode,evaluator_exit=finish.get('exit_code'),policy_steps=steps,status=record.get('status') if record else None,
                scores=record.get('scores') if record else None,
                evaluator_collision_events={k:len(record['infractions'].get(k,[])) for k in ['collisions_vehicle','collisions_layout','collisions_pedestrian']} if record else None,
                video=str(run/'audit/surround.mp4') if (run/'audit/surround.mp4').exists() else None)
    outcomes.append(result);(stage/'progress.json').write_text(json.dumps(outcomes,indent=2)+'\n')
    print('FINISHED',json.dumps(result),flush=True)
    if (run/'disk-floor.json').exists():blocked='Runtime disk floor reached';break
    if p.returncode or finish.get('exit_code') not in (0,130) or not record or steps==0 or not result['video'] or 'Agent crashed' in record['status']:
        blocked='Infrastructure/agent startup or observer error; inspect preserved case before continuation';break
    if subprocess.check_output(['docker','ps','-q'],text=True).strip():blocked='CARLA cleanup incomplete';break
(stage/'terminal.json').write_text(json.dumps(dict(status='blocked' if blocked else 'finished',reason=blocked,
    processed_cases=len(outcomes),valid_driving_results=sum(bool(v['status']) and v['policy_steps']>0 and v['evaluator_exit'] in (0,130) for v in outcomes),queued_cases=len(queue),wall=time.time(),outcomes=outcomes),indent=2)+'\n')
print((stage/'terminal.json').read_text(),flush=True)
