"""Prepare one isolated official route and explicit compatibility patches, no launch."""
import hashlib
import json
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

root = Path('/home/ubuntu/orion-runtime')
source = root / 'Orion'
run = root / 'runs/route2273-seed1-v1'
run.mkdir(parents=True, exist_ok=False)
(root / 'Bench2DriveZoo').symlink_to(source, target_is_directory=True)
(source / 'ckpts').mkdir(exist_ok=True)
(source / 'ckpts/pretrain_qformer').symlink_to(root / 'models/pretrain_qformer', target_is_directory=True)
checkpoint_loader = source / 'mmcv/utils/checkpoint.py'
text = checkpoint_loader.read_text()
old = 'checkpoint = torch.load(filename, map_location=map_location)'
assert text.count(old) == 1
checkpoint_loader.write_text(text.replace(old, old[:-1] + ', mmap=True)'))
config = run / 'agent_fp16.py'
config.write_text("_base_ = ['/home/ubuntu/orion-runtime/Orion/adzoo/orion/configs/orion_stage3_agent.py']\n"
                  "model = dict(fp16_infer=True, fp16_eval=False, fp32_infer=False)\n")
routes_path = root / 'Bench2Drive/leaderboard/data/bench2drive220.xml'
tree = ET.parse(str(routes_path))
matches = [r for r in tree.getroot().findall('route') if r.get('id') == '2273']
assert len(matches) == 1 and matches[0].get('town') == 'Town12'
assert any(s.get('type') == 'MergerIntoSlowTraffic' for s in matches[0].find('scenarios'))
single = ET.Element('routes')
single.append(matches[0])
ET.ElementTree(single).write(str(run / 'route2273.xml'), encoding='utf-8', xml_declaration=True)
subprocess.run(['git', '-C', str(source), 'diff'], stdout=(run / 'orion-compatibility.diff').open('w'), check=True)
(run / 'preparation.json').write_text(json.dumps({
    'route': 2273, 'town': 'Town12', 'seed': 1, 'attempts': 1,
    'orion_revision': subprocess.check_output(['git', '-C', str(source), 'rev-parse', 'HEAD'], text=True).strip(),
    'evaluator_revision': subprocess.check_output(['git', '-C', str(root / 'Bench2Drive'), 'rev-parse', 'HEAD'], text=True).strip(),
    'source_route_xml_sha256': hashlib.sha256(routes_path.read_bytes()).hexdigest(),
    'episode_route_sha256': hashlib.sha256((run / 'route2273.xml').read_bytes()).hexdigest(),
    'compatibility_changes': ['Memory-map checkpoint CPU storages; identical tensors',
                              'Native closed-loop FP16 flags, retain official input pipeline',
                              'FlashAttention2.7.0.post2 as documented in current source, requirements pin is inconsistent',
                              'Passive subclass saves policy inputs, trajectory, controls and camera videos'],
    'safeplan': False, 'training': False, 'labels': False,
    'launch_status': 'not_started',
}, indent=2) + '\n')
print(run)
