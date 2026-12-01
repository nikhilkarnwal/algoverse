# Collision-risk prediction temporal requirements

Verified2026-11-22 from installed source oncurrentEC2DNS ec2-18-227-79-168.us-east-2.compute.amazonaws.com. No model/data/training configuration changed by this inspection.

Existing SafePlan pilot contract (projectdocs/dataset_spec.md): observed-rollout collision/red-light risk in(t,t+H],H=3.0simulationseconds; baselinecurrentframeonly(history0s); proposedcandidate stride0.2s. Numerical defaults are pilot settings, not a final research protocol. Optional history must endatt; no futurepadding. Eventlabels/privilegedstate excludedfromfeatures.

Recommended ORION native-frame extension (proposal, not a previously mandated architecture): retain3s risk horizon; use1s camera/state history. At available2Hz native image rate, one sample has snapshots t−1.0,t−0.5,t; eachsnapshot six synchronized cameras=18image references perdecision. Six extracted anchors share48unique PNGs because contexts overlap. State/control telemetry remains20Hz. Older baselinecurrent-only remains a possible ablation;1s is optional extension already packaged forreview, not a requirement of native ORION inference.

Native ORION trajectory nominaltimebase verified: orion_stage3_agent.py19–20 sets past_frames2/future_frames6; mmcv/datasets/b2d_orion_dataset.py45 sets sample_interval5; get_data_info timestamp=frame_idx/10 at212; get_ego_trajs409–438 samples index offsets by5. Thus intendedtraining trajectory positions at0.5,1,1.5,2,2.5,3seconds, andtwo pastmotion intervals span1second. This is the native dataset timebase, not a claim that inference supplies onlythree camera frames. ORION's live temporal memory is separate and unchanged; memory_len600 parameters are query-memory sizes, not600camera frames.

Route84 packagev1 intentionallyleftpoint timestampsnull untilthissourcecheck. This note suppliesverifiednative nominaltimebase, without silently modifying the checksum-verified package. No hidden-state/history reconstruction fromsparsePNGframes is claimed. The20Hz live input memory bank cannot be recreated exactly usingonly2Hzsavedimages.

Requirements at anchor t: use only current/pastimages, observedego speed/motion andbasepolicy proposedtrajectory/control; targets usefutureevent/TTC only. Preserve actualimage/sensorframealignment andcausal cutoff. Preferall6views forrear/sidehazards. Keep allsamples fromoneincident/location grouped. Currentextracted6anchors are reviewcandidates,1incident,alllossmasksfalse; no trainingauthorized/performed.
