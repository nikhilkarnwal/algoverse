"""Copy six requested videos only, verify hashes and make offline review clips."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import subprocess
from PIL import Image, ImageDraw, ImageFont

project=Path('/Users/nikarn/Documents/Nikhil-AI Scientist')
report=project/'artifacts/bench2drive/orion-qualified-merge-batch/retry3-monitor/final'
out=Path('/Users/nikarn/Downloads/algoverse_data/av-safeplan-dataset-campaign/archives/orion-six-staged-collisions-review')
out.mkdir(parents=True,exist_ok=True)
meta=json.loads((report/'six-staged-contact-video-review.json').read_text())
labels={
    'train84':('01-route84','Route84','Ford Mustang'),
    'train78':('02-route78','Route78','Ford Mustang'),
    'prior-run02':('03-parent49-run2','Parent49 Run2','Audi TT'),
    'prior-run03':('04-parent46-run3','Parent46 Run3','Mini Cooper S 2021'),
    'prior-run04':('05-route23771','Route23771','Nissan Patrol 2021'),
    'prior-route23659':('06-route23659','Route23659','Audi TT')}
ffmpeg='/opt/homebrew/bin/ffmpeg';ffprobe='/opt/homebrew/bin/ffprobe'
scp=['scp','-i','/Users/nikarn/Downloads/ml-dev-key.pem','-o','BatchMode=yes',
     '-o','StrictHostKeyChecking=yes','-o','HostKeyAlias=ec2-3-148-223-181.us-east-2.compute.amazonaws.com']
host='ubuntu@ec2-3-133-159-35.us-east-2.compute.amazonaws.com:'

def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def work(item):
    prefix,label,car=labels[item['case']];source=out/(prefix+'-source.mp4')
    full=out/(prefix+'-six-camera.mp4');clip=out/(prefix+'-contact-half-speed.mp4')
    hit=item['contacts'][0];impact=hit['video_timestamp'];start=max(0.,impact-5.)
    if not source.exists():
        partial=source.with_suffix('.part.mp4')
        print('Downloading',label,item['source_bytes'],'bytes',flush=True)
        subprocess.run(scp+[host+item['source'],str(partial)],check=True)
        assert digest(partial)==item['source_sha256'],label+' source checksum mismatch'
        partial.rename(source)
    else:assert digest(source)==item['source_sha256'],label+' existing source checksum mismatch'
    print('Verified remote/local SHA256',label,flush=True)
    if not full.exists():
        subprocess.run([ffmpeg,'-hide_banner','-loglevel','error','-n','-i',str(source),
            '-c:v','libx264','-threads','2','-preset','fast','-crf','18','-pix_fmt','yuv420p',
            '-movflags','+faststart',str(full)],check=True)
    caption=out/(prefix+'-caption.png')
    marker_time=(impact-start)*2
    image=Image.new('RGB',(1440,60),'black');draw=ImageDraw.Draw(image)
    font=ImageFont.truetype('/System/Library/Fonts/Menlo.ttc',17)
    draw.text((10,7),'%s | %s #%d | contact %.2fs in full video | HALF SPEED'%(label,car,hit['actor_id'],impact),font=font,fill='white')
    draw.text((10,33),'Original %.2f-%.2fs | contact at %.2fs in this clip'%(start,start+10,marker_time),font=font,fill='white')
    image.save(caption)
    filters="[0:v]setpts=2*(PTS-STARTPTS),pad=iw:ih+60:0:0:black[base];[base][1:v]overlay=0:main_h-overlay_h:shortest=1,drawbox=x=0:y=ih-60:w=iw:h=60:color=yellow@0.2:t=fill:enable='between(t,%.3f,%.3f)'[out]"%(marker_time-.1,marker_time+.3)
    if clip.exists() and clip.stat().st_size<1000:
        clip.unlink()  # Only an incomplete local derived render, never raw evidence.
    if not clip.exists():
        subprocess.run([ffmpeg,'-hide_banner','-loglevel','error','-n','-ss','%.2f'%start,
            '-t','10','-i',str(source),'-loop','1','-framerate','20','-i',str(caption),
            '-filter_complex',filters,'-map','[out]','-c:v','libx264','-threads','2',
            '-preset','fast','-crf','18','-r','20','-pix_fmt','yuv420p','-movflags','+faststart',str(clip)],check=True)
    probe=json.loads(subprocess.check_output([ffprobe,'-v','error','-show_entries',
        'stream=codec_name,width,height,nb_frames,r_frame_rate:format=duration','-of','json',str(full)],text=True))
    assert int(probe['streams'][0]['nb_frames'])==item['frames']
    for p in [full,clip]:subprocess.run([ffmpeg,'-hide_banner','-v','error','-i',str(p),'-f','null','-'],check=True)
    result=dict(item,display_label=label,car=car,local_source=str(source),full_video=str(full),
        clip=str(clip),full_sha256=digest(full),clip_sha256=digest(clip),all_frames_decode_passed=True,
        clip_original_start_s=start,clip_speed=.5,clip_contact_timestamp=marker_time)
    print('READY',label,'full impact',impact,'clip impact',marker_time,flush=True)
    return result

results=[]
with ThreadPoolExecutor(max_workers=3) as pool:
    for future in as_completed([pool.submit(work,item) for item in meta]):
        results.append(future.result())
        (report/'six-video-download-progress.json').write_text(json.dumps(results,indent=2)+'\n')
results.sort(key=lambda r:r['full_video'])
(report/'six-video-local-receipts.json').write_text(json.dumps(results,indent=2)+'\n')
(out/'review-index.json').write_text(json.dumps(results,indent=2)+'\n')
print('ALL_SIX_VIDEOS_READY',flush=True)
