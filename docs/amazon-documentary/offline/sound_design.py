"""Compose an original score and procedural ambience, then mix with sidechain ducking."""
from pathlib import Path
import os
import argparse
from ctypes import CDLL, c_char_p, c_double, c_int, c_void_p
from ctypes.util import find_library
import json
import re
import resource
import subprocess
from tempfile import TemporaryDirectory

import numpy as np
from scipy.io.wavfile import write
from scipy.signal import butter, sosfilt

ROOT = Path(os.environ["AMAZON_WORK_DIR"]).expanduser().resolve()
ASSETS = ROOT/'generated_assets'
RATE = 48000
HANDLE = .68
LAYER_SECONDS = 60 + 2*HANDLE

# Root / third / fifth / seventh voicings, original sequence and melody.
HARMONY = [
    [50, 46, 53, 48], [50, 53, 55, 48], [53, 48, 50, 46], [38, 39, 43, 41],
    [57, 53, 55, 52], [38, 46, 48, 50], [45, 46, 50, 48], [53, 57, 46, 48],
    [50, 46, 45, 50], [46, 53, 48, 53],
]
MINOR = {38, 39, 43, 45, 50, 57}

class Score:
    def __init__(self):
        library = find_library('fluidsynth')
        if not library:
            raise RuntimeError('Install the FluidSynth shared library.')
        lib = CDLL(library)
        def bind(name, ret, *args):
            f = getattr(lib, name)
            f.restype, f.argtypes = ret, args
            return f
        self.settings = bind('new_fluid_settings', c_void_p)()
        setnum = bind('fluid_settings_setnum', c_int, c_void_p, c_char_p, c_double)
        setnum(self.settings, b'synth.sample-rate', float(RATE))
        setnum(self.settings, b'synth.gain', .32)
        self.synth = bind('new_fluid_synth', c_void_p, c_void_p)(self.settings)
        sfload = bind('fluid_synth_sfload', c_int, c_void_p, c_char_p, c_int)
        soundfont = os.environ.get('AMAZON_SOUNDFONT', '/usr/share/sounds/sf2/TimGM6mb.sf2')
        if sfload(self.synth, os.fsencode(soundfont), 1) < 0:
            raise RuntimeError(f'Cannot load the soundfont at {soundfont}')
        self.program = bind('fluid_synth_program_change', c_int, c_void_p, c_int, c_int)
        self.cc = bind('fluid_synth_cc', c_int, c_void_p, c_int, c_int, c_int)
        self.note_on = bind('fluid_synth_noteon', c_int, c_void_p, c_int, c_int, c_int)
        self.note_off = bind('fluid_synth_noteoff', c_int, c_void_p, c_int, c_int)
        self.render = bind('fluid_synth_write_float', c_int, c_void_p, c_int, c_void_p, c_int, c_int, c_void_p, c_int, c_int)
        self.reset = bind('fluid_synth_system_reset', c_int, c_void_p)
        self.delete = bind('delete_fluid_synth', None, c_void_p)
        self.delete_settings = bind('delete_fluid_settings', None, c_void_p)

    def chapter(self, i):
        self.reset(self.synth)
        for ch, (patch, pan) in enumerate([(0, 61), (49, 73), (42, 44), (46, 84), (89, 65)]):
            self.program(self.synth, ch, patch)
            self.cc(self.synth, ch, 10, pan)
            self.cc(self.synth, ch, 91, [49, 46, 38, 38, 24][ch])

        events = []
        def note(when, duration, track, midi, velocity):
            events.extend([(when, track, midi, velocity), (when+duration, track, midi, 0)])

        for bar, t in enumerate(np.arange(0.15, 58.2, [7.25, 6.7, 6.2, 7.3, 6.3, 7.15, 7.4, 6.6, 7.4, 6.85][i])):
            chord = HARMONY[i][bar % 4]
            voices = [chord, chord+(3 if chord in MINOR else 4), chord+7, chord+(10 if chord in MINOR else 11)]
            for k in [0, 2, 3]:
                note(t+k*.075, min(5.9, 59.6-t-k*.075), 1, voices[k]+12, (31 if i in (0, 6, 8) else 39) + (8 if i == 9 else 0))
            note(t+.14, min(4.7, 59.5-t-.14), 2, chord-12 if chord>43 else chord, 35 if i in (0, 8) else 43)
            if i in (0, 3, 5, 6, 9):
                note(t+.2, min(5.4, 59.7-t-.2), 4, chord+12, 37)
            for k, space in enumerate([.82, 2.18, 3.90] if i not in (2, 4, 9) else [.70, 1.38, 2.65, 4.20]):
                if t+space+1.3 >= 59.8:
                    break
                arp = [2, 3, 1, 0] if bar % 2 == 0 else [0, 2, 1, 3]
                note(t+space, 1.35, 3 if i in (2, 4) else 0, voices[arp[k]]+24, 36 + (8 if i in (7, 9) else 0) - 3*k)

        wave = np.zeros((round(RATE*LAYER_SECONDS), 2), dtype=np.float32)
        p = 0
        for sec, ch, midi, velocity in sorted(events)+[(LAYER_SECONDS, 0, 0, 0)]:
            q = round(sec*RATE)
            if q > p:
                view = wave[p:q]
                self.render(self.synth, q-p, view.ctypes.data, 0, 2, view.ctypes.data, 1, 2)
                p = q
            if velocity:
                self.note_on(self.synth, ch, midi, velocity)
            else:
                self.note_off(self.synth, ch, midi)
        return wave * (7 if i != 9 else 7.8)

    def close(self):
        self.delete(self.synth)
        self.delete_settings(self.settings)

def edge_mix(w, front, end):
    w[:front] *= np.linspace(0, 1, front, dtype=np.float32)[:, None]
    w[-end:] *= np.linspace(1, 0, end, dtype=np.float32)[:, None]
    return w

def ambience(i):
    rng = np.random.default_rng(1638+i)
    count = round(RATE*LAYER_SECONDS)
    t = np.arange(count, dtype=np.float32)/RATE
    wave = np.zeros((count, 2), np.float32)
    for side in range(2):
        noise = rng.standard_normal(count, dtype=np.float32)
        rumble = sosfilt(butter(2, [38, 330 if i not in (1, 5) else 580], btype='bandpass', fs=RATE, output='sos'), noise).astype('f4')
        air = sosfilt(butter(2, [260, 4900 if i == 5 else 2400], btype='bandpass', fs=RATE, output='sos'), noise).astype('f4')
        movement = .72 + .14*np.sin(2*np.pi*(.14+.013*side)*t) + .11*np.sin(2*np.pi*.37*t+side)
        weather = np.interp(t, [0, 7, 23, 34, 50, 60], [.24, .45, 1.0, .96, .36, .18]) if i==5 else 1.0
        wave[:, side] += movement*weather*(rumble*(.135 if i in (1, 5, 7) else .065)+air*(.087 if i==5 else .026))

    def place(start, samples, pan=.5):
        offset = int(start*RATE)
        samples = samples[:count-offset]
        wave[offset:offset+len(samples), 0] += samples*float(np.cos(pan*np.pi/2))
        wave[offset:offset+len(samples), 1] += samples*float(np.sin(pan*np.pi/2))

    def call(start, seconds, freq, level, pan, bend, quality=2):
        x = np.arange(int(seconds*RATE))/RATE
        u = x/seconds
        pitch = freq*(1+bend*np.sin(np.pi*u)+.013*np.sin(2*np.pi*(14+quality)*x))
        phase = 2*np.pi*np.cumsum(pitch)/RATE
        env = np.sin(np.pi*u)**(1.7 if quality else .8)
        sample = np.sin(phase)+.21*np.sin(phase*2.02)+.055*np.sin(phase*3.05)
        if quality == 3:
            sample *= .64+.36*np.sin(2*np.pi*38*x)
        place(start, (sample*env*level).astype('f4'), pan)

    if i in (0, 1, 2, 7, 8, 9):
        times = [1.1, 6.1, 12.8, 20.5, 24.1, 28.4, 38.9, 47.2, 54.7] if i == 0 else sorted(rng.uniform(1, 58, size=15 if i in (2, 9) else 8))
        for n, onset in enumerate(times):
            pitch = rng.uniform(1200, 2250) if n % 3 else rng.uniform(1700, 2950)
            for k in range(int(rng.integers(2, 5))):
                call(onset+k*.24, rng.uniform(.08,.18), pitch+rng.uniform(-320, 320),
                     rng.uniform(.005, .019), rng.uniform(.17, .83), rng.uniform(-.29,.43))
    if i in (0, 1, 4, 5, 7):
        times = [17.4, 18.7, 20.7] if i == 0 else sorted(rng.uniform(0.8, 58, size=62 if i==5 else 18))
        for onset in times:
            x = np.arange(int(.19*RATE))/RATE
            phase = x*(750-rng.uniform(240, 850)*x)+(.8*np.exp(-36*x))
            w = (.6*np.sin(2*np.pi*phase)+.2*np.sin(2*np.pi*1.31*phase))*np.exp(-30*x)
            w *= np.minimum(x*800, 1)
            place(onset, (w*rng.uniform(.013,.025)).astype('f4'), rng.uniform(.16,.84))
    if i == 5:
        for onset in (10.2, 22.3, 32.4):
            x = np.arange(int(RATE*5.6))/RATE
            z = sosfilt(butter(2, [28, 145], btype='bandpass', fs=RATE, output='sos'), rng.standard_normal(len(x)))
            envelope = np.sin(np.pi*x/5.6)**2 * np.exp(-x*.20)
            place(onset, (z*envelope*.38).astype('f4'), rng.uniform(.25,.75))
    if i in (3, 4, 6):
        for n in range(65 if i == 6 else 24):
            call(rng.uniform(.8,58.2), rng.uniform(.11,.69), rng.uniform(2700, 5100), rng.uniform(.003,.012), rng.uniform(0,1), -.04, 3)
    if i == 6:
        for n in range(18):
            call(rng.uniform(1,58), rng.uniform(.2,.41), rng.uniform(245, 427), rng.uniform(.015,.027), rng.uniform(.1,.9), .21, 3)
    return wave

def pcm(path, tracks, pilot):
    if pilot:
        wave = edge_mix(tracks[0][:RATE*30], round(1.4*RATE), round(1.8*RATE))
    else:
        overlap = round(RATE * 2 * HANDLE)
        half = round(RATE * HANDLE)
        fade = np.linspace(0, 1, overlap, dtype='f4')[:,None]
        wave = np.zeros((RATE*600+half, 2), dtype=np.float32)
        for i, track in enumerate(tracks):
            start = RATE*60*i - half
            stop = start + len(track)
            if i:
                a = track.copy()
                a[:overlap] *= fade
                wave[start:start+overlap] *= 1-fade
                wave[start:min(stop,len(wave))] += a[:min(stop,len(wave))-start]
            else:
                wave[:stop] = track[half:]
        wave = edge_mix(wave[:RATE*600], round(1.4*RATE), round(2.3*RATE))
    return write(path, RATE, (np.clip(wave, -.999, .999)*32767).astype('<i2'))

def mix(voice, score, air, destination, seconds):
    tp = -1.55 if seconds == 30 else -1.80
    with TemporaryDirectory(dir=ASSETS) as temp:
        temp = Path(temp)
        working = temp/'working.wav'
        f = ('[0:a]aformat=channel_layouts=stereo,highpass=f=70,equalizer=f=290:t=q:w=1:g=-1.5,'
             'acompressor=threshold=0.085:ratio=2.8:attack=12:release=170:makeup=2.15,asplit=2[vo][det];'
             '[1:a]volume=0.49[music];[2:a]volume=0.66[amb];[music][amb]amix=normalize=0[bed];'
             '[bed][det]sidechaincompress=threshold=0.045:ratio=5:attack=32:release=730[duck];'
             '[vo][duck]amix=normalize=0')
        black = subprocess.DEVNULL
        subprocess.run(['ffmpeg', '-nostdin','-v','error','-y','-i',voice,'-i',score,'-i',air,'-filter_complex',f,
                        '-ar',str(RATE),'-ac','2','-t',str(seconds),'-c:a','pcm_f32le',working], check=True)
        measured = subprocess.run(['ffmpeg','-nostdin','-hide_banner','-i',working,'-af',
                                   f'loudnorm=I=-14:TP={tp}:LRA=9:print_format=json','-f','null','-'],
                                   stdout=black, stderr=subprocess.PIPE, text=True, check=True)
        stats = json.loads(re.search(r'\{[^{}]+\}',measured.stderr).group())
        second_pass = f'loudnorm=I=-14:TP={tp}:LRA=9:linear=true:print_format=json' + ''.join(
            f':{k}={stats[v]}' for k,v in [('measured_I','input_i'),('measured_TP','input_tp'),
               ('measured_LRA','input_lra'),('measured_thresh','input_thresh'),('offset','target_offset')])
        normalized = subprocess.run(['ffmpeg','-nostdin','-hide_banner','-y','-i',working,'-af',second_pass,
                        '-ar',str(RATE),'-ac','2','-c:a','pcm_s24le',destination], stdout=black,
                        stderr=subprocess.PIPE,text=True,check=True)
        (ROOT/'generation_logs'/f'{destination.stem}-normalization.log').write_text(normalized.stderr)

def main():
    p = argparse.ArgumentParser()
    p.add_argument('--pilot', action='store_true')
    args = p.parse_args()
    secs = 30 if args.pilot else 600
    score = Score()
    try:
        music = [score.chapter(i) for i in range(1 if args.pilot else 10)]
    finally:
        score.close()
    envi = [ambience(i) for i in range(len(music))]
    base = ASSETS if args.pilot else ROOT
    prefix = 'pilot-' if args.pilot else ''
    voice, song, air, out = [base/f'{prefix}{name}.wav' for name in ['voiceover','background_music','environmental_audio','final_audio_mix']]
    pcm(song,music,args.pilot)
    pcm(air,envi,args.pilot)
    mix(voice,song,air,out,secs)

if __name__=='__main__':
    main()
    print(f'Peak resident memory: {resource.getrusage(resource.RUSAGE_SELF).ru_maxrss} KiB', flush=True)
