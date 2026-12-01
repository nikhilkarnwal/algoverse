"""Flush native evaluator outputs just before existing one-hour wall bounds."""
import json
import os
from pathlib import Path
import signal
import time

stage = Path('/home/ubuntu/orion-runtime/runs/rear-left-pair-seed1-v1')
cases = json.loads((stage / 'manifest.json').read_text())
while True:
    done = 0
    for case in cases:
        run = Path(case['path'])
        if (run / 'finished.json').exists():
            done += 1
            continue
        receipt = run / 'attempt-started.json'
        if not receipt.exists() or (run / 'administrative-stop.json').exists():
            continue
        if time.time() - json.loads(receipt.read_text())['wall'] < 3550:
            continue
        pid = int((run / 'evaluator.pid').read_text())
        cmd = Path('/proc/%d/cmdline' % pid).read_bytes()
        assert str(run).encode() in cmd and b'traffic_wrapper.py' in cmd
        with (run / 'administrative-stop.json').open('x') as f:
            json.dump({'wall': time.time(), 'signal': 'SIGINT to evaluator only',
                       'reason': 'Flush outputs just before the existing3600s wall bound',
                       'normal_route_completion': False}, f, indent=2)
        os.kill(pid, signal.SIGINT)
    if done == len(cases) or (stage / 'blocked.json').exists():
        break
    time.sleep(5)
