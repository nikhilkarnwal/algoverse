"""Prepare isolated earlier-spawn ORION cases from the frozen qualification."""
import ast
import hashlib
import json
from pathlib import Path
import shutil

root=Path('/home/ubuntu/orion-runtime')
stage=root/'runs/qualified-merges-early3-seed1-20261119-v1'
manifest=json.loads((stage/'manifest.json').read_text())
source=(stage/'traffic_wrapper.py').read_text()
def replace_once(text,old,new):
    assert text.count(old)==1,old
    return text.replace(old,new)

traffic=replace_once(source,'FIVE_OFFSETS = (-52, -37, -22, 7)',
    'CASE_SPEC = json.loads(Path(os.environ["ORION_CASE_MANIFEST"]).read_text())\nFIVE_OFFSETS = tuple(CASE_SPEC["offsets"])')
traffic=traffic.replace('from earlier_merge_support import extend_flow, shifted_positions','from earlier_merge_support import shifted_positions\nfrom batch_geometry_support import extend_for_shift')
traffic=replace_once(traffic,'            self.flow = extend_flow(self.flow, 45.)','            self.base_flow = list(self.flow)')
traffic=replace_once(traffic,'                self.positions, shift_audit = shifted_positions(self.flow, self.original_positions, self._speed, 3.)','                self.flow = extend_for_shift(self.base_flow, self.original_positions, self._speed, 3.)\n                self.distances = stations(self.flow)\n                CarlaDataProvider._earlier_flow_lane_keys = {(w.road_id,w.lane_id) for w in self.flow}\n                self.positions, shift_audit = shifted_positions(self.flow, self.original_positions, self._speed, 3.)')
traffic=replace_once(traffic,'            self.gate = gate.transform.location',
'''            self.gate = gate.transform.location
            nodes = [locations(n, carla) for n in route.findall("waypoints/position")]
            path = [wp for a,b in zip(nodes,nodes[1:]) for wp,_ in planner.trace_route(a,b)]
            gate_index = min(range(len(path)), key=lambda i: path[i].transform.location.distance(self.gate))
            self.approach = path[:gate_index+1]
            self.approach_stations = stations(self.approach)
            self.original_gate_seen = False''')
traffic=replace_once(traffic,'''                if loc is None or GameTime.get_time() < 31.7:
                    return py_trees.common.Status.RUNNING''',
'''                if loc is None:
                    return py_trees.common.Status.RUNNING
                velocity = ego.get_velocity()
                speed = math.hypot(velocity.x, velocity.y)
                i = min(range(len(self.approach)), key=lambda k: loc.distance(self.approach[k].transform.location))
                remaining = self.approach_stations[-1] - self.approach_stations[i] - 5.
                predicted_eta = remaining / max(speed, .01)
                fixed = CASE_SPEC.get("reference_baseline_spawn_s")
                eligible = GameTime.get_time() >= fixed-3. if fixed is not None else predicted_eta <= 3. and (speed >= .5 or remaining <= 0)
                if not eligible:
                    return py_trees.common.Status.RUNNING''')
traffic=replace_once(traffic,'                emit("earlier_placement_resolved", baseline_spawn_s=34.7, earlier_spawn_s=31.7, lead_s=3., shift_audit=shift_audit)',
'''                emit("earlier_placement_resolved", baseline_spawn_s=CASE_SPEC.get("reference_baseline_spawn_s"),
                     earlier_spawn_s=self.staged_at, lead_s=3., predicted_original_gate_eta_s=predicted_eta,
                     trigger_method="known baseline minus3s" if fixed is not None else "predicted3s approach to original5m gate",
                     shift_audit=shift_audit)''')
traffic=replace_once(traffic,'                if len(self._actor_list) != 4:',
    '                if len(self._actor_list) < 2:')
traffic=traffic.replace('Merge variant could not stage at least three vehicles','Merge variant could not stage at least two vehicles')
traffic=replace_once(traffic,'            now = GameTime.get_time()',
'''            now = GameTime.get_time()
            if self.staged and not self.original_gate_seen and loc is not None and loc.distance(self.gate) <= 5.:
                self.original_gate_seen = True
                emit("original_gate_reached", observed_spawn_lead_s=now-self.staged_at,
                     requested_lead_s=3., distance_to_gate_m=loc.distance(self.gate))''')
ast.parse(traffic)
observer=(stage/'orion_earlier_agent.py').read_text()
observer=observer.replace('targets[2].id','targets[min(2,len(targets)-1)].id')
observer=observer.replace("'primary_rank': 3", "'primary_rank': min(3,len(targets))")
ast.parse(observer)
base_launch=(stage/'launch.py').read_text()
old_name='rear-left-run01-earlier3s-seed1-v2'
prepared=[]
for index,c in enumerate(manifest['qualified'],1):
    if c.get('completed_compatible_pilot'):
        c['batch_disposition']='reuse completed compatible pilot';continue
    name='qualified-early3-%02d-%s-seed1-v1'%(index,c['label'])
    run=root/'runs'/name;run.mkdir(exist_ok=False)
    shutil.copy2(c['route'],str(run/'route.xml'))
    shutil.copy2(str(stage/'agent_fp16.py'),str(run/'agent_fp16.py'))
    shutil.copy2(str(stage/'earlier_merge_support.py'),str(run/'earlier_merge_support.py'))
    shutil.copy2(str(stage/'batch_geometry_support.py'),str(run/'batch_geometry_support.py'))
    (run/'traffic_wrapper.py').write_text(traffic)
    (run/'orion_earlier_agent.py').write_text(observer)
    spec=dict(c,run=str(run),seed=1,minimum_runtime_cars=2)
    if c['label']=='prior-run02':spec['reference_baseline_spawn_s']=32.85
    (run/'case.json').write_text(json.dumps(spec,indent=2)+'\n')
    launch=base_launch.replace(old_name,name)
    gate="preflight=json.loads((run/'preflight/result.json').read_text())\nassert preflight['frames']==101 and len(preflight['shift_audit'])==4, 'Placement preflight incomplete'"
    launch=replace_once(launch,gate,"assert json.loads((run/'case.json').read_text())['qualified'], 'Geometry not qualified'")
    launch=launch.replace("env.update(MERGE_CASE='4-fast',", "env.update(ORION_CASE_MANIFEST=str(run/'case.json'), MERGE_CASE='4-fast',")
    launch=launch.replace('process.wait(timeout=3600)','process.wait(timeout=7200)')
    launch=launch.replace("            stop.wait(5)",'''            if shutil.disk_usage(str(root)).free < 8*1024**3:
                (run/'disk-floor.json').write_text(json.dumps({'reason':'8GiB disk floor','wall':time.time()}))
                if process is not None and process.poll() is None:
                    os.kill(process.pid,signal.SIGINT)
                stop.set()
                break
            stop.wait(5)''')
    launch=launch.replace("assert json.loads((run/'case.json').read_text())['qualified'], 'Geometry not qualified'", "case_spec=json.loads((run/'case.json').read_text())\nassert case_spec['qualified'], 'Geometry not qualified'")
    launch=launch.replace("'route': 2, 'seed': 1", "'route_id': case_spec['route_id'], 'source_label': case_spec['label'], 'seed': 1")
    launch=launch.replace("+ '+route2273'", "+ '+' + case_spec['label']")
    ast.parse(launch);(run/'launch.py').write_text(launch)
    c.update(batch_disposition='prepared',run=str(run),case_source_sha256=hashlib.sha256(traffic.encode()).hexdigest())
    prepared.append(str(run))
(stage/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
(stage/'queue.json').write_text(json.dumps(prepared,indent=2)+'\n')
print(json.dumps({'prepared':len(prepared),'reused':sum('completed_compatible_pilot' in c for c in manifest['qualified'])}))
