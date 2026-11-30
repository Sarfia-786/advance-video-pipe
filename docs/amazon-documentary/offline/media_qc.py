"""Decode and verify the pilot and the 600-second offline review cut."""
import json
from pathlib import Path
import os
import re
import subprocess

ROOT = Path(os.environ["AMAZON_WORK_DIR"]).expanduser().resolve()
LOG = ROOT/'generation_logs'

def invoke(*args, **kwargs):
    return subprocess.run([str(a) for a in args], cwd=ROOT, check=True, **kwargs)

def file_info(path, fields=None):
    args = ['ffprobe','-v','error','-show_format','-show_streams','-of','json']
    if fields:
        args.extend(['-show_entries',fields])
    else:
        args.append('-count_frames')
    return json.loads(invoke(*args,path,capture_output=True,text=True).stdout)

def seconds_match(seconds,value):
    return abs(float(value)-seconds) <= 0.001

def media(path, seconds):
    probe = file_info(path)
    video, audio = probe['streams']
    assert video['codec_type']=='video' and video['codec_name']=='h264'
    assert (video['width'],video['height'],video['r_frame_rate'],video['sample_aspect_ratio'])==(1920,1080,'30/1','1:1')
    assert int(video['nb_read_frames'])==seconds*30
    assert audio['codec_type']=='audio' and audio['codec_name']=='aac' and audio['channels']==2 and audio['sample_rate']=='48000'
    assert all(seconds_match(seconds,s['duration']) for s in [video,audio,probe['format']])
    assert all(seconds_match(0,s['start_time']) for s in [video,audio])
    probe['format']['filename']=Path(path).name
    return probe

def detect(path, name):
    log = LOG/f'{name}-media-qc.log'
    with log.open('w') as f:
        invoke('ffmpeg','-nostdin','-hide_banner','-xerror','-threads','2','-filter_threads','2','-i',path,
               '-vf','scale=640:360,blackdetect=d=0.1:pix_th=0.1,freezedetect=n=-65dB:d=0.75',
               '-af','ebur128=peak=true,silencedetect=noise=-55dB:d=0.5','-f','null','-',stderr=f)
    text = log.read_text()
    loudness = float(re.findall(r'\n\s+I:\s+(-?[0-9.]+) LUFS',text)[-1])
    true_peak = float(re.findall(r'\n\s+Peak:\s+(-?[0-9.]+) dBFS',text)[-1])
    return {'integrated_lufs':loudness, 'decoded_true_peak_dbtp':true_peak,
            'black_intervals':re.findall(r'black_start:.*',text),'freeze_intervals':re.findall(r'freeze_start:.*',text),
            'silence_intervals':re.findall(r'silence_start:.*',text)}

def contact_sheet(path):
    folder = LOG/'chapter_frames'
    folder.mkdir(exist_ok=True)
    frames = []
    for i in range(10):
        # Representative subjects: macaws, dolphin, toucan, jaguar, frog, waterfall,
        # owl, river town, clearing, and sunset with the final typography.
        second = [25.5,77,146,204,267,340,398,445,483,597][i]
        still = folder/f'{i+1:02}-chapter-{second}s.png'
        invoke('ffmpeg','-nostdin','-v','error','-y','-ss',second,'-i',path,
               '-frames:v','1','-vf','scale=480:270','-threads','1',still)
        frames.append(still)
    args = [x for f in frames for x in ('-i',f)]
    xy = ''.join(f'{(i%2)*480}_{(i//2)*270}|' for i in range(10)).rstrip('|')
    invoke('ffmpeg','-nostdin','-v','error','-y',*args,'-filter_complex_threads','2',
           '-filter_complex',f'xstack=inputs=10:layout={xy}','-frames:v','1','-threads','1',LOG/'film-visual-review.png')

def validate_subs(path):
    text = (ROOT/path).read_text()
    payload = json.loads((ROOT/'generated_assets/documentary-cues.json').read_text())
    assert len(text.strip().split('\n\n')) == len(payload['cues'])
    for i, cue in enumerate(payload['cues']):
        assert 0 <=cue['startMs'] < cue['endMs'] <=600000
        assert len(cue['text'].splitlines())<=2
        if i:
            assert payload['cues'][i-1]['endMs'] <= cue['startMs']
    return {'cues':len(payload['cues']),'first_start_ms':payload['cues'][0]['startMs'],'last_end_ms':payload['cues'][-1]['endMs']}

def main():
    pilot='amazon_documentary_preview.mp4'
    full='amazon_documentary_animatic.mp4'
    result={'preview':media(pilot,30), 'animatic':media(full,600)}
    for item in ['voiceover','background_music','environmental_audio','final_audio_mix']:
        sound=file_info(item+'.wav','stream=codec_name,sample_rate,channels,start_time,duration:format=duration,size')
        assert seconds_match(600,sound['format']['duration'])
        assert sound['streams'][0]['channels']==2 and sound['streams'][0]['sample_rate']=='48000'
        result[item]=sound
    for i in range(1,4):
        png=file_info(f'thumbnail_{i:02}.png','stream=codec_name,width,height')['streams'][0]
        assert (png['codec_name'],png['width'],png['height'])==('png',1280,720)
    result['animatic']['quality_checks']=detect(full,'animatic')
    result['caption_timing']=validate_subs('amazon_documentary.srt')
    (ROOT/'ffprobe_report.json').write_text(json.dumps(result,indent=2)+'\n')
    contact_sheet(full)

if __name__=='__main__':
    main()
