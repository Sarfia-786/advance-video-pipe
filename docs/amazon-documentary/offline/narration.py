"""Render CPU narration, preserve each utterance, and export measured cue boundaries."""
import argparse
import json
import math
from pathlib import Path
import os
import re
import resource
import subprocess
import textwrap
import time

import numpy as np
from scipy.io.wavfile import read, write
from scipy.signal import resample_poly
import sherpa_onnx

ROOT = Path(os.environ["AMAZON_WORK_DIR"]).expanduser().resolve()
ASSETS = ROOT / 'generated_assets'
MODEL = Path(os.environ["KOKORO_MODEL_DIR"]).expanduser().resolve()
RATE = 48000
DURATIONS = [7, 7, 8, 8, 6, 6, 6, 6, 6]
NEGATIVE = ('Cartoon, anime, plastic-looking animals, artificial CGI, oversaturated colors, malformed anatomy, '
            'extra limbs, duplicated animals, incorrect species, morphing objects, flickering frames, unstable camera, '
            'distorted trees, unnatural water, blurry details, compression artifacts, random text, unintended logos')
STYLE = ('Ultra-photorealistic Amazon natural history cinema, authentic tropical biodiversity, accurate species and '
         'geography, detailed organic textures, restrained emerald palette, natural atmospheric depth, believable light')

def read_source():
    for block in (ASSETS / 'editorial_source.txt').read_text().strip().split('\n\n'):
        title, inner = block.split('\n', 1)
        prose, visuals = inner.split('\n@\n')
        title, emotion, music, environment = title[2:].split(' | ')
        yield title, emotion, music, environment, prose.replace('\n', ' ').strip(), visuals.splitlines()

def chunks(prose):
    for sentence in re.split(r'(?<=[.!?])\s+', prose):
        pending = ''
        clauses = re.split(r'(?<=[,;:])\s+|(?<=—)\s+', sentence)
        for clause in clauses:
            candidate = ' '.join(filter(None, (pending, clause)))
            if pending and len(candidate) > 81:
                yield pending, False
                pending = clause
            else:
                pending = candidate
        if pending:
            yield pending, True

def render_voice(prose_parts, index, tts, speaker, pilot):
    cache = 'pilot_narration_segments' if pilot else 'narration_segments'
    chapter_dir = ASSETS / cache / f'{index+1:02}'
    chapter_dir.mkdir(parents=True, exist_ok=True)
    pieces = []
    for k, (line, sentence_end) in enumerate(prose_parts):
        wav = chapter_dir / f'{k+1:02}.wav'
        stamp = wav.with_suffix('.txt')
        key = f'{MODEL.name}:{speaker}:1.0\n{line}'
        if not (wav.is_file() and stamp.is_file() and stamp.read_text() == key):
            generated = tts.generate(line, sid=speaker, speed=1.0)
            samples = np.array(generated.samples, dtype=np.float32)
            if not samples.size:
                raise RuntimeError(f'No samples for chapter {index+1}, line {k+1}')
            active = np.flatnonzero(np.abs(samples) > 0.004)
            if active.size:
                samples = samples[max(0, active[0]-600):active[-1]+1200]
            g = math.gcd(generated.sample_rate, RATE)
            samples = resample_poly(samples, RATE // g, generated.sample_rate // g)
            tmp = wav.with_suffix('.part')
            write(tmp, RATE, samples)
            tmp.replace(wav)
            stamp.write_text(key)
        _, samples = read(wav)
        pieces.append((line, sentence_end, samples))

    words = sum(len(line.split()) for line, _, _ in pieces)
    seconds = sum(len(samples) for _, _, samples in pieces) / RATE
    target = words * 60 / (144 if index in (8, 9) else 138)
    factor = min(1.35, max(0.64, seconds / target))
    out = np.zeros(RATE * 60, dtype=np.float32)
    offset = int((2.3 if index == 0 else 1.5) * RATE)
    cues = []
    for line, sentence_end, samples in pieces:
        if abs(factor - 1) > 0.01:
            raw = subprocess.check_output(['ffmpeg', '-v', 'error', '-f', 'f32le', '-ar', str(RATE), '-ac', '1', '-i', 'pipe:0',
                       '-af', f'atempo={factor}', '-f', 'f32le', 'pipe:1'], input=samples.astype('<f4').tobytes())
            samples = np.frombuffer(raw, '<f4').copy()
        edge = min(360, len(samples) // 2)
        samples[:edge] *= np.linspace(0, 1, edge)
        samples[-edge:] *= np.linspace(1, 0, edge)
        end = offset + len(samples)
        if end > len(out):
            raise RuntimeError(f'Chapter {index+1} narration exceeds its minute at {end/RATE:.2f}s')
        out[offset:end] = samples
        lines = textwrap.wrap(line, 43, break_long_words=False, break_on_hyphens=False)
        if len(lines) > 2:
            pivot = min(range(1, len(line.split())), key=lambda x: abs(len(' '.join(line.split()[:x])) - len(line)/2))
            lines = [' '.join(line.split()[:pivot]), ' '.join(line.split()[pivot:])]
        cues.append({'startMs': index*60000+round(offset*1000/RATE), 'endMs': index*60000+round(end*1000/RATE), 'text': '\n'.join(lines)})
        offset = end + int(RATE * (0.25 if sentence_end else 0.09))
    return out, cues, {'words': words, 'sourceSeconds': round(seconds, 2), 'tempoFactor': round(factor, 4),
                       'lastLineEndsSeconds': round(offset/RATE-.25, 2)}

def timestamp(seconds):
    return f'{int(seconds)//60:02}:{int(seconds)%60:02}.{round(seconds%1*1000):03}'

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--pilot', action='store_true')
    parser.add_argument('--speaker', type=int, required=True)
    args = parser.parse_args()
    config = sherpa_onnx.OfflineTtsConfig(
        model=sherpa_onnx.OfflineTtsModelConfig(
            kokoro=sherpa_onnx.OfflineTtsKokoroModelConfig(
                model=str(next(MODEL.glob('*.onnx'))), voices=str(MODEL / 'voices.bin'),
                tokens=str(MODEL/'tokens.txt'), data_dir=str(MODEL/'espeak-ng-data'),
                lexicon=str(MODEL/'lexicon-us-en.txt')),
            num_threads=2, provider='cpu'),
        max_num_sentences=1)
    if not config.validate():
        raise RuntimeError('Kokoro configuration did not validate')
    tts = sherpa_onnx.OfflineTts(config)
    chapters = list(read_source())
    storyboard, words, cue_list, audio_list, stats = [], 0, [], [], []
    script = ['# AMAZON — The Living Heart of Earth\n', 'A ten-minute natural history documentary.\n']
    sources = chapters[:1] if args.pilot else chapters
    for i, (title, emotion, music, ambience, prose, visuals) in enumerate(sources):
        started = time.monotonic()
        if args.pilot:
            prose = prose.split('From above,')[0].strip()
        original_words = len(re.findall(r"\b[\w]+(?:['’][\w]+)*\b", prose))
        words += original_words
        script += [f'## {i+1:02} · {title} · {timestamp(i*60)}–{timestamp((i+1)*60)}\n', prose+'\n']
        parts = list(chunks(prose))
        audio, cues, timings = render_voice(parts, i, tts, args.speaker, args.pilot)
        timings.update(chapter=i+1, elapsedSeconds=round(time.monotonic()-started, 2))
        print(json.dumps(timings), flush=True)
        stats.append(timings)
        audio_list.append(audio[:RATE*30] if args.pilot else audio)
        cue_list.extend(cues)
        at = i*60
        for j, (duration, data) in enumerate(zip(DURATIONS, visuals, strict=True)):
            subject, angle, lens, move = data.split(' | ')
            start, end = at, at + duration
            lines = [cue['text'].replace('\n', ' ') for cue in cues if start*1000 <= cue['startMs'] < end*1000]
            shot = {
                'scene_id': f'C{i+1:02}-S{j+1:02}', 'chapter_id': f'C{i+1:02}', 'chapter_title': title,
                'start_seconds': start, 'end_seconds': end, 'start_timestamp': timestamp(start), 'end_timestamp': timestamp(end),
                'duration_seconds': duration, 'transition_overlap_seconds': 0,
                'image_prompt': f'{subject}. {STYLE}. {angle}, {lens} mm.',
                'video_prompt': f'{subject}. {STYLE}. Camera: {move}, {angle}, {lens} mm. Preserve species anatomy and natural motion throughout.',
                'negative_prompt': NEGATIVE, 'camera_movement': move, 'camera_angle': angle, 'lens_focal_length_mm': int(lens),
                'lighting': ['misty dawn and soft gold', 'water-reflected soft daylight', 'dappled canopy daylight',
                             'muted wet understory light', 'natural directional macro light', 'storm overcast evolving to warm sun',
                             'dusk and soft blue moonlight', 'warm river daylight', 'muted dry daylight', 'warm daylight to sunset'][i],
                'narration': ' '.join(lines), 'environmental_sound': ambience, 'sound_effects': ambience if j < 5 else 'low localized texture, no featured cue',
                'music_mood': music, 'emotion': emotion,
                'transition': 'chapter-aligned cut with audio overlap' if j == 8 else 'match cut or motivated straight cut',
                'selected_model': None, 'selected_provider': None, 'seed': None, 'asset_path': None,
                'generation_status': 'planned'
            }
            storyboard.append(shot)
            at = end
    script.append('## Closing cards\n\nEvery living thing is connected.\n\nProtect the Amazon. Protect our shared future.')
    if not args.pilot:
        script.insert(2, f'{words:,} spoken words. Exact opening and closing passages are retained.\n')
        (ROOT/'amazon_documentary_script.md').write_text('\n'.join(script)+'\n')
        (ROOT/'storyboard.json').write_text(json.dumps({'duration_seconds': 600, 'shots': storyboard}, indent=2, ensure_ascii=False)+'\n')
    stem = 'pilot' if args.pilot else 'documentary'
    (ASSETS/f'{stem}-cues.json').write_text(json.dumps({'cues': cue_list}, ensure_ascii=False, indent=2)+'\n')
    (ASSETS/f'{stem}-narration-timings.json').write_text(json.dumps(stats, indent=2)+'\n')
    if args.pilot:
        write(ASSETS/'pilot-voiceover.wav', RATE, audio_list[0])
    else:
        voice = np.concatenate(audio_list)
        if np.max(np.abs(voice)) <= 0.02 or not np.isfinite(voice).all():
            raise RuntimeError('Invalid voice stem')
        write(ROOT/'voiceover.wav', RATE, (np.clip(np.column_stack((voice, voice)), -.999, .999)*32767).astype('<i2'))

if __name__ == '__main__':
    main()
    print(f'Peak resident memory: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss} KiB', flush=True)
