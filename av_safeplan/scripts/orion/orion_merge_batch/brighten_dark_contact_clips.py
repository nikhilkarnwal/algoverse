"""Display-only night review copies; original policy footage stays intact."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import subprocess
from PIL import Image, ImageDraw, ImageFont

report=Path('/Users/nikarn/Documents/Nikhil-AI Scientist/artifacts/bench2drive/orion-qualified-merge-batch/retry3-monitor/final')
path=report/'six-video-local-receipts.json';rows=json.loads(path.read_text())
font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',17)

def render(row):
    row['display_clip']=row['clip'];row['review_display_gamma']=1.
    if row['case'] not in ['train84','train78']:return row
    source=Path(row['clip']);out=source.with_name(source.stem+'-brightened.mp4')
    caption=source.with_name(source.stem+'-brightened-caption.png')
    image=Image.new('RGB',(1440,60),'black');draw=ImageDraw.Draw(image)
    draw.text((10,7),'%s | %s #%d | full-video contact %.2fs | HALF SPEED'%(row['display_label'],row['car'],row['contacts'][0]['actor_id'],row['contacts'][0]['video_timestamp']),font=font,fill='white')
    draw.text((10,33),'BRIGHTENED REVIEW (gamma2.0) | recorded brightness in full video | contact at10s here',font=font,fill='yellow')
    image.save(caption)
    if not out.exists():
        subprocess.run(['/opt/homebrew/bin/ffmpeg','-hide_banner','-v','error','-n',
            '-i',str(source),'-loop','1','-framerate','20','-i',str(caption),
            '-filter_complex','[0:v]eq=gamma=2.0[base];[base][1:v]overlay=0:main_h-overlay_h:shortest=1[out]',
            '-map','[out]','-c:v','libx264','-threads','2','-preset','fast','-crf','18',
            '-pix_fmt','yuv420p','-movflags','+faststart',str(out)],check=True)
    subprocess.run(['/opt/homebrew/bin/ffmpeg','-hide_banner','-v','error','-i',str(out),'-f','null','-'],check=True)
    row.update(display_clip=str(out),review_display_gamma=2.,display_clip_sha256=hashlib.sha256(out.read_bytes()).hexdigest())
    return row

with ThreadPoolExecutor(max_workers=2) as pool:rows=list(pool.map(render,rows))
for row in rows:
    probe=json.loads(subprocess.check_output(['/opt/homebrew/bin/ffprobe','-v','error','-show_entries','stream=nb_frames,codec_name:format=duration','-of','json',row['display_clip']],text=True))
    assert 19.8<float(probe['format']['duration'])<20.2
    row['display_clip_duration_s']=float(probe['format']['duration'])
path.write_text(json.dumps(rows,indent=2)+'\n')
Path(rows[0]['full_video']).parent.joinpath('review-index.json').write_text(json.dumps(rows,indent=2)+'\n')
print('Six review clips verified; two display-only brightness copies included.')
