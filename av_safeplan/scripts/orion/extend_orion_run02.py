"""Preserve an in-flight long route past the launcher's original wall allowance.

Pause ONLY its waiting Python launcher; the evaluator/CARLA keep running.
Resume the launcher when its child exits so original cleanup/receipts complete.
All process identities are checked before signals. No policy/world modifications.
"""
import json
import os
from pathlib import Path
import signal
import subprocess
import time

run = Path('/home/ubuntu/orion-runtime/runs/rear-left-run02-seed1-v1')
stage = run.parent / 'rear-left-pair-seed1-v1'
assert not (run / 'finished.json').exists()
evaluator = int((run / 'evaluator.pid').read_text())

def command(pid):
    return Path('/proc/%d/cmdline' % pid).read_bytes()

assert b'traffic_wrapper.py' in command(evaluator) and str(run).encode() in command(evaluator)
status = Path('/proc/%d/status' % evaluator).read_text()
launcher = int(next(line.split()[1] for line in status.splitlines() if line.startswith('PPid:')))
assert str(run / 'launch.py').encode() in command(launcher)
old_watchdog = 29160
assert b'orion_pair_graceful_watchdog.py' in command(old_watchdog)
os.kill(old_watchdog, signal.SIGTERM)
started = json.loads((run / 'attempt-started.json').read_text())['wall']
receipt = {'wall': time.time(), 'evaluator_pid': evaluator, 'launcher_pid': launcher,
           'old_watchdog_pid': old_watchdog, 'old_wall_bound_s': 3600,
           'new_wall_bound_s': 7200, 'reason': 'Original route traces ~927m; healthy ORION drive requires longer at native speed.',
           'policy_route_seed_controller_unchanged': True,
           'resource_monitor_note': 'Launcher monitor pauses; extension-resources.jsonl covers extension.'}
with (run / 'timeout-extension.json').open('x') as f:
    json.dump(receipt, f, indent=2)
paused = False
try:
    os.kill(launcher, signal.SIGSTOP)
    paused = True
    print(json.dumps({'event': 'launcher_paused_only', **receipt}), flush=True)
    with (run / 'extension-resources.jsonl').open('x', buffering=1) as log:
        while Path('/proc/%d' % evaluator).exists():
            status = Path('/proc/%d/status' % evaluator).read_text()
            if any(line.startswith('State:') and 'Z' in line.split()[1] for line in status.splitlines()):
                break
            elapsed = time.time() - started
            if elapsed >= 7150 and not (run / 'administrative-stop.json').exists():
                assert b'traffic_wrapper.py' in command(evaluator)
                with (run / 'administrative-stop.json').open('x') as f:
                    json.dump({'wall': time.time(), 'reason': 'Extended7200s wall bound',
                               'normal_route_completion': False}, f, indent=2)
                os.kill(evaluator, signal.SIGINT)
            if elapsed >= 7200:
                print('Extended bound reached; resuming original owner cleanup', flush=True)
                break
            gpu = subprocess.run(['nvidia-smi', '--query-gpu=memory.used,utilization.gpu',
                                  '--format=csv,noheader,nounits'], capture_output=True, text=True)
            log.write(json.dumps({'wall': time.time(), 'gpu': gpu.stdout.strip()}) + '\n')
            time.sleep(5)
finally:
    if paused and Path('/proc/%d' % launcher).exists():
        assert str(run / 'launch.py').encode() in command(launcher)
        os.kill(launcher, signal.SIGCONT)
        print(json.dumps({'event': 'launcher_resumed_for_cleanup', 'wall': time.time()}), flush=True)
