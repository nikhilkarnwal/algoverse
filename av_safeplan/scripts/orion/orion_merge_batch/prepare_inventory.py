"""Recover frozen prior cases and the exact earlier Town12 benchmark inventory."""
import copy
import hashlib
import json
from pathlib import Path
import shutil
import xml.etree.ElementTree as ET

root = Path('/home/ubuntu/orion-runtime')
old = Path('/home/ubuntu/av-safeplan-runtime')
stage = root/'runs/qualified-merges-early3-seed1-20261119-v1'
stage.mkdir(exist_ok=False)
(stage/'candidates').mkdir()
known = []
for label, source in [('train84', old/'merge-20-four-seed1-20261112-v1/pilot-1/route.xml'),
                      ('train78', old/'merge-20-four-seed1-20261112-v1/pilot-2/route.xml')]:
    known.append((label, source, 4))
for i in range(1,5):
    known.append(('prior-run%02d'%i, old/('merge-ten-flex-seed1-20261112-v1/run-%02d/route.xml'%i),4))
for rid in [2283,3048,23658,23659,23687,23910,23930,2201]:
    known.append(('prior-route%d'%rid,old/('merge-eight-seed1-20261112-v1/route-%d/route.xml'%rid),2 if rid==2201 else 3))
known.append(('prior-parent27',old/'merge-density-seed1-20261111-v1/route.xml',3))
pool=[]
for label, source, maximum in known:
    node=ET.parse(str(source)).getroot().find('route')
    pool.append((label,node,source,maximum,True))
benchmark=old/'merge-ten-flex-seed1-20261112-v1/bench2drive-town12-104.xml'
for route in ET.parse(str(benchmark)).getroot().findall('route'):
    sc=route.find('scenarios/scenario')
    # Same source pool as the earlier 50-route merge scan. Unsupported families
    # will receive an explicit rejection rather than a substituted scenario.
    if sc is not None and sc.get('type') in {
        'MergerIntoSlowTraffic','MergerIntoSlowTrafficV2','EnterActorFlow',
        'InterurbanActorFlow','InterurbanAdvancedActorFlow','HighwayExit',
        'SignalizedJunctionLeftTurnEnterFlow','NonSignalizedJunctionLeftTurnEnterFlow',
        'SequentialLaneChange','ParkingExit','SignalizedJunctionRightTurn',
        'NonSignalizedJunctionLeftTurn','CrossingBicycleFlow','HighwayCutIn',
        'SignalizedJunctionLeftTurn','NonSignalizedJunctionRightTurn'}:
        pool.append(('benchmark-'+route.get('id'),route,benchmark,4,False))
seen={}; candidates=[]
for label, route, source, maximum, previously_attempted in pool:
    sc=route.find('scenarios/scenario')
    signature=ET.tostring(sc,encoding='unicode') if sc is not None else ''
    # Deduplicate the same configured hazard, preserving the frozen attempted
    # route instead of silently swapping it for a longer benchmark route.
    key=hashlib.sha256(signature.encode()).hexdigest()
    if key in seen:
        seen[key]['aliases'].append(label)
        continue
    directory=stage/'candidates'/label;directory.mkdir()
    if previously_attempted:
        shutil.copy2(str(source),str(directory/'route.xml'))
    else:
        xml=ET.Element('routes');xml.append(copy.deepcopy(route))
        ET.ElementTree(xml).write(str(directory/'route.xml'),encoding='utf-8',xml_declaration=True)
    item=dict(label=label,key=key,aliases=[],source=str(source),route=str(directory/'route.xml'),
              route_id=route.get('id'),scenario=sc.get('type') if sc is not None else None,
              maximum_cars=maximum,previously_attempted=previously_attempted,
              route_sha256=hashlib.sha256((directory/'route.xml').read_bytes()).hexdigest())
    # Reuse the valid pilot, never rerun its observer-error attempt.
    completed=root/'runs/rear-left-run01-earlier3s-seed1-v2'
    if (directory/'route.xml').read_bytes()==(completed/'route.xml').read_bytes():
        item['completed_compatible_pilot']=str(completed)
    candidates.append(item);seen[key]=item
(stage/'inventory.json').write_text(json.dumps(candidates,indent=2)+'\n')
for filename in ['traffic_wrapper.py','earlier_merge_support.py','orion_earlier_agent.py',
                 'render_orion_earlier_review.py','agent_fp16.py','launch.py']:
    shutil.copy2(str(root/'runs/rear-left-run01-earlier3s-seed1-v2'/filename),str(stage/filename))
print(json.dumps({'stage':str(stage),'candidate_cases':len(candidates),
                  'frozen_prior_attempts':sum(c['previously_attempted'] for c in candidates),
                  'compatible_completed':sum('completed_compatible_pilot' in c for c in candidates)}))
