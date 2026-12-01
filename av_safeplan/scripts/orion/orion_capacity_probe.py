"""One stationary CARLA-only GPU probe. No ORION, driving policy or recordings."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import threading
import time

import carla

folder=Path(sys.argv[1])
config=json.loads((folder/"probe-config.json").read_text())
stop=threading.Event()
samples=[]
phase="rpc_startup"
started=time.monotonic()


def sample():
    try:
        line=subprocess.check_output(["nvidia-smi","--query-gpu=memory.total,memory.used","--format=csv,noheader,nounits"],text=True,timeout=5).strip().splitlines()[0]
        total,used=map(int,line.split(","))
        listening=bool(subprocess.check_output(["ss","-lntH","sport = :2000"],text=True,timeout=5).strip())
        row=dict(wall_seconds=round(time.monotonic()-started,3),phase=phase,total_mib=total,used_mib=used,rpc_port_listening=listening)
        samples.append(row)
        with (folder/"gpu-samples.jsonl").open("a") as f:f.write(json.dumps(row)+"\n")
    except Exception as e:
        with (folder/"sampling-errors.log").open("a") as f:f.write(repr(e)+"\n")


def sampler():
    while not stop.is_set():
        sample();stop.wait(1)


thread=threading.Thread(target=sampler,daemon=True);thread.start()
owned=[]
world=None
before=None
startup_seconds=int(os.environ.get("CARLA_READINESS_SECONDS","120"))
result=dict(kind="stationary simulator capacity probe, not a driving run",orion_loaded=False,route="2273",seed=1,startup_budget_seconds=startup_seconds)
try:
    deadline=time.monotonic()+startup_seconds
    while True:
        try:
            client=carla.Client("127.0.0.1",2000);client.set_timeout(2)
            result["server_version"]=client.get_server_version();break
        except RuntimeError:
            if time.monotonic()>=deadline:raise
            time.sleep(1)
    phase="town12_load"
    client.set_timeout(150)
    world=client.load_world("Town12")
    result["client_version"]=client.get_client_version()
    before=world.get_settings()
    settings=world.get_settings();settings.synchronous_mode=True;settings.fixed_delta_seconds=.05
    world.apply_settings(settings)
    m=world.get_map()
    wp=m.get_waypoint(carla.Location(**config["sites"][0]))
    tf=wp.transform;tf.location.z+=.3
    world.get_spectator().set_transform(carla.Transform(tf.location+carla.Location(z=25),carla.Rotation(pitch=-60,yaw=tf.rotation.yaw)))
    bp=world.get_blueprint_library().find("vehicle.lincoln.mkz_2020");bp.set_attribute("role_name","hero")
    hero=world.try_spawn_actor(bp,tf)
    if hero is None:raise RuntimeError("Probe hero could not spawn; no retry")
    owned.append(hero)
    hero.apply_control(carla.VehicleControl(brake=1,hand_brake=True))
    for _ in range(10):world.tick(20)
    phase="town12_hero_no_cameras";sample()
    counts={}
    for spec in config["cameras"]:
        camera_bp=world.get_blueprint_library().find("sensor.camera.rgb")
        for key,value in dict(image_size_x=spec["width"],image_size_y=spec["height"],fov=spec["fov"],sensor_tick=.05).items():camera_bp.set_attribute(key,str(value))
        sensor=world.spawn_actor(camera_bp,carla.Transform(carla.Location(x=spec["x"],y=spec["y"],z=spec["z"]),carla.Rotation(pitch=spec["pitch"],yaw=spec["yaw"],roll=spec["roll"])),attach_to=hero)
        owned.append(sensor);counts[spec["id"]]=0
        def receive(image,name=spec["id"]):counts[name]+=1
        sensor.listen(receive)
    for index,position in enumerate(config["sites"]):
        wp=m.get_waypoint(carla.Location(**position));tf=wp.transform;tf.location.z+=.3
        hero.set_transform(tf);hero.set_target_velocity(carla.Vector3D())
        world.get_spectator().set_transform(carla.Transform(tf.location+carla.Location(z=25),carla.Rotation(pitch=-60,yaw=tf.rotation.yaw)))
        phase="town12_camera_site_{}".format(index)
        for _ in range(60):world.tick(20)
        sample()
        print(json.dumps(dict(phase=phase,camera_frames=counts)),flush=True)
    result["camera_frames"]=counts
    if any(n<60 for n in counts.values()):raise RuntimeError("Not all cameras produced sufficient frames")
    result["status"]="completed"
except Exception as e:
    result["status"]="failed";result["error"]=repr(e)
    raise
finally:
    phase="cleanup"
    for actor in reversed(owned):
        try:
            if actor.is_alive:
                if actor.type_id.startswith("sensor."):actor.stop()
                actor.destroy()
        except Exception as e:result.setdefault("cleanup_errors",[]).append(repr(e))
    if world is not None and before is not None:
        try:world.apply_settings(before)
        except Exception as e:result.setdefault("cleanup_errors",[]).append(repr(e))
    stop.set();thread.join(timeout=6)
    result["wall_seconds"]=round(time.monotonic()-started,3)
    result["peak_gpu_mib"]=max((x["used_mib"] for x in samples),default=None)
    result["phase_peaks_mib"]={name:max(x["used_mib"] for x in samples if x["phase"]==name) for name in sorted({x["phase"] for x in samples})}
    result["limitations"]="No ORION tensors/CUDA workspace, no dynamic traffic; static start/mid/end sites only. Not proof of co-resident model fit."
    (folder/"capacity-result.json").write_text(json.dumps(result,indent=2)+"\n")
    print(json.dumps(result),flush=True)
