"""Photos, clips, beats and the automatic film cut. Everything stays in data/media on this Mac."""
import json
import math
import re
import subprocess
import threading
import time
from datetime import datetime

import cv2
import numpy as np

from .config import MEDIA


def stamp(kind, extension):
    MEDIA.mkdir(parents=True, exist_ok=True)
    base = datetime.now().strftime(f'{kind}-%Y%m%d-%H%M%S')
    path, n = MEDIA / f'{base}.{extension}', 1
    while path.exists():
        n += 1
        path = MEDIA / f'{base}-{n}.{extension}'
    return path


def save_photo(image, kind='photo', note=''):
    path = stamp(kind, 'jpg')
    cv2.imwrite(str(path), image, [cv2.IMWRITE_JPEG_QUALITY, 94])
    if note:
        path.with_suffix('.txt').write_text(note)
    return path


def library(most=200):
    if not MEDIA.exists():
        return []
    files = sorted((p for p in MEDIA.iterdir() if p.suffix in ('.jpg', '.mp4')), key=lambda p: -p.stat().st_mtime)[:most]
    return [{'name': p.name, 'kind': p.name.split('-')[0], 'video': p.suffix == '.mp4', 'time': p.stat().st_mtime, 'size': p.stat().st_size,
             'note': p.with_suffix('.txt').read_text()[:300] if p.with_suffix('.txt').exists() else ''} for p in files]


class Recorder:
    """Records what the camera shows, on this Mac. The drone's own recording on its storage is separate and sharper."""
    RATE = 24

    def __init__(self, frames, hub):
        self.frames, self.hub = frames, hub
        self.lock = threading.Lock()
        self.path = None
        self.stopping = threading.Event()
        self.thread = None

    @property
    def active(self):
        return self.thread is not None and self.thread.is_alive()

    def start(self, kind='clip'):
        with self.lock:
            if self.active:
                return self.path
            image, _, _ = self.frames.latest()
            if image is None:
                raise ValueError('There is no picture to record.')
            h, w = image.shape[:2]
            self.size = w - w % 2, h - h % 2
            self.path = stamp(kind, 'mp4')
            self.stopping.clear()
            self.process = subprocess.Popen(
                ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y', '-f', 'rawvideo', '-pix_fmt', 'bgr24', '-s', f'{self.size[0]}x{self.size[1]}', '-r', str(self.RATE), '-i', 'pipe:0',
                 '-c:v', 'h264_videotoolbox', '-b:v', '9M', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(self.path)], stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.thread = threading.Thread(target=self._run, name='recorder', daemon=True)
            self.thread.start()
            self.hub.emit('recording', on=True)
            return self.path

    def _run(self):
        """Writes at an even rate: repeats a picture when the camera is slow, drops one when it is fast."""
        began, written = time.monotonic(), 0
        try:
            while not self.stopping.is_set() and time.monotonic() - began < 900:
                self.frames.want(self.RATE)
                image, _, _ = self.frames.latest(5)
                due = int((time.monotonic() - began) * self.RATE) + 1
                if image is not None and due > written:
                    if (image.shape[1], image.shape[0]) != self.size:
                        image = cv2.resize(image, self.size)
                    data = np.ascontiguousarray(image).tobytes()
                    for _ in range(min(6, due - written)):
                        self.process.stdin.write(data)
                    written = due
                self.stopping.wait(.5 / self.RATE)
        except OSError:
            self.hub.warn('The recording stopped early.')
        finally:
            try:
                self.process.stdin.close()
            except OSError:
                pass
            self.process.wait(20)
            self.hub.emit('recording', on=False)

    def stop(self):
        with self.lock:
            thread, path = self.thread, self.path
            if not thread:
                return None
            self.stopping.set()
            thread.join(25)
            self.thread = None
        if path and path.exists() and path.stat().st_size > 1000:
            self.hub.emit('media', name=path.name)
            return path
        return None


def length(path):
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'csv=p=0', str(path)], capture_output=True, text=True, timeout=20).stdout
    return float(out.strip() or 0)


def find_beats(path, most=240):
    """Beat times and how strong each is, from the jumps in loudness across the spectrum."""
    rate, hop = 22050, 512
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', str(path), '-t', str(most), '-ac', '1', '-ar', str(rate), '-f', 'f32le', '-'], capture_output=True, timeout=60).stdout
    sound = np.frombuffer(raw, np.float32)
    if len(sound) < rate * 2:
        raise ValueError('That file has no music I can use.')
    frames = np.lib.stride_tricks.sliding_window_view(np.pad(sound, 512), 1024)[::hop] * np.hanning(1024)
    spectrum = np.log1p(40 * np.abs(np.fft.rfft(frames)))
    bands = np.add.reduceat(spectrum, [0, 3, 6, 12, 24, 48, 96, 192, 384], axis=1)
    jump = np.maximum(0, np.diff(bands, axis=0)).sum(1)
    jump = jump - np.convolve(jump, np.ones(43) / 43, 'same')
    jump = np.maximum(0, jump) / (jump.std() + 1e-9)
    per = rate / hop
    lags = np.arange(int(per * 60 / 190), int(per * 60 / 65) + 1)
    score = np.array([(jump[l:] * jump[:-l]).mean() for l in lags]) * np.exp(-.5 * (np.log2(lags / (per * 60 / 118)) / .9) ** 2)
    k = int(score.argmax())
    period = float(lags[k])
    if 0 < k < len(lags) - 1 and (d := score[k - 1] - 2 * score[k] + score[k + 1]) < 0:
        period += .5 * (score[k - 1] - score[k + 1]) / d
    best, back = jump.copy(), np.full(len(jump), -1)      # dynamic programming over evenly spaced jumps (Ellis 2007)
    window = np.arange(-round(2 * period), -round(period / 2) + 1)
    cost = -90 * np.log(-window / period) ** 2
    for i in range(round(2 * period), len(jump)):
        options = best[i + window] + cost
        j = int(options.argmax())
        best[i], back[i] = jump[i] + options[j], i + window[j]
    i = len(best) - round(period) + int(best[-round(period):].argmax())
    beats = []
    while i >= 0:
        beats.append(i)
        i = back[i]
    beats = np.array(beats[::-1])
    loud = np.sqrt(np.convolve(np.square(frames).mean(1), np.ones(20) / 20, 'same'))[beats]
    energy = np.clip(loud / (np.percentile(loud, 90) + 1e-9), .35, 1)
    return [round(float(b / per), 3) for b in beats], [round(float(e), 2) for e in energy], round(60 * per / period, 1)


LOOKS = {
    'epic': "eq=contrast=1.14:saturation=1.08:brightness=-0.02,colorbalance=rs=-.05:bs=.07:rh=.07:bh=-.05,vignette=PI/5",
    'warm': "eq=contrast=1.05:saturation=1.15,colorbalance=rm=.06:bm=-.05,vignette=PI/6",
    'noir': "hue=s=0,eq=contrast=1.35:brightness=-0.03,noise=alls=9:allf=t,vignette=PI/4",
    'clean': "eq=contrast=1.04:saturation=1.05",
}


def title_card(text, sub, size):
    """A transparent picture with the title, drawn here so the film needs no extra fonts."""
    from PIL import Image, ImageDraw, ImageFont
    w, h = size
    img = Image.new('RGBA', size)
    draw = ImageDraw.Draw(img)

    def font(px, bold):
        for name, index in (('/System/Library/Fonts/HelveticaNeue.ttc', 9 if bold else 7), ('/System/Library/Fonts/Helvetica.ttc', 1 if bold else 0)):
            try:
                return ImageFont.truetype(name, px, index=index)
            except OSError:
                continue
        return ImageFont.load_default(px)
    text = text.upper()[:40]
    px = int(h * .13)
    while px > 20 and draw.textlength(text, font(px, True), features=None) > w * .8:
        px -= 4
    for dx, color in ((3, (0, 0, 0, 120)), (0, (255, 255, 255, 255))):
        draw.text((w / 2 + dx, h * .47 + dx), text, color, font(px, True), anchor='mm')
        if sub:
            draw.text((w / 2 + dx, h * .47 + px * .85 + dx), sub[:60], color, font(max(16, int(px * .3)), False), anchor='mm')
    return img


def cut_film(clips, title='', subtitle='', look='epic', music=None, beats=None, size=(1280, 720)):
    """clips: [(path, seconds wanted)]. Trims to the steadiest part, speeds up dull flights, crossfades and grades."""
    clips = [(p, s, length(p)) for p, s in clips]
    clips = [(p, s, d) for p, s, d in clips if d > 1]
    if not clips:
        raise ValueError('There are no usable clips.')
    out = stamp('film', 'mp4')
    fade, command, graph, lengths = .45, ['ffmpeg', '-hide_banner', '-loglevel', 'error', '-y'], [], []
    for i, (path, want, have) in enumerate(clips):
        command += ['-i', str(path)]
        want = max(1.6, min(want, have))
        if beats and len(beats) > 8:            # cuts land on a beat
            step = float(np.median(np.diff(beats)))
            want = max(2, round((want - fade) / step)) * step + fade
        spare = have - .3
        speed = min(3., max(1., spare / want))
        used = min(spare, want * speed)
        want = used / speed
        lengths.append(want)
        graph.append(f'[{i}:v]trim=start=0.15:duration={used:.3f},setpts=(PTS-STARTPTS)/{speed:.4f},fps=30,scale={size[0]}:{size[1]}:force_original_aspect_ratio=increase,crop={size[0]}:{size[1]},setsar=1,format=yuv420p[v{i}]')
    last, at = 'v0', lengths[0]
    for i in range(1, len(clips)):
        graph.append(f'[{last}][v{i}]xfade=transition={"fade" if i % 2 else "fadeblack"}:duration={fade}:offset={at - fade:.3f}[x{i}]')
        last, at = f'x{i}', at + lengths[i] - fade
    total = at
    n = len(clips)
    graph.append(f'[{last}]{LOOKS.get(look, LOOKS["clean"])},format=yuv420p[g]')
    last = 'g'
    card = None
    if title:
        card = MEDIA / f'.card-{time.time_ns()}.png'
        title_card(title, subtitle, size).save(card)
        command += ['-loop', '1', '-t', '3.2', '-i', str(card)]
        graph.append(f'[{n}:v]format=rgba,fade=in:st=0.3:d=0.6:alpha=1,fade=out:st=2.5:d=0.6:alpha=1[t];[g][t]overlay=eof_action=pass[h]')
        last, n = 'h', n + 1
    graph.append(f'[{last}]fade=in:d=0.6,fade=out:st={max(0, total - .8):.3f}:d=0.8[out]')
    sound = []
    if music:
        command += ['-i', str(music)]
        graph.append(f'[{n}:a]atrim=duration={total:.3f},afade=out:st={max(0, total - 1.6):.3f}:d=1.6[a]')
        sound = ['-map', '[a]', '-c:a', 'aac', '-b:a', '192k']
    command += ['-filter_complex', ';'.join(graph), '-map', '[out]', *sound, '-c:v', 'h264_videotoolbox', '-b:v', '12M', '-t', f'{total:.3f}', '-movflags', '+faststart', str(out)]
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=300)
    finally:
        if card:
            card.unlink(missing_ok=True)
    if done.returncode:
        out.unlink(missing_ok=True)
        raise ValueError('The film could not be cut: ' + done.stderr.strip()[-200:])
    return out, round(total, 1)


def safe_name(name):
    if not re.fullmatch(r'[a-z]+-[0-9]{8}-[0-9]{6}(?:-[0-9]+)?\.(?:jpg|mp4)', name):
        raise ValueError('There is no such file.')
    path = MEDIA / name
    if not path.is_file():
        raise ValueError('There is no such file.')
    return path
