"""Finite user-authorized retry coordinator; adopts the healthy live attempt.

At most three retries after each case's original attempt. Retains ordinary
driving failures, records ten-minute snapshots and writes a terminal summary.
Only conditional disk pressure permits deletion of verified old failed
SimLingo media. Nothing here changes policy, camera, traffic or instance state.
"""
import ast
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import time

ROOT=Path('/home/ubuntu/orion-runtime')
STAGE=ROOT/'runs/qualified-merges-retry3-seed1-20261120-v3'
STATE=json.loads((STAGE/'plan.json').read_text())
LAST_MONITOR=0.
CURRENT=None
OUTCOMES=[]
MEDIA_SUFFIXES={'.png','.jpg','.jpeg','.mp4','.avi','.mov','.mkv'}

def write_json(path,value):
    p=Path(path);temp=p.with_suffix(p.suffix+'.tmp')
    temp.write_text(json.dumps(value,indent=2)+'\n');temp.replace(p)

def event(kind,**fields):
    row=dict(event=kind,wall=time.time(),**fields)
    with (STAGE/'events.jsonl').open('a') as f:f.write(json.dumps(row)+'\n')
    print(json.dumps(row),flush=True)

def read_json(path,default=None):
    try:return json.loads(Path(path).read_text())
    except (OSError,ValueError):return default

def policy_stats(run):
    path=run/'audit/policy.jsonl';count=0;last=None
    if path.exists():
        for line in path.open():
            if '"event": "control"' in line:
                try:last=json.loads(line);count+=1
                except ValueError:pass
    return count,last

def monitor(force=False):
    global LAST_MONITOR
    now=time.monotonic()
    if not force and now-LAST_MONITOR<600:return
    LAST_MONITOR=now
    row=dict(wall=time.time(),current=CURRENT,finished_case_count=len(OUTCOMES),
             total_cases=len(STATE['cases']),free_disk_gib=shutil.disk_usage(str(ROOT)).free/2**30)
    if CURRENT:
        run=Path(CURRENT['run']);count,last=policy_stats(run)
        row.update(policy_steps=count,sim_seconds=last.get('timestamp') if last else None)
    try:row['gpu']=subprocess.check_output(['nvidia-smi','--query-gpu=memory.used,utilization.gpu','--format=csv,noheader,nounits'],text=True,timeout=10).strip()
    except Exception as e:row['gpu_query_error']=repr(e)
    with (STAGE/'monitor.jsonl').open('a') as f:f.write(json.dumps(row)+'\n')
    write_json(STAGE/'status.json',row);event('monitor',**{k:v for k,v in row.items() if k!='wall'})

def media_candidates():
    base=Path('/home/ubuntu/av-safeplan-runtime');candidates=[]
    # Only actual failed case roots with explicit exit-code receipts qualify.
    for stage in base.glob('merge-*'):
        if not stage.is_dir() or stage.is_symlink():continue
        for here,dirs,files in os.walk(str(stage),followlinks=False):
            relative=Path(here).relative_to(stage)
            dirs[:]=[d for d in dirs if d not in {'project','pretrained','.git','models','env','cache','rgb','debug_viz','telemetry'} and len(relative.parts)<3]
            if 'exit-code' not in files:continue
            case=Path(here)
            try:code=int((case/'exit-code').read_text().strip())
            except (OSError,ValueError):continue
            if code==0 or code<0:continue
            records=read_json(case/'simulation_results.json',{}).get('_checkpoint',{}).get('records',[])
            if any(r.get('status')=='Completed' for r in records):continue
            positives=0
            for manifest in (case/'telemetry').glob('episode-*/manifest.json'):
                counts=read_json(manifest,{}).get('event_counts',{})
                positives+=sum(int(counts.get(k,0)) for k in ['collision','red_light_violation'])
            for directory in [case/'telemetry',case/'debug_viz']:
                if not directory.is_dir() or directory.is_symlink():continue
                for p,ds,fs in os.walk(str(directory),followlinks=False):
                    ds[:]=[d for d in ds if not (Path(p)/d).is_symlink()]
                    for name in fs:
                        f=Path(p)/name
                        if f.suffix.lower() not in MEDIA_SUFFIXES or f.is_symlink():continue
                        if case.resolve() not in f.resolve().parents:continue
                        candidates.append(dict(path=str(f),case=str(case),exit_code=code,
                            positive_event_evidence=positives,bytes=f.stat().st_size))
    return sorted(candidates,key=lambda c:(bool(c['positive_event_evidence']),-c['bytes']))

def ensure_disk():
    free=shutil.disk_usage(str(ROOT)).free
    if free>=14*2**30:return True
    event('disk_pressure',free_bytes=free,action='authorized old failed SimLingo media only')
    candidates=media_candidates()
    write_json(STAGE/'disk-cleanup-candidates.json',candidates)
    for item in candidates:
        if shutil.disk_usage(str(ROOT)).free>=16*2**30:break
        f=Path(item['path']);case=Path(item['case'])
        # Recheck explicit failure and containment immediately before unlink.
        if not f.exists() or f.is_symlink() or case.resolve() not in f.resolve().parents:continue
        if int((case/'exit-code').read_text().strip())==0:continue
        records=read_json(case/'simulation_results.json',{}).get('_checkpoint',{}).get('records',[])
        if any(r.get('status')=='Completed' for r in records):continue
        f.unlink()
        with (STAGE/'deleted-failed-simlingo-media.jsonl').open('a') as log:
            log.write(json.dumps(dict(item,deleted_wall=time.time(),authorized_by='2026-11-20 user conditional disk cleanup'))+'\n')
    remaining=shutil.disk_usage(str(ROOT)).free
    event('disk_cleanup_complete',free_bytes=remaining)
    return remaining>=14*2**30

def inspect_attempt(run):
    finish=read_json(run/'finished.json',{})
    records=read_json(run/'simulation_results.json',{}).get('_checkpoint',{}).get('records',[])
    record=records[0] if records else None
    steps,last=policy_stats(run)
    video=run/'audit/surround.mp4'
    staged=[];gate=[]
    p=run/'merge-actors.jsonl'
    if p.exists():
        for line in p.open():
            try:r=json.loads(line)
            except ValueError:continue
            if r['event']=='staged':staged.append(r)
            if r['event']=='original_gate_reached':gate.append(r)
    tail=(run/'run.log').read_text()[-30000:] if (run/'run.log').exists() else ''
    native_crash='Signal 11 caught' in tail or 'Segmentation fault' in tail
    valid=bool(record and steps>0 and video.exists() and video.stat().st_size>1000 and
               finish.get('exit_code') in (0,130) and 'Agent crashed' not in record.get('status','') and
               not native_crash and not (run/'disk-floor.json').exists())
    why=None
    if not valid:
        why='CARLA native crash' if native_crash else ('disk floor' if (run/'disk-floor.json').exists() else
              ('agent/setup failure' if not record or steps==0 or 'Agent crashed' in record.get('status','') else 'evaluator/runtime failure'))
    collisions={k:record.get('infractions',{}).get(k,[]) for k in ['collisions_vehicle','collisions_layout','collisions_pedestrian']} if record else {}
    visibility=[]
    p=run/'audit/visibility.jsonl'
    if p.exists():
        for line in p.open():
            if any(v in line for v in ['first_target_lane_overlap','visibility_summary']):
                try:visibility.append(json.loads(line))
                except ValueError:pass
    return dict(run=str(run),valid_driving_result=valid,infrastructure_reason=why,
        evaluator_exit=finish.get('exit_code'),launcher_error=finish.get('error'),
        status=record.get('status') if record else None,scores=record.get('scores') if record else None,
        meta=record.get('meta') if record else None,policy_steps=steps,last_sim_seconds=last.get('timestamp') if last else None,
        staged=staged,observed_gate=gate,evaluator_collisions=collisions,
        visibility=visibility,video=str(video) if video.exists() else None)

def clone_attempt(base,number):
    run=base.with_name(base.name.rsplit('-v',1)[0]+'-v%d'%number)
    run.mkdir(exist_ok=False)
    for name in ['route.xml','agent_fp16.py','traffic_wrapper.py','orion_earlier_agent.py','earlier_merge_support.py','batch_geometry_support.py']:
        shutil.copy2(str(base/name),str(run/name))
        assert (base/name).read_bytes()==(run/name).read_bytes()
    source=(base/'launch.py').read_text().replace(base.name,run.name)
    ast.parse(source);(run/'launch.py').write_text(source)
    case=read_json(base/'case.json');case.update(run=str(run),retry_number=number-1,
        immutable_source=str(base),frozen_source_sha256={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in run.glob('*.py')})
    write_json(run/'case.json',case)
    return run

def wait_attempt(run,process=None):
    started=read_json(run/'attempt-started.json',{}).get('wall',time.time())
    while not (run/'finished.json').exists():
        monitor()
        if process is not None and process.poll() is not None:break
        if time.time()-started>7500:
            event('outer_supervisor_timeout',run=str(run))
            p=run/'evaluator.pid'
            if p.exists():
                pid=int(p.read_text());cmd=Path('/proc/%d/cmdline'%pid)
                if cmd.exists() and str(run/'traffic_wrapper.py').encode() in cmd.read_bytes():
                    os.kill(pid,signal.SIGINT)
            time.sleep(30)
            if (run/'finished.json').exists():break
            p=run/'evaluator.pid'
            if p.exists():
                pid=int(p.read_text());cmd=Path('/proc/%d/cmdline'%pid)
                if cmd.exists() and str(run/'traffic_wrapper.py').encode() in cmd.read_bytes() and os.getpgid(pid)==pid:
                    os.killpg(pid,signal.SIGKILL)
            subprocess.run(['docker','stop','--time','15','orion-'+run.name],capture_output=True,timeout=40)
            break
        time.sleep(15)
    if process is not None:
        try:process.wait(timeout=60)
        except subprocess.TimeoutExpired:event('launcher_still_exiting',run=str(run))
    # Owner normally writes finished only after its container is stopped.
    active=subprocess.check_output(['docker','ps','--format','{{.Names}}'],text=True).splitlines()
    own='orion-'+run.name
    if own in active:subprocess.run(['docker','stop','--time','15',own],capture_output=True,timeout=40)
    return inspect_attempt(run)

def write_summary(terminal=None):
    chosen=[c['attempts'][-1] for c in OUTCOMES]
    valid=[r for r in chosen if r['valid_driving_result']]
    summary=dict(terminal=terminal,cases_finished=len(OUTCOMES),cases_planned=len(STATE['cases']),
        reused_completed_pilot=STATE['reused_completed_pilot'],valid_driving_results=len(valid),
        route_completed=sum(r['status']=='Completed' for r in valid),
        retry_exhausted=sum(not r['valid_driving_result'] for r in chosen),
        collision_events_in_valid_results=sum(len(v) for r in valid for v in r['evaluator_collisions'].values()),
        cases=OUTCOMES,media_cleanup_occurred=(STAGE/'deleted-failed-simlingo-media.jsonl').exists())
    write_json(STAGE/'summary.json',summary)
    lines=['# ORION earlier-spawn merge batch summary','',
           'State: '+str(terminal or 'running')+'. Seed1, frozen ORION/current versions. Three-second earlier trigger/upstream shift; actual ETA lead and visibility recorded.',
           '', 'New cases processed: %d/%d; valid driving results: %d; completed routes: %d; retry-exhausted: %d; evaluator collision events in valid results: %d.'%(
               len(OUTCOMES),len(STATE['cases']),len(valid),summary['route_completed'],summary['retry_exhausted'],summary['collision_events_in_valid_results']),
           'The prior completed revised Run1 is reused separately. Collision events are not callbacks, independent encounters, windows or approved labels.',
           '', '| Case | Attempts | Outcome | Route % | Vehicle/layout/pedestrian contacts | Video |',
           '|---|---:|---|---:|---|---|']
    for c in OUTCOMES:
        r=c['attempts'][-1];counts='/'.join(str(len(r['evaluator_collisions'].get(k,[]))) for k in ['collisions_vehicle','collisions_layout','collisions_pedestrian'])
        lines.append('|%s|%d|%s|%s|%s|%s|'%(c['label'],len(c['attempts']),r['status'] or r['infrastructure_reason'],
            (r['scores'] or {}).get('score_route',''),counts,r['video'] or 'none'))
    lines+=['','All attempt logs/telemetry and failed evidence preserved, except any explicitly audited conditional deletion of old failed SimLingo media. No training/label approval, bulk backup, policy retuning or EC2 shutdown.']
    (STAGE/('final-summary.md' if terminal else 'summary-so-far.md')).write_text('\n'.join(lines)+'\n')

def main():
    global CURRENT
    with (STAGE/'started.json').open('x') as f:json.dump({'wall':time.time(),'pid':os.getpid(),'max_retries':3,'monitor_seconds':600},f)
    (STAGE/'coordinator.pid').write_text(str(os.getpid()))
    blocked=None
    for item in STATE['cases']:
        base=Path(item['base']);attempts=[]
        for previous in item.get('previous_failed',[]):attempts.append(inspect_attempt(Path(previous)))
        start=item.get('adopt_attempt',1)
        for number in range(start,5):
            adopt=item.get('adopt_run') if number==start else None
            if not adopt:
                if not ensure_disk():blocked='Insufficient disk after authorized failed-media cleanup';break
                if subprocess.check_output(['docker','ps','-q'],text=True).strip():blocked='Unexpected active container; shared GPU launch refused';break
            run=Path(adopt) if adopt else (base if number==1 else clone_attempt(base,number))
            CURRENT=dict(label=item['label'],attempt=number,max_attempts=4,run=str(run))
            event('attempt_start',**CURRENT,adopted=bool(adopt));monitor(force=True)
            process=None
            if not adopt:
                with (run/'launcher.log').open('x') as log:
                    process=subprocess.Popen(['/usr/bin/python3','-u',str(run/'launch.py')],stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
            result=wait_attempt(run,process);attempts.append(result)
            event('attempt_finished',label=item['label'],attempt=number,valid=result['valid_driving_result'],
                  status=result['status'],reason=result['infrastructure_reason'],steps=result['policy_steps'])
            write_json(STAGE/'attempt-progress.json',dict(current=CURRENT,attempts=attempts,previous_cases=OUTCOMES))
            if result['valid_driving_result']:break
            if subprocess.check_output(['docker','ps','-q'],text=True).strip():blocked='Cleanup incomplete after failed attempt';break
        if attempts:OUTCOMES.append(dict(label=item['label'],attempts=attempts))
        write_summary();monitor(force=True)
        if blocked:break
    CURRENT=None
    terminal='blocked: '+blocked if blocked else 'finished'
    write_json(STAGE/'terminal-verification.json',dict(active_containers=subprocess.check_output(['docker','ps','--format','{{.Names}}'],text=True).splitlines(),gpu=subprocess.check_output(['nvidia-smi','--query-gpu=memory.used,utilization.gpu','--format=csv,noheader,nounits'],text=True).strip(),ec2_shutdown_performed=False))
    write_summary(terminal);write_json(STAGE/'terminal.json',dict(status=terminal,wall=time.time(),cases_finished=len(OUTCOMES)))
    monitor(force=True);event('terminal',status=terminal,cases_finished=len(OUTCOMES))

if __name__=='__main__':
    try:main()
    except BaseException as exc:
        event('coordinator_error',error=repr(exc));write_summary('blocked: coordinator error '+repr(exc))
        write_json(STAGE/'terminal.json',dict(status='blocked',error=repr(exc),wall=time.time()))
        raise
