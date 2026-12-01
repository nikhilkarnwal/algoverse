"""Geometry-only scan of the frozen source pool; no ORION/policy episode."""
import json
from pathlib import Path
import sys
import time
import xml.etree.ElementTree as ET
import carla
from agents.navigation.global_route_planner import GlobalRoutePlanner
from traffic_wrapper import layout, describe
from earlier_merge_support import shifted_positions
from batch_geometry_support import extend_for_shift

stage=Path(sys.argv[1])
for _ in range(300):
    try:
        client=carla.Client('127.0.0.1',2000);client.set_timeout(2)
        client.get_server_version();break
    except RuntimeError:time.sleep(1)
else:raise RuntimeError('CARLA readiness timeout')
client.set_timeout(180);world=client.load_world('Town12')
planner=GlobalRoutePlanner(world.get_map(),2.)
offsets={4:(-52,-37,-22,7),3:(-22,-7,7),2:(-7,7)}
audit=[];qualified=[]
for c in json.loads((stage/'inventory.json').read_text()):
    route=ET.parse(c['route']).getroot().find('route')
    row=dict(c,attempts=[])
    for count in range(c['maximum_cars'],1,-1):
        try:
            flow,_,merge,gate,placements=layout(planner,route,carla,{'4-fast':offsets[count]})
            extended=extend_for_shift(flow,placements['4-fast'],10.,3.)
            # Nominal ORION staging target10m/s checks the additional30m
            # corridor now. Actual staging target remains measured ego+5.
            shifted,shift=shifted_positions(extended,placements['4-fast'],10.,3.)
            row.update(qualified=True,count=count,offsets=offsets[count],merge=describe(merge),
                       original_gate=describe(gate),base_positions=[describe(w) for w in placements['4-fast']],
                       nominal_earlier_positions=[describe(w) for w in shifted],shift_audit=shift)
            qualified.append(row);break
        except Exception as e:
            row['attempts'].append({'count':count,'error':repr(e)})
    else:row['qualified']=False
    audit.append(row)
    (stage/'qualification-audit.json').write_text(json.dumps(audit,indent=2)+'\n')
    print(json.dumps({'label':c['label'],'qualified':row['qualified'],'count':row.get('count'),
                      'errors':row['attempts']}),flush=True)
(stage/'manifest.json').write_text(json.dumps(dict(
    policy='unchanged frozen official ORION FP16',seed=1,
    candidates=len(audit),qualified=qualified,rejected=[c for c in audit if not c['qualified']],
    spawn_rule='three-second predicted approach to original5m gate; known baseline times where available',
    upstream_rule='actual target speed at staging times3s upstream along certified lane',
    target_speed_rule='measured ego horizontal speed at staging+5m/s, then held as target',
    visibility='measured, never a hard pass/fail gate',training=False,safeplan=False,
    note='Geometry qualification is not proof of successful runtime spawning or scenario activation.'),indent=2)+'\n')
print('FINAL',json.dumps({'qualified':len(qualified),'rejected':len(audit)-len(qualified),
                         'counts':{str(n):sum(c['count']==n for c in qualified) for n in [4,3,2]}}),flush=True)
