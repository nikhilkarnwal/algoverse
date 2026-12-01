"""Extract native pre-impact review candidates without training or label approval."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys
import tarfile
from PIL import Image

ROOT=Path('/home/ubuntu/orion-runtime')
RUN=ROOT/'runs/qualified-early3-01-train84-seed1-v2'
OUT=ROOT/'extracted/orion-route84-collision3731-native2hz-v1'
HORIZON=3.
CAMERAS={'CAM_FRONT':'rgb_front','CAM_FRONT_LEFT':'rgb_front_left',
         'CAM_FRONT_RIGHT':'rgb_front_right','CAM_BACK':'rgb_back',
         'CAM_BACK_LEFT':'rgb_back_left','CAM_BACK_RIGHT':'rgb_back_right'}

def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def write(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value,indent=2,allow_nan=False)+'\n')

rows=[json.loads(l) for l in (RUN/'audit/policy.jsonl').open()]
controls={r['step']:r for r in rows if r['event']=='control'}
predictions={r['step']:r for r in rows if r['event']=='trajectory'}
sensors={r['timestamp']:r for r in rows if r['event']=='sensors_received'}
setup=next(r for r in rows if r['event']=='setup_completed')
results=json.loads((RUN/'simulation_results.json').read_text())
record=results['_checkpoint']['records'][0]
contact=next(s for s in record['infractions']['collisions_vehicle'] if 'id=3731 ' in s)
point=[float(v) for v in re.search(r'x=([\d.-]+), y=([\d.-]+), z=([\d.-]+)',contact).groups()]
impact=min(controls.values(),key=lambda r:sum((a-b)**2 for a,b in zip(r['metrics']['location'],point)))
impact_step=impact['step'];tc=impact['timestamp'];error=sum((a-b)**2 for a,b in zip(impact['metrics']['location'],point))**.5
assert impact_step==701 and error<.001
dt=controls[1]['timestamp']-controls[0]['timestamp'];assert abs(dt-.05)<1e-6
all_window=[s for s in sorted(controls) if impact_step-60<=s<impact_step]
anchors=[s for s in all_window if s%10==0]
assert len(all_window)==60 and anchors==[650,660,670,680,690,700]
native_dirs=list((RUN/'native-recordings').iterdir());assert len(native_dirs)==1
native=native_dirs[0]
traffic=[json.loads(l) for l in (RUN/'merge-actors.jsonl').open()]
staged=next(r for r in traffic if r['event']=='staged')
assert 3731 in staged['actor_ids'];rank=staged['actor_ids'].index(3731)+1
visibility={r['frame']:r for r in [json.loads(l) for l in (RUN/'audit/visibility.jsonl').open()] if r['event']=='visibility'}

OUT.parent.mkdir(exist_ok=True);OUT.mkdir(exist_ok=False)
incident_id='orion-route84-seed1-v2-ford3731-contact1'
group_id='town12-training-parent84-MergerIntoSlowTraffic_2'
incident=dict(id=incident_id,group_id=group_id,route_parent='84',seed=1,
    source_run=str(RUN),evaluator_status=record['status'],evaluator_description=contact,
    actor_id=3731,actor_type='vehicle.ford.mustang',actor_ownership='staged',staged_rank=rank,
    impact_sim_s=tc,impact_video_s=701/20,impact_policy_step=impact_step,
    timestamp_method='nearest recorded ego pose to evaluator rounded contact position',
    pose_match_error_m=error,timestamp_uncertainty_s=.05,
    positive_horizon_s=3,nominal_20hz_anchor_count=60,available_native_anchor_count=6,
    independent_incidents=1,approved_training_labels=0)
write(OUT/'incident.json',incident)
write(OUT/'calibration.json',dict(camera_names=list(CAMERAS),
    native_sensor_contract=setup['sensors'],native_lidar2img=setup['lidar2img'],
    stored_color_encoding='RGB PNG; native writer converted BGR to RGB',
    resize_crop_or_coordinate_conversion_performed=False))

image_info={}
context_steps=sorted({p for s in anchors for p in [s-20,s-10,s]})
assert context_steps==[630,640,650,660,670,680,690,700]
for step in context_steps:
    stem='%04d'%(step//10);control=controls[step]
    sensor=sensors[control['timestamp']]
    camera_ids={name:sensor['camera_frames'][name] for name in CAMERAS}
    assert len(set(camera_ids.values()))==1
    meta=json.loads((native/'meta'/(stem+'.json')).read_text())
    assert meta['plan']==control['native_pid']['plan']==predictions[step]['ego_fut_preds']
    assert abs(meta['speed']-control['native_pid']['speed'])<1e-10
    info={}
    for camera,folder in CAMERAS.items():
        source=native/folder/(stem+'.png');dest=OUT/'images'/camera/(stem+'.png')
        assert source.is_file()
        with Image.open(source) as image:
            assert image.size==(1600,900) and image.mode=='RGB'
            image.verify()
        dest.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(str(source),str(dest))
        sha=digest(source);assert digest(dest)==sha
        info[camera]=dict(path=str(dest.relative_to(OUT)),source_path=str(source),
            sha256=sha,width=1600,height=900,color='RGB',world_frame=camera_ids[camera])
    image_info[step]=info
    write(OUT/'provenance/native-meta'/(stem+'.json'),meta)

samples=[]
for step in anchors:
    control=controls[step];t=control['timestamp'];ttc=tc-t
    sensor=sensors[t];frame=sensor['camera_frames']['CAM_FRONT']
    sample_id='route84-step%06d'%step;directory=OUT/'samples'/sample_id
    inputs=dict(schema='native-camera-factual-risk-input-v1',sample_id=sample_id,
        incident_group_id=group_id,anchor_sim_s=t,anchor_video_s=step/20,
        policy_step=step,world_frame=frame,cameras=image_info[step],
        ego=dict(native_speed_mps=control['native_pid']['speed'],native_metrics=control['metrics']),
        proposed_control={k:control[k] for k in ['steer','throttle','brake']},
        policy_output=dict(selected_trajectory_native=control['native_pid']['plan'],
            coordinate_convention='unmodified native ORION output; see preserved source',
            point_timestamps_s=None,point_timebase_note='Not asserted without training-target timebase verification'),
        native_navigation={k:control['native_pid'][k] for k in ['command','target','command_near_xy','local_command_xy ']},
        past_camera_snapshots=[dict(policy_step=p,sim_s=controls[p]['timestamp'],cameras=image_info[p]) for p in [step-20,step-10]],
        past_state_and_controls=[dict(sim_s=controls[p]['timestamp'],policy_step=p,
            speed_mps=controls[p]['native_pid']['speed'],metrics=controls[p]['metrics'],
            control={k:controls[p][k] for k in ['steer','throttle','brake']}) for p in range(step-20,step)],
        history_note='One second of state history; only2Hz native image history exists. This does not reconstruct the exact20Hz ORION memory bank.')
    assert all(x['sim_s']<t for x in inputs['past_camera_snapshots']+inputs['past_state_and_controls'])
    assert 0<ttc<=HORIZON+.0001 and t<tc
    target=dict(sample_id=sample_id,incident_id=incident_id,
        factual_collision_within_3s=True,time_to_recorded_contact_s=ttc,
        outcome_actor_id=3731,outcome_actor_type='vehicle.ford.mustang',
        impact_sim_s=tc,timestamp_uncertainty_s=.05,
        planned_trajectory_unsafe=None,
        plan_execution_alignment_review='pending; later replanning prevents automatic unsafe-plan attribution',
        label_review='pending',loss_mask=False,training_ready=False)
    observation=visibility.get(frame,{})
    target_obs=next((a for a in observation.get('targets',[]) if a['rank_from_rear']==rank),None)
    quality=dict(sample_id=sample_id,all_six_native_images_present=True,image_rate_hz=2,
        policy_telemetry_rate_hz=20,collision_timing_boundary_uncertain=ttc<=.05+1e-6,
        dark_recording=True,rgb_hazard_visibility_review='pending',
        privileged_geometric_observer=target_obs,
        privileged_observer_is_model_input=False,
        flags=['one_incident_correlated_samples','night_recording','rear_quarter_contact',
               'human_visibility_review_pending','planned_trajectory_attribution_pending'])
    write(directory/'inputs.json',inputs);write(directory/'targets.json',target);write(directory/'quality.json',quality)
    samples.append(dict(id=sample_id,policy_step=step,anchor_sim_s=t,anchor_video_s=step/20,
        time_to_recorded_contact_s=ttc,inputs=str((directory/'inputs.json').relative_to(OUT)),
        targets=str((directory/'targets.json').relative_to(OUT)),quality=str((directory/'quality.json').relative_to(OUT)),
        loss_mask=False,training_ready=False))
with (OUT/'sample-index.jsonl').open('w') as f:
    for row in samples:f.write(json.dumps(row)+'\n')

provenance=OUT/'provenance';provenance.mkdir(exist_ok=True)
for source in [RUN/'case.json',RUN/'command.json',RUN/'agent_fp16.py',RUN/'simulation_results.json',
               ROOT/'Orion/team_code/orion_b2d_agent.py',ROOT/'Orion/team_code/pid_controller.py']:
    assert source.exists();shutil.copy2(str(source),str(provenance/source.name))
write(provenance/'staging.json',staged)
with (provenance/'past-context-through-contact-audit.jsonl').open('w') as f:
    context_t0=controls[min(context_steps)]['timestamp']
    for row in rows:
        keep=row.get('step') is not None and min(context_steps)<=row['step']<=impact_step
        keep=keep or row.get('event')=='sensors_received' and context_t0<=row['timestamp']<=tc
        if keep:f.write(json.dumps(row)+'\n')
manifest=dict(schema='review-only-native-collision-candidates-v1',incident=incident,
    sample_count=len(samples),current_anchor_camera_images=len(samples)*6,
    unique_native_camera_images=len(context_steps)*6,past_only_extra_images=(len(context_steps)-len(samples))*6,
    camera_resolution=[1600,900],native_camera_rate_hz=2,telemetry_rate_hz=20,
    no_20hz_native_image_interpolation=True,no_mosaic_or_brightened_input_images=True,
    samples_pending_review=6,approved_training_labels=0,loss_enabled_samples=0,
    training_ready=False,contains_future_outcome_targets=True,
    future_targets_and_privileged_quality_separate_from_inputs=True,
    source_run=str(RUN),model_unchanged=True,collection_seed=1,
    grouping='All anchors/history/variants from this incident/location remain grouped; no split assigned.')
write(OUT/'manifest.json',manifest)
(OUT/'README.md').write_text('''# Route84 native pre-impact review candidates

Six native-camera anchors from ONE recorded collision: staged FordMustang3731,
sim35.10s / video35.05s. Current image sets are32.55,33.05,33.55,34.05,34.55,
35.05simulationseconds. Each input has six original1600x900RGBPNGviews, current
ego state/controls/navigation and the unmodified ORION predicted trajectory.
One second of past-only state and2Hz image context is referenced.48unique PNGs:
36anchor views and12extra history views. Source/copy SHA256verified.

Original native images were saved every10policy steps, not at20Hz. The60nominal
20Hz pre-impact anchors do not provide60native image sets. No enlargement,
interpolation, brightening or review-mosaic input substitution was performed.
Exact20Hz visual memory cannot be reconstructed from these sparse saved PNGs.

Open sample-index.jsonl for rows; samples/*/inputs.json is the past-only feature
record. targets.json contains future outcome/TTC, and quality.json contains
privileged observer data. Neither targets, quality nor provenance is model
input. Trajectory point times are intentionally unspecified until verified.
Eventual executed collision is a factual outcome; it does not automatically
prove every previously predicted plan unsafe because ORION replans.

All loss masks remain FALSE and review is pending. This dark/rear-quarter case
needs RGB visibility/avoidability review. The last anchor is only50ms before
inferred impact and is flagged for one-tick timing uncertainty. No images at
or after the inferred impact are feature inputs. This is a review package,
not an approved training dataset. One collision remains one independent
incident regardless of its overlapping frame anchors; no split was assigned.

Raw evidence remains untouched. No new driving run, model change, training,
automatic label approval or deletion occurred. Native sources/calibration,
recording recipe, contact evidence and trimmed audit preserved for tracing.
''')

# Checksums cover all content except the checksum listing itself.
checksums={str(p.relative_to(OUT)):digest(p) for p in OUT.rglob('*') if p.is_file()}
write(OUT/'checksums.json',checksums)
assert len(list((OUT/'images').glob('*/*.png')))==48
assert all(not json.loads((OUT/s['targets']).read_text())['loss_mask'] for s in samples)
archive=OUT.with_suffix('.tar.gz')
with tarfile.open(str(archive),'w:gz') as tar:tar.add(str(OUT),arcname=OUT.name)
with tarfile.open(str(archive),'r:gz') as tar:
    for relative,expected in checksums.items():
        f=tar.extractfile(OUT.name+'/'+relative);assert f is not None
        assert hashlib.sha256(f.read()).hexdigest()==expected
receipt=dict(package=str(OUT),archive=str(archive),archive_bytes=archive.stat().st_size,
    archive_sha256=digest(archive),sample_count=6,independent_incidents=1,
    unique_native_pngs=48,current_anchor_views=36,past_only_extra_views=12,
    image_resolution=[1600,900],anchor_sim_times_s=[s['anchor_sim_s'] for s in samples],
    ttc_s=[s['time_to_recorded_contact_s'] for s in samples],
    timing_boundary_review_samples=sum(json.loads((OUT/s['quality']).read_text())['collision_timing_boundary_uncertain'] for s in samples),
    approved_training_labels=0,loss_enabled_samples=0,source_and_archive_checksum_checks_passed=True)
write(OUT.parent/(OUT.name+'-receipt.json'),receipt)
print(json.dumps(receipt,indent=2))
