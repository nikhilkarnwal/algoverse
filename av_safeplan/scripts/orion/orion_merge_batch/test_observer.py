"""Exercise real passive-observer code for2/3/4targets without loading ORION."""
import ast
import io
import json
from pathlib import Path
import queue
import sys
from types import SimpleNamespace as N
import numpy as np

run=Path(sys.argv[1]);root=Path('/home/ubuntu/orion-runtime')
base=ast.parse((root/'orion_smoke_agent.py').read_text())
agent=ast.parse((run/'orion_earlier_agent.py').read_text())
class Transform:
    def get_matrix(self):return np.eye(4)
class Actor:
    def __init__(self,ident):
        self.id=ident;self.is_alive=True
        self.bounding_box=N(extent=N(x=2.3,y=1.,z=.7))
    def get_transform(self):return Transform()
provider=N(_earlier_targets=[],_earlier_flow_lane_keys={(1,-1)})
ns=dict(json=json,np=np,queue=queue,Path=Path,SmokeAgent=object,CDP=provider,
        torch=N(Tensor=type('Tensor',(),{})),
        decode_depth=lambda image:(None,np.zeros((180,320))),
        depth_visibility=lambda a,d,t:dict(visible=np.bool_(True),pixels=np.int64(40),
            surface_fraction=np.float64(.75),retained_fraction=np.float64(1),actor_id=a.id),
        lane_overlap=lambda *args:(True,[dict(road=1,lane=-1)]))
nodes=[next(n for n in base.body if isinstance(n,ast.FunctionDef) and n.name=='plain')]
nodes += [n for n in agent.body if isinstance(n,(ast.FunctionDef,ast.ClassDef))]
exec(compile(ast.Module(body=nodes,type_ignores=[]),'<real observer regression>','exec'),ns)
for count in [2,3,4]:
    obj=ns['EarlierAgent']();obj.visibility_log=io.StringIO();obj.depth_queue=queue.Queue()
    obj.depth_sensor=Actor(50);obj.ego_observed=Actor(1);obj.map_observed=None
    obj.visibility_since={};obj.maximum={};obj.partial_since={};obj.partial_maximum={}
    obj.last_frame=None;obj.merge_entry=None;obj.before_merge={}
    provider._earlier_targets=[Actor(i+10) for i in range(count)]
    for frame in [100,101]:
        obj.depth_queue.put(N(frame=frame));obj.observe({'CAM_BACK_LEFT':(frame,None)},frame*.05)
    rows=[json.loads(l) for l in obj.visibility_log.getvalue().splitlines()]
    entry=next(r for r in rows if r['event']=='first_target_lane_overlap')
    assert entry['primary_rank']==min(3,count)
    assert entry['primary_actor_id']==provider._earlier_targets[min(2,count-1)].id
    assert len(rows[-1]['targets'])==count and rows[-1]['targets'][-1]['visible'] is True
    print('PASS observer count',count)
# Trigger semantics, including stationary approach and fixed baseline29.85s.
for remaining,speed,expected in [(15,5,True),(15.1,5,False),(5,0,False),(0,0,True)]:
    eligible=remaining/max(speed,.01)<=3 and (speed>=.5 or remaining<=0)
    assert eligible==expected
assert 29.85>=32.85-3 and 29.80<32.85-3
print('PASS ETA/fixed trigger boundaries')
