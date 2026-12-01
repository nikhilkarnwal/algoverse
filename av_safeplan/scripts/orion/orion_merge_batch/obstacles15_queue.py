"""Exactly fifteen original routes after the authorized remaining-four queue."""
import fcntl
import json
import os
from pathlib import Path
import subprocess
import time

stage=Path(__file__).resolve().parent
lock=(stage/'queue.lock').open('a')
fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)

def write(value):
    p=stage/'status.json';tmp=p.with_suffix('.tmp')
    tmp.write_text(json.dumps(value,indent=2)+'\n');tmp.replace(p)

def main():
    assert not (stage/'batch.pid').exists(),'Already launched'
    (stage/'batch.pid').write_text(str(os.getpid()))
    manifest=json.loads((stage/'manifest.json').read_text())
    previous=Path(manifest['wait_for']);completed=[];total=len(manifest['routes'])
    try:
        write(dict(stage='waiting_for_remaining_four',completed=[],remaining=total,wall=time.time()))
        while True:
            d=json.loads((previous/'status.json').read_text())
            if d['stage']=='blocked':raise RuntimeError('Predecessor blocked; no infrastructure gate bypass')
            if d['stage']=='finished':
                assert len(d['completed'])==manifest['predecessor_cases']
                assert all(not r['blocker'] and r['cleanup_confirmed'] for r in d['completed'])
                break
            receipt=json.loads((previous/'launch.json').read_text())
            proc=Path('/proc')/str(receipt['pid'])/'cmdline'
            assert proc.exists() and str(previous/'remaining4_queue.py').encode() in proc.read_bytes(), 'Predecessor supervisor disappeared'
            time.sleep(30)
        deadline=time.monotonic()+600
        while subprocess.check_output(['docker','ps','-q'],text=True).strip() or subprocess.check_output(['nvidia-smi','--query-compute-apps=pid','--format=csv,noheader'],text=True).strip():
            if time.monotonic()>deadline:raise RuntimeError('GPU/containers did not become idle')
            time.sleep(10)
        time.sleep(3)
        import baseline24_batch as engine
        for spec in manifest['routes']:
            write(dict(stage='running',current_route=spec['route_id'],completed=completed,remaining=total-len(completed),wall=time.time()))
            print('START',spec['route_id'],spec['scenario_type'],flush=True)
            result=engine.run_case(spec);completed.append(result)
            print('FINISHED',spec['route_id'],result['statuses'],'blocker=',result['blocker'],flush=True)
            if result['blocker']:raise RuntimeError(result['blocker'])
        write(dict(stage='finished',completed=completed,remaining=0,wall=time.time()))
    except BaseException as exc:
        write(dict(stage='blocked',completed=completed,remaining=total-len(completed),blocker=repr(exc),wall=time.time()))
        raise
    finally:
        (stage/'finished.json').write_text((stage/'status.json').read_text())

if __name__=='__main__':main()
