"""Launch one stationary CARLA capacity probe, never a policy episode."""
import ast
import argparse
import json
from pathlib import Path
import subprocess
import urllib.request
import xml.etree.ElementTree as ET

HOST="ubuntu@ec2-3-133-159-35.us-east-2.compute.amazonaws.com"
OPTIONS=["-o","BatchMode=yes","-o","ConnectTimeout=8","-o","StrictHostKeyChecking=yes","-o","HostKeyAlias=ec2-3-148-223-181.us-east-2.compute.amazonaws.com","-i","/Users/nikarn/Downloads/ml-dev-key.pem"]
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument("--approved-retry",action="store_true",help="Use only after explicit user approval for one capacity-probe retry")
args=parser.parse_args()
FOLDER="/tmp/orion-fit-probe-20261119"+("-retry1" if args.approved_retry else "")
url="https://raw.githubusercontent.com/xiaomi-mlab/Orion/657f3cf09b745d3972affb84d68f7e376140b221/team_code/orion_b2d_agent.py"
with urllib.request.urlopen(url,timeout=20) as r:source=r.read().decode()
function=next(x for x in ast.walk(ast.parse(source)) if isinstance(x,ast.FunctionDef) and x.name=="sensors")
assert not any(isinstance(x,ast.Call) for x in ast.walk(function)),"Unexpected non-literal sensor specification"
namespace={"IS_BENCH2DRIVE":True}
exec(compile(ast.Module(body=[function],type_ignores=[]),"official-sensor-spec","exec"),namespace)
specs=namespace["sensors"](None)
route=next(r for r in ET.parse("artifacts/bench2drive/bench2drive220.xml").getroot().findall("route") if r.get("id")=="2273")
points=[{k:float(p.get(k)) for k in ("x","y","z")} for p in route.findall("waypoints/position")]
config=dict(route_id="2273",sites=[points[0],points[len(points)//2],points[-1]],cameras=[s for s in specs if s["type"]=="sensor.camera.rgb"],quality="Low",fixed_delta_seconds=.05,no_policy=True)
setup="from pathlib import Path; p=Path({!r}); p.mkdir(exist_ok=False); (p/'probe-config.json').write_text({!r})".format(FOLDER,json.dumps(config,indent=2)+"\n")
subprocess.run(["ssh",*OPTIONS,HOST,"python3 -"],input=setup,text=True,check=True)
subprocess.run(["scp",*OPTIONS,"task_scripts/orion_capacity_probe.py",HOST+":"+FOLDER+"/probe.py"],check=True)
orchestrator='''import subprocess,json,os
from pathlib import Path
p=Path("/tmp/orion-fit-probe-20261119");name="orion-fit-probe-20261119"
assert not subprocess.check_output(["docker","ps","-q"],text=True).strip(),"Another container is active"
assert subprocess.run(["docker","inspect",name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode!=0,"Probe already exists; no retry"
ports=subprocess.check_output(["ss","-lntH"],text=True)
assert not any(line.split()[3].endswith(":2000") for line in ports.splitlines()),"CARLA RPC port in use"
command=["docker","run","--detach","--pull","never","--name",name,"--user","carla","--entrypoint","/bin/bash","--privileged","--gpus","all","--network","host","--volume","/tmp/.X11-unix:/tmp/.X11-unix:rw","av-safeplan/carla:0.9.15-town12","./CarlaUE4.sh","-RenderOffScreen","-nosound","-quality-level=Low","-ResX=640","-ResY=360","-carla-rpc-port=2000"]
(p/"launch-command.json").write_text(json.dumps(command,indent=2)+"\\n")
try:
 result=subprocess.run(command,capture_output=True,text=True,check=True);(p/"container-id").write_text(result.stdout)
 env=os.environ.copy();env["PYTHONDONTWRITEBYTECODE"]="1";env["PYTHONNOUSERSITE"]="1"
 with (p/"probe.log").open("w") as log:
  result=subprocess.run(["/home/ubuntu/av-safeplan-runtime/micromamba/envs/av-safeplan-behavior/bin/python","-B",str(p/"probe.py"),str(p)],env=env,stdout=log,stderr=subprocess.STDOUT,timeout=360)
 print("probe_exit",result.returncode,flush=True)
finally:
 with (p/"docker-logs.txt").open("w") as log:subprocess.run(["docker","logs",name],stdout=log,stderr=subprocess.STDOUT)
 with (p/"container-before-cleanup.json").open("w") as log:subprocess.run(["docker","inspect",name],stdout=log,stderr=subprocess.STDOUT)
 subprocess.run(["docker","stop","--time","15",name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
 with (p/"container-after-cleanup.json").open("w") as log:subprocess.run(["docker","inspect",name],stdout=log,stderr=subprocess.STDOUT)
 print("probe_container_stopped; no image/environment changes",flush=True)
if (p/"capacity-result.json").exists():print((p/"capacity-result.json").read_text(),flush=True)
'''
if args.approved_retry:
    orchestrator=orchestrator.replace("orion-fit-probe-20261119","orion-fit-probe-20261119-retry1")
    orchestrator=orchestrator.replace('env["PYTHONNOUSERSITE"]="1"','env["PYTHONNOUSERSITE"]="1";env["CARLA_READINESS_SECONDS"]="300"')
    orchestrator=orchestrator.replace("timeout=360)","timeout=720)")
subprocess.run(["ssh",*OPTIONS,HOST,"python3 -u -"],input=orchestrator,text=True,check=True)
