"""Offline six-camera review overlay; never runs in the driving policy."""
import json
from pathlib import Path
import sys
import cv2

run = Path(sys.argv[1])
audit = run / 'audit'
rows = [json.loads(line) for line in (audit / 'visibility.jsonl').open()]
frames = {r['frame']: r for r in rows if r['event'] == 'visibility'}
received = [json.loads(line) for line in (audit / 'policy.jsonl').open()
            if '"event": "sensors_received"' in line]
source = cv2.VideoCapture(str(audit / 'surround.mp4'))
output = audit / 'surround-visibility-review.mp4'
writer = cv2.VideoWriter(str(output), cv2.VideoWriter_fourcc(*'mp4v'), 20, (1440, 600))
assert writer.isOpened()
count = 0
try:
    while True:
        ok, image = source.read()
        if not ok:
            break
        record = received[count]
        row = frames.get(record['camera_frames']['CAM_BACK_LEFT'])
        text = 't=%.2fs | rear-left exposure: clear>=50%% surface; partial>=20%%' % record['timestamp']
        if row:
            for target in row['targets']:
                if 'bbox' not in target or not target.get('actor_id'):
                    continue
                x0, y0, x1, y1 = target['bbox']
                x0, x1 = [int(480 + x * 1.5) for x in (x0, x1)]
                y0, y1 = [int(270 + y * 1.5) for y in (y0, y1)]
                color = (0, 255, 0) if target['visible'] else (0, 180, 255)
                cv2.rectangle(image, (x0, y0), (x1, y1), color, 1)
                cv2.putText(image, '#%d' % target['rank_from_rear'], (x0, max(290, y0-4)),
                            cv2.FONT_HERSHEY_SIMPLEX, .45, color, 1)
            primary = next((t for t in row['targets'] if t['rank_from_rear'] == 3), None)
            if primary:
                text += ' | #3 clear %.2fs / partial %.2fs' % (
                    primary['continuous_seconds'], primary.get('partial_continuous_seconds', 0))
            if row['first_overlap_time'] is not None:
                text += ' | first lane overlap %.2fs' % row['first_overlap_time']
        canvas = cv2.copyMakeBorder(image, 0, 60, 0, 0, cv2.BORDER_CONSTANT)
        cv2.putText(canvas, text, (10, 565), cv2.FONT_HERSHEY_SIMPLEX, .47, (255,255,255), 1)
        cv2.putText(canvas, 'Boxes are passive audit overlays. Partial visibility is not clear exposure or label approval.',
                    (10, 588), cv2.FONT_HERSHEY_SIMPLEX, .45, (220,220,220), 1)
        writer.write(canvas)
        count += 1
finally:
    source.release()
    writer.release()
assert count == len(received), (count, len(received))
print(json.dumps({'file': str(output), 'frames': count, 'fps': 20}))
