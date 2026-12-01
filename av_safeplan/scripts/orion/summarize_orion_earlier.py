"""Summarize preserved evaluator and passive audit evidence after termination."""
import hashlib
import json
from pathlib import Path
import re
import sys
import cv2

run = Path(sys.argv[1])
assert (run / 'finished.json').exists()
rows = [json.loads(l) for l in (run/'merge-actors.jsonl').open()]
visibility = [json.loads(l) for l in (run/'audit/visibility.jsonl').open()]
controls = [json.loads(l) for l in (run/'audit/policy.jsonl').open() if '"event": "control"' in l]
record = json.loads((run/'simulation_results.json').read_text())['_checkpoint']['records'][0]
contacts = []
for category in ['collisions_vehicle', 'collisions_layout', 'collisions_pedestrian']:
    for description in record['infractions'][category]:
        hit = {'category': category, 'description': description}
        point = re.search(r'x=([\d.-]+), y=([\d.-]+), z=([\d.-]+)', description)
        if point:
            xyz = [float(v) for v in point.groups()]
            nearest = min(controls, key=lambda r: sum((a-b)**2 for a,b in zip(r['metrics']['location'],xyz)))
            hit.update(inferred_sim_time=nearest['timestamp'],
                       pose_match_error_m=sum((a-b)**2 for a,b in zip(nearest['metrics']['location'],xyz))**.5)
        actor = re.search(r'id=(\d+)', description)
        if actor and 'inferred_sim_time' in hit:
            aid = int(actor.group(1))
            prior = [a for r in visibility if r['event']=='visibility' and r['timestamp'] < hit['inferred_sim_time']
                     for a in r['targets'] if a.get('actor_id')==aid]
            if prior:
                hit['rear_left_exposure_before_contact'] = {
                    'max_clear_s': max(a['maximum_continuous_seconds'] for a in prior),
                    'max_partial_s': max(a.get('partial_maximum_continuous_seconds',0) for a in prior)}
        contacts.append(hit)
summary = dict(run=str(run), finished=json.loads((run/'finished.json').read_text()),
               status=record['status'], scores=record['scores'], meta=record['meta'],
               staging=next(r for r in rows if r['event']=='staged'),
               placement=next(r for r in rows if r['event']=='earlier_placement_resolved'),
               observed_actors=next(r['scenario_actors'] for r in rows if r['event']=='sample' and r['scenario_actors'] and all(abs(a['x'])+abs(a['y'])>1 for a in r['scenario_actors'])),
               target_lane_entry=next((r for r in visibility if r['event']=='first_target_lane_overlap'),None),
               visibility_summary=next(r for r in visibility if r['event']=='visibility_summary'),
               evaluator_contacts=contacts, control_steps=len(controls), videos={})
for filename in ['surround.mp4','surround-visibility-review.mp4']:
    p=run/'audit'/filename
    if not p.exists():
        continue
    cap=cv2.VideoCapture(str(p))
    summary['videos'][filename]=dict(bytes=p.stat().st_size,sha256=hashlib.sha256(p.read_bytes()).hexdigest(),
                                   frames=int(cap.get(cv2.CAP_PROP_FRAME_COUNT)),fps=cap.get(cv2.CAP_PROP_FPS),
                                   width=int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)),height=int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
    cap.release()
(run/'review-summary.json').write_text(json.dumps(summary,indent=2)+'\n')
print(json.dumps(summary,indent=2))
