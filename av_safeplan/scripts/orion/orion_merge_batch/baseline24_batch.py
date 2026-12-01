"""One attempt per original Town12 route, serial, guarded, no automatic retry."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import time

STAGE = Path(__file__).resolve().parent
ROOT = Path('/home/ubuntu/orion-runtime')
GIB = 1024 ** 3
lock = (ROOT / 'runs/baseline24.lock').open('a')
fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
status_path = STAGE / 'status.json'
manifest = json.loads((STAGE / 'manifest.json').read_text())


def write(path, value):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(value, indent=2) + '\n')
    temp.replace(path)


def active_gpu():
    output = subprocess.check_output(['nvidia-smi', '--query-compute-apps=pid', '--format=csv,noheader'], text=True)
    return [x.strip() for x in output.splitlines() if x.strip()]


def containers():
    return subprocess.check_output(['docker', 'ps', '-q'], text=True).split()


def environment(run):
    env = os.environ.copy()
    for k in ['MERGE_CASE', 'ORION_CASE_MANIFEST', 'AV_SAFEPLAN_SIMLINGO_OUTPUT']:
        env.pop(k, None)
    env.update(PATH=str(ROOT / 'env/bin') + ':' + env['PATH'],
               PYTHONNOUSERSITE='1', PYTHONDONTWRITEBYTECODE='1',
               PYTHONPATH=':'.join(map(str, [STAGE, ROOT, ROOT / 'Orion',
                       ROOT / 'Bench2Drive/leaderboard', ROOT / 'Bench2Drive/scenario_runner',
                       ROOT / 'carla-pythonapi/PythonAPI/carla'])),
               CARLA_ROOT=str(run / 'carla-launch'),
               SCENARIO_RUNNER_ROOT=str(ROOT / 'Bench2Drive/scenario_runner'),
               LEADERBOARD_ROOT=str(ROOT / 'Bench2Drive/leaderboard'),
               IS_BENCH2DRIVE='1', SAVE_PATH=str(run / 'native-recordings'),
               ORION_AUDIT_DIR=str(run / 'audit'), CUDA_VISIBLE_DEVICES='0',
               PYTHONHASHSEED='1', TOKENIZERS_PARALLELISM='false',
               HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
               CUDA_CACHE_PATH='/opt/dlami/nvme/orion-scratch-20261119/cuda-cache',
               TORCH_EXTENSIONS_DIR='/opt/dlami/nvme/orion-scratch-20261119/torch-extensions')
    return env


def interrupt(process):
    if process.poll() is not None:
        return
    os.kill(process.pid, signal.SIGINT)
    try:
        process.wait(timeout=30)
    except subprocess.TimeoutExpired:
        os.killpg(process.pid, signal.SIGKILL)
        process.wait(timeout=15)


def run_case(spec):
    run = STAGE / ('route-' + spec['route_id'])
    assert not (run / 'attempt-started.json').exists(), 'No retries authorized'
    assert shutil.disk_usage(ROOT).free >= 12 * GIB, 'Below 12GiB launch reserve'
    assert not containers(), 'Another container is active'
    assert not active_gpu(), 'Another GPU process is active'
    name = 'orion-b24-' + spec['route_id'] + '-20261122-v1'
    assert subprocess.run(['docker', 'inspect', name], capture_output=True).returncode != 0
    launch_dir = run / 'carla-launch'
    launch_dir.mkdir()
    command_prefix = ['docker', 'run', '--pull', 'never', '--name', name, '--label',
                      'orion.batch=' + STAGE.name, '--user', 'carla', '--entrypoint', '/bin/bash',
                      '--privileged', '--gpus', 'all', '--network', 'host', '--volume',
                      '/tmp/.X11-unix:/tmp/.X11-unix:rw',
                      'av-safeplan/carla:0.9.15-town12', './CarlaUE4.sh']
    server = 'import json,subprocess,sys\nfrom pathlib import Path\ncmd=' + repr(command_prefix)
    server += "+sys.argv[1:]+['-quality-level=Low','-ResX=640','-ResY=360']\n"
    server += 'Path(' + repr(str(run / 'server-command.json')) + ').write_text(json.dumps(cmd,indent=2))\n'
    server += 'raise SystemExit(subprocess.call(cmd))\n'
    (launch_dir / 'server.py').write_text(server)
    shim = launch_dir / 'CarlaUE4.sh'
    shim.write_text('#!/bin/bash\nexec /usr/bin/python3 ' + str(launch_dir / 'server.py') + ' "$@"\n')
    shim.chmod(0o755)
    env = environment(run)
    cmd = [str(ROOT / 'env/bin/python'), '-u', str(STAGE / 'baseline24_entry.py'),
           '--routes=' + str(run / 'route.xml'), '--repetitions=1', '--track=SENSORS',
           '--checkpoint=' + str(run / 'simulation_results.json'),
           '--agent=' + str(STAGE / 'baseline24_agent.py'),
           '--agent-config=' + str(STAGE / 'agent_fp16.py') + '+' + str(ROOT / 'models/Orion.pth') + '+route' + spec['route_id'],
           '--debug=0', '--debug-checkpoint=' + str(run / 'live_results.txt'),
           '--port=2000', '--traffic-manager-port=8000', '--traffic-manager-seed=1',
           '--timeout=600', '--gpu-rank=0']
    write(run / 'command.json', cmd)
    write(run / 'environment.json', {k: env[k] for k in ['PATH', 'PYTHONPATH', 'CARLA_ROOT', 'SAVE_PATH',
                                                      'ORION_AUDIT_DIR', 'PYTHONHASHSEED', 'CUDA_VISIBLE_DEVICES']})
    started = time.time()
    write(run / 'attempt-started.json', dict(wall=started, seed=1, attempt=1, route_id=spec['route_id']))
    reason = None
    process = None
    try:
        with (run / 'run.log').open('x') as log, (run / 'resources.jsonl').open('x') as resources:
            process = subprocess.Popen(cmd, cwd=ROOT / 'Orion', env=env, stdout=log,
                                       stderr=subprocess.STDOUT, start_new_session=True)
            (run / 'evaluator.pid').write_text(str(process.pid))
            while process.poll() is None:
                free = shutil.disk_usage(ROOT).free
                gpu = subprocess.check_output(['nvidia-smi', '--query-gpu=memory.used,utilization.gpu',
                                               '--format=csv,noheader,nounits'], text=True).strip()
                resources.write(json.dumps(dict(wall=time.time(), free_disk=free, gpu=gpu)) + '\n')
                resources.flush()
                if free < 8 * GIB:
                    reason = '8GiB disk floor reached'
                elif time.time() - started > 7200:
                    reason = '7200s outer wall cap reached; censored'
                if reason:
                    interrupt(process)
                    break
                time.sleep(10)
    finally:
        if process is not None:
            interrupt(process)
        with (run / 'server.log').open('w') as f:
            subprocess.run(['docker', 'logs', name], stdout=f, stderr=subprocess.STDOUT)
        subprocess.run(['docker', 'stop', '--time', '15', name], capture_output=True, timeout=30)
        inspected = subprocess.run(['docker', 'inspect', name], capture_output=True, text=True)
        (run / 'container-cleanup.json').write_text(inspected.stdout or inspected.stderr)
    time.sleep(5)
    clean = not containers() and not active_gpu()
    records = []
    results = run / 'simulation_results.json'
    if results.exists():
        records = json.loads(results.read_text()).get('_checkpoint', {}).get('records', [])
    statuses = [r.get('status') for r in records]
    acceptable = {'Completed', 'Failed - Agent got blocked', 'Failed - Agent deviated from the route',
                  'Failed - Route timeout'}
    infra = reason or (None if process is not None and process.returncode == 0 and len(records) == 1
                      and statuses[0] in acceptable else 'Evaluator/runtime/setup outcome requires review')
    if not clean:
        infra = infra or 'CARLA/GPU cleanup not confirmed'
    video = run / 'audit/surround.mp4'
    native = list((run / 'native-recordings').glob('*/rgb_front/*.png'))
    collision_file = run / 'audit/collisions.jsonl'
    callbacks = [json.loads(l) for l in collision_file.read_text().splitlines()] if collision_file.exists() else []
    constructed = []
    scenario_file = run / 'audit/scenarios.jsonl'
    if scenario_file.exists():
        constructed = [json.loads(l) for l in scenario_file.read_text().splitlines()]
    if not video.exists() or video.stat().st_size < 1024 or not native or not constructed:
        infra = infra or 'Video/native camera frames/scenario construction evidence missing'
    if 'Skipping scenario' in (run / 'run.log').read_text(errors='replace'):
        infra = infra or 'Native evaluator skipped scenario setup'
    video_check = subprocess.run([str(ROOT / 'env/bin/python'), '-c',
        'import cv2,json,sys; c=cv2.VideoCapture(sys.argv[1]); '
        'n=int(c.get(cv2.CAP_PROP_FRAME_COUNT)); first=c.read()[0]; '
        'c.set(cv2.CAP_PROP_POS_FRAMES,max(0,n-1)); last=c.read()[0]; '
        'print(json.dumps(dict(frames=n,first_decoded=first,last_decoded=last))); '
        'sys.exit(0 if n>0 and first and last else 1)', str(video)], capture_output=True, text=True)
    (run / 'video-verification.json').write_text(video_check.stdout or video_check.stderr)
    if video_check.returncode:
        infra = infra or 'Review video decoding failed'
    summary = dict(route_id=spec['route_id'], statuses=statuses, records=records,
                   exit_code=process.returncode if process else None, wall_seconds=time.time() - started,
                   blocker=infra, cleanup_confirmed=clean, video=str(video), native_front_frames=len(native),
                   callbacks=len(callbacks), accepted_callback_events=sum(x['evaluator_accepted'] for x in callbacks),
                   scenarios_constructed=constructed, no_retry=True)
    write(run / 'finished.json', summary)
    return summary


def main():
    (STAGE / 'batch.pid').write_text(str(os.getpid()))
    completed = []
    try:
        for spec in manifest['routes']:
            write(status_path, dict(stage='running', current_route=spec['route_id'], completed=completed,
                                    remaining=24-len(completed), wall=time.time()))
            print('START', spec['route_id'], flush=True)
            summary = run_case(spec)
            completed.append(summary)
            print('FINISHED', spec['route_id'], summary['statuses'], 'blocker=', summary['blocker'], flush=True)
            if summary['blocker']:
                raise RuntimeError(summary['blocker'])
            if len(completed) == 3:
                write(STAGE / 'first-three-checkpoint.json', dict(automatic_review_passed=True,
                      note='User authorized all 24; continue after recording/runtime checks pass.',
                      completed=completed))
        write(status_path, dict(stage='finished', completed=completed, remaining=0, wall=time.time()))
        write(STAGE / 'finished.json', dict(stage='finished', cases=len(completed), wall=time.time()))
    except BaseException as exc:
        write(status_path, dict(stage='blocked', blocker=repr(exc), completed=completed,
                                remaining=24-len(completed), wall=time.time()))
        write(STAGE / 'finished.json', dict(stage='blocked', blocker=repr(exc), wall=time.time()))
        raise


if __name__ == '__main__':
    main()
