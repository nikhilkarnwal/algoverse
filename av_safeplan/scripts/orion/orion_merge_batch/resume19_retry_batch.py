"""Sequential original routes; two additional attempts, then continue."""
import json
from pathlib import Path
import shutil
import time
import os

STAGE=Path(__file__).resolve().parent
ROOT=Path('/home/ubuntu/orion-runtime')
PAYLOAD=['baseline24_agent.py','baseline24_audit.py','baseline24_entry.py','agent_fp16.py','orion_smoke_agent.py']

def write(name,value):
    p=STAGE/name;t=p.with_suffix('.tmp');t.write_text(json.dumps(value,indent=2)+'\n');t.replace(p)

def succeeded(result):
    return result.get('statuses')==['Completed'] and not result.get('blocker')

def global_blocker(result,engine):
    if not result.get('cleanup_confirmed') or engine.containers() or engine.active_gpu():
        return 'CARLA/GPU cleanup not confirmed; cannot safely start another attempt'
    if shutil.disk_usage(ROOT).free < 12*1024**3:
        return 'Below 12GiB launch reserve; no evidence deletion authorized'
    return None

def main():
    assert not (STAGE/'batch.pid').exists(),'Never relaunch an existing supervisor'
    (STAGE/'batch.pid').write_text(str(os.getpid()))
    manifest=json.loads((STAGE/'manifest.json').read_text())
    attempts=[];completed=[];current=None
    def state(stage,**extra):
        write('status.json',dict(stage=stage,current_route=current,completed=completed,
              completed_attempts=attempts,remaining=len(manifest['routes'])-len(completed),wall=time.time(),**extra))
    try:
        import baseline24_batch as engine
        state('starting')
        for spec in manifest['routes']:
            current=spec['route_id'];results=[]
            for number in range(spec['prior_attempts']+1,4):
                block=global_blocker({'cleanup_confirmed':True},engine)
                if block:raise RuntimeError(block)
                work=STAGE/'attempts'/('r'+current+'-a'+str(number).zfill(2))
                work.mkdir(parents=True,exist_ok=False)
                for name in PAYLOAD:shutil.copy2(STAGE/name,work/name)
                run=work/('route-'+current);run.mkdir()
                shutil.copy2(STAGE/'routes'/('route-'+current+'.xml'),run/'route.xml')
                engine.STAGE=work
                state('running',attempt=number,max_total_attempts=3)
                print('START',current,'attempt',number,flush=True)
                try:
                    result=engine.run_case(dict(spec,attempt_number=number))
                except Exception as exc:
                    result=dict(route_id=current,statuses=[],records=[],blocker=repr(exc),
                                cleanup_confirmed=not engine.containers() and not engine.active_gpu(),
                                video=str(run/'audit/surround.mp4'),callbacks=0,accepted_callback_events=0)
                result.update(attempt_number=number,attempt_root=str(work),no_retry=False,
                              retry_policy='Up to two retries after the first attempt; then continue')
                results.append(result);attempts.append(result)
                write('attempts-latest.json',attempts)
                print('FINISHED',current,'attempt',number,result['statuses'],result['blocker'],flush=True)
                block=global_blocker(result,engine)
                if block:raise RuntimeError(block)
                if succeeded(result):break
            completed.append(dict(route_id=current,scenario_type=spec['scenario_type'],group=spec['group'],
                                  attempts=results,prior_attempts=spec['prior_attempts'],
                                  outcome='completed' if succeeded(results[-1]) else 'failed_after_retry_budget',
                                  final_statuses=results[-1]['statuses']))
            state('between_routes')
        current=None;state('finished')
    except BaseException as exc:
        state('blocked',blocker=repr(exc));raise
    finally:
        if (STAGE/'status.json').exists():
            (STAGE/'finished.json').write_text((STAGE/'status.json').read_text())

if __name__=='__main__':main()
