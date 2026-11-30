"""Render resumable animated-still shots, compose and save the editorial review cuts."""
import argparse
import json
from pathlib import Path
import os
import subprocess
import time

ROOT = Path(os.environ["AMAZON_WORK_DIR"]).expanduser().resolve()
ASSETS = ROOT/'generated_assets'
CLIPS = ROOT/'scene_clips'
LOG = ROOT/'generation_logs'
FRAMES = 30

def ffmpeg(*args):
    subprocess.run(['ffmpeg','-hide_banner','-nostdin','-loglevel','error','-y','-filter_threads','2',
                    '-filter_complex_threads','2',*map(str,args)],cwd=ROOT,check=True)

def ass_time(sec):
    n = round(sec*100)
    return f'{n//360000}:{n//6000%60:02}:{n//100%60:02}.{n%100:02}'

def make_titles(path, pilot, shots):
    data = '''[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Main,Liberation Serif,158,&H00F7FAFF,&H00FFFFFF,&H99000000,&H66000000,0,0,0,0,100,100,9,0,1,1.9,2.8,8,80,80,60,1
Style: Strap,Open Sans,34,&H00E5F1FC,&H00FFFFFF,&H80000000,&H90000000,1,0,0,0,100,100,10,0,1,1.4,2,8,80,80,60,1
Style: Corner,Open Sans,25,&H00FFFFFF,&H00FFFFFF,&H87000000,&H87000000,1,0,0,0,100,100,2,0,1,1.4,1.3,7,60,60,50,1
Style: Chapter,Liberation Serif,68,&H00F7FAFF,&H00FFFFFF,&H77000000,&H88000000,0,0,0,0,100,100,2,0,1,2,2.2,8,80,80,60,1
Style: End,Liberation Serif,56,&H00F7FAFF,&H00FFFFFF,&H88000000,&H88000000,0,0,0,0,100,100,1.5,0,1,2,2.2,8,80,80,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
'''
    def dialog(a,b,style,where,string,fade_in=600,fade_out=480):
        x,y = where
        return (f'Dialogue: 0,{ass_time(a)},{ass_time(b)},{style},,0,0,0,,'
                + r'{\pos(' + f'{x},{y}' + r')\fad(' + f'{fade_in},{fade_out}' + ')}' + string + '\n')
    data += dialog(.45,6.65,'Main',(960,335),'AMAZON',1100,540)
    data += dialog(1.06,6.65,'Strap',(960,520),'THE LIVING HEART OF EARTH',820,540)
    data += dialog(.25,30 if pilot else 600,'Corner',(60,46),'AI VISUALIZATION  /  '+('PRODUCTION SAMPLE' if pilot else 'ANIMATIC'),500,500)
    if not pilot:
        for shot in shots[9::9]:
            start = shot['start_seconds']
            data += dialog(start+.5,start+4.7,'Chapter',(960,150),shot['chapter_title'])
        for start,label in [(74,'Amazon river dolphin  /  Inia geoffrensis'),(82,'Giant river otter  /  Pteronura brasiliensis'),
                            (120,'Spider monkey  /  Ateles'),(180,'Jaguar  /  Panthera onca'),(222,'Spectacled caiman  /  Caiman crocodilus')]:
            data += dialog(start+1,start+5,'Corner',(60,94),label)
        data += dialog(595,600,'End',(960,360),'Every living thing is connected.',660,700)
        data += dialog(595.55,600,'End',(960,470),'Protect the Amazon. Protect our shared future.',660,700)
    path.write_text(data)

def render_shot(shot, i, rows, cols, dry=False):
    sheet = ROOT/shot['asset_path']
    image_path = ASSETS/'visual_frames'/f"{shot['scene_id']}.png"
    image_path.parent.mkdir(exist_ok=True)
    k = shot['asset_panel']
    col,row = k % cols,k // cols
    vw = f'floor(iw/{cols})-6'
    vh = f'floor(ih/{rows})-6'
    crop = f'crop={vw}:{vh}:floor(iw/{cols})*{col}+3:floor(ih/{rows})*{row}+3'
    if not image_path.exists():
        ffmpeg('-i',sheet, '-vf',crop, '-frames:v','1','-threads','1',image_path)
    clip = CLIPS/f"{shot['scene_id']}.mp4"
    if not clip.exists() and not dry:
        duration = shot['duration_seconds']
        n = duration*FRAMES
        smooth = f'(0.5-0.5*cos(PI*on/{n-1}))'
        z = f'1.035+0.125*{smooth}' if i%4!=3 else f'1.16-0.125*{smooth}'
        x = f'(iw-iw/zoom)*({[.46,.20,.55,.72][i%4]}+{[.10,.56,-.08,-.40][i%4]}*{smooth})'
        y = f'(ih-ih/zoom)*({[.54,.54,.48,.46][i%4]}+{[.02,-.09,.06,.08][i%4]}*{smooth})'
        filt = (
            "crop='min(iw,ih*16/9)':'min(ih,iw*9/16)',scale=2560:1440:flags=lanczos,setsar=1,"
            f"zoompan=z='{z}':x='{x}':y='{y}':d={n}:s=1920x1080:fps=30,format=yuv420p"
        )
        tmp = clip.with_suffix('.part.mp4')
        started = time.monotonic()
        ffmpeg('-i',image_path,'-vf',filt,'-frames:v',n,'-c:v','libx264','-preset','ultrafast','-crf','19',
               '-g','60','-bf','0','-threads','3','-pix_fmt','yuv420p','-an',tmp)
        tmp.replace(clip)
        print(f'{shot["scene_id"]} : {n} frames rendered in {time.monotonic()-started:.2f}s',flush=True)
    return clip

def concatenate(paths, prefix):
    ffconcat = ASSETS/f'{prefix}.ffconcat'
    control = 'ffconcat version 1.0\n'+''.join(f"file '../scene_clips/{x.name}'\n" for x in paths)
    visual = ASSETS/f'{prefix}-picture.mp4'
    if visual.is_file() and ffconcat.is_file() and ffconcat.read_text()==control and all(
        p.stat().st_mtime_ns <= visual.stat().st_mtime_ns for p in paths
    ):
        return visual
    ffconcat.write_text(control)
    tmp = visual.with_suffix('.part.mp4')
    ffmpeg('-f','concat','-safe','0','-i',ffconcat,'-c','copy',tmp)
    tmp.replace(visual)
    return visual

def assemble(pilot, shots, picture, audio, subs):
    output = ROOT/('amazon_documentary_preview.mp4' if pilot else 'amazon_documentary_animatic.mp4')
    tmp = output.with_suffix('.part.mp4')
    prefix = 'pilot' if pilot else 'animatic'
    titles = ASSETS/f'{prefix}-titles.ass'
    make_titles(titles,pilot,shots)
    styling = 'FontName=Open Sans,FontSize=15,Outline=1.1,Shadow=0.65,MarginV=19'
    filtered = f"ass='{titles.relative_to(ROOT)}',subtitles='{subs.relative_to(ROOT)}':force_style='{styling}'"
    if not pilot:
        filtered = f'fade=t=out:st=597:d=4.5:color=0x101416,{filtered}'
    ffmpeg('-progress',LOG/f'{prefix}-encoder-progress.log','-stats_period','4',
           '-i',picture,'-i',audio,'-map','0:v:0','-map','1:a:0','-vf',filtered,
           '-t',30 if pilot else 600,'-c:v','libx264','-preset','veryfast' if not pilot else 'ultrafast','-crf','20' if not pilot else '19','-threads','4','-g','90',
           '-pix_fmt','yuv420p','-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709',
           '-c:a','aac','-b:a','256k','-ar','48000','-ac','2','-movflags','+faststart',
           '-metadata','title=AMAZON — The Living Heart of Earth',
           '-metadata','comment=AI stills with editorial camera motion. No wildlife footage.',tmp)
    tmp.replace(output)

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--pilot',action='store_true')
    p.add_argument('--frames-only',action='store_true')
    p.add_argument('--prepare',action='store_true')
    args = p.parse_args()
    if args.prepare:
        chapters = (ASSETS/'editorial_source.txt').read_text().strip().split('\n\n')
        durations = [7, 7, 8, 8, 6, 6, 6, 6, 6]
        summary = {}
        for c, _ in enumerate(chapters):
            for k, duration in enumerate(durations):
                scene = f'C{c+1:02}-S{k+1:02}'
                asset, grid = (('dawn-contact-sheet.png', [2,2]) if c == 0 and k < 4
                               else (f'chapter-{c+1:02}-contact-sheet.png', [3,3]))
                if not (ASSETS/asset).is_file():
                    continue
                clip = render_shot({'scene_id':scene,'asset_path':f'generated_assets/{asset}',
                    'asset_panel':k,'duration_seconds':duration},c*9+k,*grid,dry=args.frames_only)
                summary[scene] = {'asset_path': f'generated_assets/{asset}', 'asset_panel': k,
                                  'asset_grid': grid, 'scene_clip': f'scene_clips/{clip.name}'}
                checkpoint = ASSETS/'visual-checkpoint.json'
                temp = checkpoint.with_suffix('.tmp')
                temp.write_text(json.dumps(summary,indent=2)+'\n')
                temp.replace(checkpoint)
        print(f'{len(summary)}/90 visual assets checkpointed', flush=True)
        return
    if args.pilot:
        shots=[{'scene_id':f'C01-S{k+1:02}','asset_path':'generated_assets/dawn-contact-sheet.png',
                'asset_panel':k,'asset_grid':[2,2],'duration_seconds':duration}
               for k,duration in enumerate([7,7,8,8])]
        prefix='pilot'
        audio,subs=ASSETS/'pilot-final_audio_mix.wav',ASSETS/'pilot.srt'
    else:
        shots=json.loads((ROOT/'storyboard.json').read_text())['shots']
        if len(shots) != 90 or not all(s['asset_path'] for s in shots):
            raise ValueError('A review cut needs all 90 storyboard assets')
        prefix='animatic'
        audio,subs=ROOT/'final_audio_mix.wav',ROOT/'amazon_documentary.srt'
    clip_files = [render_shot(shot,i,*shot['asset_grid'],dry=args.frames_only) for i,shot in enumerate(shots)]
    if not args.frames_only:
        assemble(args.pilot,shots,concatenate(clip_files,prefix),audio,subs)

if __name__=='__main__':
    main()
