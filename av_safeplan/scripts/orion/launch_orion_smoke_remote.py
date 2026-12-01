"""ONE route2273 episode. No retry/resume and no infrastructure changes."""
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import threading
import time

root = Path('/home/ubuntu/orion-runtime')
run = root / 'runs/route2273-seed1-v1'
name = 'orion-route2273-seed1-v1'
assert (root / 'logs/model-assets-verified.json').exists(), 'Unverified weights'
assert (root / 'logs/import-preflight-passed.json').exists(), 'Imports not verified'
assert shutil.disk_usage(str(root)).free > 8 * 1024**3, 'Disk floor'
assert not subprocess.check_output(['docker', 'ps', '-q'], text=True).strip(), 'Containers active'
assert subprocess.run(['docker', 'inspect', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode != 0
assert not any(line.split()[3].endswith(':2000') for line in subprocess.check_output(['ss', '-lntH'], text=True).splitlines())
with (run / 'attempt-started.json').open('x') as f:
    json.dump({'wall': time.time(), 'route': 2273, 'seed': 1, 'attempt': 1}, f)

# Official evaluator owns server startup, through a shim using the preserved image.
carla_root = root / 'carla-launch'
carla_root.mkdir(exist_ok=True)
server = carla_root / 'server.py'
server.write_text('''import json,subprocess,sys
from pathlib import Path
cmd=['docker','run','--pull','never','--name','orion-route2273-seed1-v1','--user','carla','--entrypoint','/bin/bash','--privileged','--gpus','all','--network','host','--volume','/tmp/.X11-unix:/tmp/.X11-unix:rw','av-safeplan/carla:0.9.15-town12','./CarlaUE4.sh',*sys.argv[1:],'-quality-level=Low','-ResX=640','-ResY=360']
Path('/home/ubuntu/orion-runtime/runs/route2273-seed1-v1/server-command.json').write_text(json.dumps(cmd,indent=2))
raise SystemExit(subprocess.call(cmd))
''')
shim = carla_root / 'CarlaUE4.sh'
shim.write_text('#!/bin/bash\nexec /usr/bin/python3 /home/ubuntu/orion-runtime/carla-launch/server.py "$@"\n')
shim.chmod(0o755)
env = os.environ.copy()
env.update(PATH=str(root / 'env/bin') + ':' + env['PATH'],
           PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1',
           PYTHONPATH=':'.join(str(p) for p in [root, root / 'Orion', root / 'Bench2Drive/leaderboard', root / 'Bench2Drive/scenario_runner', root / 'carla-pythonapi/PythonAPI/carla']),
           CARLA_ROOT=str(carla_root), SCENARIO_RUNNER_ROOT=str(root / 'Bench2Drive/scenario_runner'),
           LEADERBOARD_ROOT=str(root / 'Bench2Drive/leaderboard'), IS_BENCH2DRIVE='1',
           SAVE_PATH=str(run / 'native-recordings'), ORION_AUDIT_DIR=str(run / 'audit'),
           CUDA_VISIBLE_DEVICES='0', PYTHONHASHSEED='1', TOKENIZERS_PARALLELISM='false',
           HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
           CUDA_CACHE_PATH='/opt/dlami/nvme/orion-scratch-20261119/cuda-cache',
           TORCH_EXTENSIONS_DIR='/opt/dlami/nvme/orion-scratch-20261119/torch-extensions')
command = [str(root / 'env/bin/python'), '-u', str(root / 'Bench2Drive/leaderboard/leaderboard/leaderboard_evaluator.py'),
           '--routes=' + str(run / 'route2273.xml'), '--repetitions=1', '--track=SENSORS',
           '--checkpoint=' + str(run / 'simulation_results.json'),
           '--agent=' + str(root / 'orion_smoke_agent.py'),
           '--agent-config=' + str(run / 'agent_fp16.py') + '+' + str(root / 'models/Orion.pth') + '+route2273',
           '--debug=0', '--debug-checkpoint=' + str(run / 'live_results.txt'),
           '--port=2000', '--traffic-manager-port=8000',
           '--traffic-manager-seed=1', '--timeout=300', '--gpu-rank=0']
(run / 'command.json').write_text(json.dumps(command, indent=2) + '\n')
(run / 'environment.json').write_text(json.dumps({k: env[k] for k in ['PATH', 'PYTHONPATH', 'CUDA_VISIBLE_DEVICES', 'PYTHONHASHSEED', 'CARLA_ROOT', 'IS_BENCH2DRIVE']}, indent=2))
stop = threading.Event()
def monitor():
    with (run / 'resources.jsonl').open('x', buffering=1) as f:
        while not stop.is_set():
            result = subprocess.run(['nvidia-smi', '--query-gpu=memory.used,utilization.gpu', '--format=csv,noheader,nounits'], capture_output=True, text=True)
            f.write(json.dumps({'wall': time.time(), 'gpu': result.stdout.strip(), 'free_disk': shutil.disk_usage(str(root)).free}) + '\n')
            stop.wait(5)
thread = threading.Thread(target=monitor, daemon=True)
thread.start()
started = time.time()
process = None
code = None
error = None
try:
    with (run / 'run.log').open('x') as log:
        process = subprocess.Popen(command, cwd=str(root / 'Orion'), env=env, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
        (run / 'evaluator.pid').write_text(str(process.pid))
        code = process.wait(timeout=3600)
except BaseException as exc:
    error = repr(exc)
    if process is not None and process.poll() is None:
        os.killpg(process.pid, signal.SIGTERM)
        try:
            code = process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            code = process.wait()
finally:
    with (run / 'server.log').open('w') as f:
        subprocess.run(['docker', 'logs', name], stdout=f, stderr=subprocess.STDOUT)
    subprocess.run(['docker', 'stop', '--time', '15', name], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    with (run / 'container-cleanup.json').open('w') as f:
        subprocess.run(['docker', 'inspect', name], stdout=f, stderr=subprocess.STDOUT)
    stop.set()
    thread.join(timeout=10)
    (run / 'finished.json').write_text(json.dumps({'exit_code': code, 'error': error, 'wall_seconds': time.time() - started, 'no_retry': True}, indent=2))
print((run / 'finished.json').read_text(), flush=True)
