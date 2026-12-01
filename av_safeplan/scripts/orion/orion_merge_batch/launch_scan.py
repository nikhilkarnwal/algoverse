"""One bounded, own-container geometry preflight with preserved logs."""
import json
import os
from pathlib import Path
import subprocess

root=Path('/home/ubuntu/orion-runtime')
stage=root/'runs/qualified-merges-early3-seed1-20261119-v1'
name='orion-qualified-merge-geometry-v2'
previous=stage/'geometry-attempt1-fixed45m';previous.mkdir(exist_ok=False)
for filename in ['geometry-command.json','geometry.log','geometry-server.log','geometry-cleanup.json','qualification-audit.json','manifest.json']:
    p=stage/filename
    if p.exists():p.rename(previous/filename)
assert not subprocess.check_output(['docker','ps','-q'],text=True).strip()
cmd=['docker','run','--detach','--pull','never','--name',name,'--user','carla',
     '--entrypoint','/bin/bash','--privileged','--gpus','all','--network','host',
     'av-safeplan/carla:0.9.15-town12','./CarlaUE4.sh','-RenderOffScreen','-nosound',
     '-quality-level=Low','-ResX=640','-ResY=360','-carla-rpc-port=2000']
(stage/'geometry-command.json').write_text(json.dumps(cmd,indent=2)+'\n')
env=os.environ.copy();env.update(PYTHONNOUSERSITE='1',PYTHONDONTWRITEBYTECODE='1',
    PYTHONPATH=str(root/'carla-pythonapi/PythonAPI/carla'))
try:
    subprocess.check_call(cmd)
    with (stage/'geometry.log').open('x') as f:
        p=subprocess.run([str(root/'env/bin/python'),'-u',str(stage/'scan_geometry.py'),str(stage)],
                         env=env,stdout=f,stderr=subprocess.STDOUT,timeout=900)
    print('geometry_exit',p.returncode,flush=True)
    print((stage/'geometry.log').read_text()[-5000:],flush=True)
finally:
    with (stage/'geometry-server.log').open('w') as f:subprocess.run(['docker','logs',name],stdout=f,stderr=subprocess.STDOUT)
    subprocess.run(['docker','stop','--time','15',name],stdout=subprocess.DEVNULL)
    with (stage/'geometry-cleanup.json').open('w') as f:subprocess.run(['docker','inspect',name],stdout=f)
