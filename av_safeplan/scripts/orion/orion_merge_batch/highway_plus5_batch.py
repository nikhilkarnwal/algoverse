"""One new attempt per highway route, sequential; no baseline resume or retry."""
import json
import os
from pathlib import Path
import time

STAGE = Path(__file__).resolve().parent


def write(data):
    p = STAGE/'status.json'
    tmp = p.with_suffix('.tmp')
    tmp.write_text(json.dumps(data,indent=2)+'\n')
    tmp.replace(p)


def main():
    assert not (STAGE/'batch.pid').exists(), 'Already launched; no retry authorized'
    (STAGE/'batch.pid').write_text(str(os.getpid()))
    completed = []
    manifest = json.loads((STAGE/'manifest.json').read_text())
    try:
        import baseline24_batch as engine
        for spec in manifest['routes']:
            write(dict(stage='running',current_route=spec['route_id'],completed=completed,
                       remaining=2-len(completed),wall=time.time()))
            print('START',spec['route_id'],'target=15m/s',flush=True)
            result = engine.run_case(spec)
            completed.append(result)
            print('FINISHED',spec['route_id'],result['statuses'],'blocker=',result['blocker'],flush=True)
            if result['blocker']:
                raise RuntimeError(result['blocker'])
        write(dict(stage='finished',completed=completed,remaining=0,wall=time.time()))
    except BaseException as exc:
        write(dict(stage='blocked',completed=completed,remaining=2-len(completed),
                   blocker=repr(exc),wall=time.time()))
        raise
    finally:
        (STAGE/'finished.json').write_text((STAGE/'status.json').read_text())


if __name__ == '__main__':
    main()
