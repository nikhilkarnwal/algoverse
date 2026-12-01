"""Create a synchronized six-policy-camera review video from saved native PNGs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import cv2
import numpy as np

run = Path(sys.argv[1])
sources = list((run / 'native-recordings').iterdir())
assert len(sources) == 1
source = sources[0]
views = [('rgb_front_left', 'FRONT LEFT'), ('rgb_front', 'FRONT'),
         ('rgb_front_right', 'FRONT RIGHT'), ('rgb_back_left', 'REAR LEFT'),
         ('rgb_back', 'REAR'), ('rgb_back_right', 'REAR RIGHT')]
common = set.intersection(*[{p.name for p in (source / folder).glob('*.png')} for folder, _ in views])
# Exclude the newest snapshot so a running PNG writer cannot race this reader.
frames = sorted(common)[:-1]
assert frames
end_time = int(Path(frames[-1]).stem) * .5 + .05
stem = 'six-camera-preview-through-%.2fs' % end_time
review = run / 'review'
review.mkdir(exist_ok=True)
raw = review / (stem + '-mp4v.mp4')
out = review / (stem + '.mp4')
assert not raw.exists() and not out.exists()
writer = cv2.VideoWriter(str(raw), cv2.VideoWriter_fourcc(*'mp4v'), 2, (1920, 720))
assert writer.isOpened()
try:
    for name in frames:
        tiles = []
        sim_time = int(Path(name).stem) * .5 + .05
        for folder, label in views:
            image = cv2.imread(str(source / folder / name))
            assert image is not None, str(source / folder / name)
            tile = cv2.resize(image, (640, 360))
            cv2.rectangle(tile, (0, 0), (640, 34), (0, 0, 0), -1)
            cv2.putText(tile, '%s | t=%.2fs' % (label, sim_time), (12, 24),
                        cv2.FONT_HERSHEY_SIMPLEX, .65, (255, 255, 255), 1, cv2.LINE_AA)
            tiles.append(tile)
        writer.write(np.concatenate([np.concatenate(tiles[:3], axis=1),
                                     np.concatenate(tiles[3:], axis=1)], axis=0))
finally:
    writer.release()
subprocess.run(['ffmpeg', '-v', 'error', '-n', '-i', str(raw), '-c:v', 'libx264',
                '-preset', 'fast', '-crf', '20', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(out)], check=True)
capture = cv2.VideoCapture(str(out))
assert capture.isOpened()
count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
fps = capture.get(cv2.CAP_PROP_FPS)
ok, first = capture.read()
assert ok and count == len(frames) and fps == 2
capture.release()
digest = hashlib.sha256()
with out.open('rb') as f:
    for block in iter(lambda: f.read(8 * 1024**2), b''):
        digest.update(block)
result = {'path': str(out), 'sha256': digest.hexdigest(), 'frames': count, 'fps': fps,
          'duration_seconds': count / fps, 'last_sim_time': end_time,
          'layout': [label for _, label in views], 'source': 'native full-resolution PNGs at 2Hz',
          'includes': 'six policy cameras; observer BEV is excluded',
          'partial_run_preview': not (run / 'finished.json').exists()}
(review / (stem + '.json')).write_text(json.dumps(result, indent=2) + '\n')
print(json.dumps(result), flush=True)
