"""Queue exactly one approved speed variant after the original batch finishes."""
import json
import fcntl
import os
from pathlib import Path
import subprocess
import time

stage = Path(__file__).resolve().parent
baseline = Path('/home/ubuntu/orion-runtime/runs/town12-collision24-seed1-20261122-v1')
status = stage / 'status.json'
queue_lock = (stage / 'queue.lock').open('a')
fcntl.flock(queue_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


def write(value):
    tmp = status.with_suffix('.tmp')
    tmp.write_text(json.dumps(value, indent=2) + '\n')
    tmp.replace(status)


def main():
    (stage / 'batch.pid').write_text(str(os.getpid()))
    write(dict(stage='waiting_for_baseline', baseline=str(baseline), completed=[], wall=time.time()))
    while True:
        data = json.loads((baseline / 'status.json').read_text())
        if data['stage'] == 'blocked':
            raise RuntimeError('Baseline batch blocked; speed pilot will not bypass it')
        if data['stage'] == 'finished':
            assert len(data['completed']) == 24
            assert all(c['cleanup_confirmed'] and not c['blocker'] for c in data['completed'])
            break
        time.sleep(30)
    deadline = time.monotonic() + 600
    while True:
        containers = subprocess.check_output(['docker', 'ps', '-q'], text=True).strip()
        gpu = subprocess.check_output(['nvidia-smi', '--query-compute-apps=pid', '--format=csv,noheader'], text=True).strip()
        if not containers and not gpu:
            break
        if time.monotonic() > deadline:
            raise RuntimeError('GPU/containers did not become idle after baseline')
        time.sleep(10)
    # Import only after the predecessor exits; the copied engine acquires the
    # same exclusive evaluation lock, preventing a competing queue launch.
    # The predecessor writes its final status immediately before exiting.
    time.sleep(3)
    import baseline24_batch as engine
    spec = json.loads((stage / 'manifest.json').read_text())['routes'][0]
    write(dict(stage='running', current_route='23771', completed=[], wall=time.time()))
    result = engine.run_case(spec)
    write(dict(stage='blocked' if result['blocker'] else 'finished', completed=[result],
               blocker=result['blocker'], wall=time.time()))
    (stage / 'finished.json').write_text(status.read_text())


if __name__ == '__main__':
    try:
        main()
    except BaseException as exc:
        write(dict(stage='blocked', blocker=repr(exc), wall=time.time()))
        (stage / 'finished.json').write_text(status.read_text())
        raise
