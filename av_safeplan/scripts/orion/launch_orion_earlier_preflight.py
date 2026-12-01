"""Bounded camera-only preflight with unconditional own-container cleanup."""
import json
import os
from pathlib import Path
import subprocess

root = Path('/home/ubuntu/orion-runtime')
run = root / 'runs/rear-left-run01-earlier3s-seed1-v1'
out = run / 'preflight'
if out.exists():
    out.rename(run / 'preflight-attempt1-spawn-height')
out.mkdir(exist_ok=False)
name = 'orion-earlier3-preflight-v2'
assert not subprocess.check_output(['docker', 'ps', '-q'], text=True).strip()
assert subprocess.run(['docker', 'inspect', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0
command = ['docker', 'run', '--detach', '--pull', 'never', '--name', name,
           '--user', 'carla', '--entrypoint', '/bin/bash', '--privileged', '--gpus', 'all',
           '--network', 'host', '--volume', '/tmp/.X11-unix:/tmp/.X11-unix:rw',
           'av-safeplan/carla:0.9.15-town12', './CarlaUE4.sh', '-RenderOffScreen', '-nosound',
           '-quality-level=Low', '-ResX=640', '-ResY=360', '-carla-rpc-port=2000']
(out / 'launch-command.json').write_text(json.dumps(command, indent=2))
env = os.environ.copy()
env.update(PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1',
           PYTHONPATH=str(root / 'carla-pythonapi/PythonAPI/carla'))
try:
    container = subprocess.check_output(command, text=True)
    (out / 'container-id').write_text(container)
    with (out / 'run.log').open('x') as log:
        result = subprocess.run([str(root / 'env/bin/python'), '-u', str(run / 'preflight_orion_earlier.py'), str(run)],
                                env=env, stdout=log, stderr=subprocess.STDOUT, timeout=650)
    print('preflight_exit', result.returncode, flush=True)
    print((out / 'run.log').read_text()[-5000:], flush=True)
finally:
    with (out / 'server.log').open('w') as log:
        subprocess.run(['docker', 'logs', name], stdout=log, stderr=subprocess.STDOUT)
    subprocess.run(['docker', 'stop', '--time', '15', name], stdout=subprocess.DEVNULL)
    with (out / 'container-cleanup.json').open('w') as log:
        subprocess.run(['docker', 'inspect', name], stdout=log, stderr=subprocess.STDOUT)
