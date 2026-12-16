"""Make the video: her character talks along with her recorded voice.

- Mouth: audio volume per frame. Levels come from her own recording
  (percentiles), so a soft speaker still opens her mouth. Smoothed, and
  closed during pauses and breaths.
- Captions: drawn by the UI as transparent PNGs (Hebrew is never drawn here).
  They change at her pauses, not at equal time slices.
- Blink every 3 to 5 seconds and a very small bounce.
- Frames go to ffmpeg one at a time; the whole video is never in memory.
"""
import io
import random
import subprocess
import threading
import wave
from pathlib import Path

import numpy as np
from PIL import Image

from voice import NO_WINDOW, ffmpeg_exe

W, H, FPS = 1080, 1920, 24
TAIL_SECONDS = 0.7          # a calm moment after her last word
MIN_PAUSE_SECONDS = 0.25    # a silence this long counts as a pause
MIN_CAPTION_SECONDS = 0.9
SNAP_SECONDS = 1.2          # move a caption change to a pause this close
BOUNCE_PX = 5
BOUNCE_PERIOD = 2.6
TALKING_SETS = {"tea": "tea", "idea": "idea"}  # pose -> set; anything else -> plain


class Cancelled(Exception):
    pass


# --- audio ---------------------------------------------------------------

def read_wav(path):
    with wave.open(str(path), "rb") as w:
        rate, n, ch, width = w.getframerate(), w.getnframes(), w.getnchannels(), w.getsampwidth()
        raw = w.readframes(n)
    if width != 2:
        raise ValueError("expected 16-bit wav")
    data = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        data = data.reshape(-1, ch).mean(axis=1)
    return data, rate


def frame_db(samples, rate, n_frames):
    """Loudness of each video frame in dB."""
    hop = rate / FPS
    out = np.full(n_frames, -100.0, dtype=np.float32)
    for i in range(n_frames):
        chunk = samples[int(i * hop):int((i + 1) * hop)]
        if len(chunk):
            rms = float(np.sqrt(np.mean(chunk * chunk)))
            out[i] = 20 * np.log10(rms + 1e-9)
    return out


def mouth_states(db):
    """0 closed, 1 half, 2 open, from levels measured on her own recording."""
    floor = np.percentile(db, 10)
    silence = max(floor + 9.0, np.percentile(db, 25))
    voiced = db[db > silence]
    if len(voiced) < 5:
        return np.zeros(len(db), dtype=np.int8), db <= silence
    open_level = np.percentile(voiced, 60)
    states = np.where(db <= silence, 0, np.where(db < open_level, 1, 2)).astype(np.int8)

    # Smooth: median of three frames, then no state shorter than two frames.
    padded = np.pad(states, 1, mode="edge")
    states = np.median(np.stack([padded[:-2], padded[1:-1], padded[2:]]), axis=0).astype(np.int8)
    for i in range(1, len(states) - 1):
        if states[i] != states[i - 1] and states[i] != states[i + 1]:
            states[i] = states[i - 1]
    return states, db <= silence


def find_pauses(quiet):
    """(start_frame, end_frame) of every silence long enough to be a pause."""
    min_len = int(MIN_PAUSE_SECONDS * FPS)
    pauses, start = [], None
    for i, q in enumerate(list(quiet) + [False]):
        if q and start is None:
            start = i
        elif not q and start is not None:
            if i - start >= min_len:
                pauses.append((start, i))
            start = None
    return pauses


def caption_starts(word_counts, pauses, speech_end, n_frames):
    """First frame of each caption: spread by words over the speech, then
    moved to the nearest pause so captions change when she stops to breathe."""
    total = sum(word_counts) or 1
    resume_points = [end for _, end in pauses if 0 < end < speech_end]
    starts, done = [0], 0
    min_gap = int(MIN_CAPTION_SECONDS * FPS)
    for count in word_counts[:-1]:
        done += count
        target = int(speech_end * done / total)
        near = [p for p in resume_points if abs(p - target) <= SNAP_SECONDS * FPS]
        frame = min(near, key=lambda p: abs(p - target)) if near else target
        frame = max(frame, starts[-1] + min_gap)
        starts.append(min(frame, n_frames - 1))
    return starts


def blink_frames(n_frames, seed):
    rng = random.Random(seed)
    frames, t = set(), rng.uniform(1.5, 3.0)
    while t * FPS < n_frames:
        f = int(t * FPS)
        frames.update(range(f, f + 3))
        t += rng.uniform(3.0, 5.0)
    return frames


# --- images --------------------------------------------------------------

class Layer:
    """An RGBA image cropped to its visible part, ready for fast blending."""

    def __init__(self, rgba, x=0, y=0):
        alpha = rgba[:, :, 3]
        ys, xs = np.nonzero(alpha)
        if len(ys) == 0:
            self.empty = True
            return
        self.empty = False
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        crop = rgba[y0:y1, x0:x1]
        a = crop[:, :, 3:4].astype(np.uint16)
        self.pre = crop[:, :, :3].astype(np.uint16) * a   # premultiplied color
        self.inv = (255 - a)
        self.x, self.y = x + x0, y + y0
        self.h, self.w = crop.shape[:2]

    def draw(self, frame, dy=0):
        if self.empty:
            return
        y0 = self.y + dy
        top, bottom = max(0, y0), min(H, y0 + self.h)
        if bottom <= top:
            return
        sy0, sy1 = top - y0, bottom - y0
        region = frame[top:bottom, self.x:self.x + self.w]
        mixed = (self.pre[sy0:sy1] + region.astype(np.uint16) * self.inv[sy0:sy1] + 127) // 255
        region[:] = mixed.astype(np.uint8)


def load_rgba(path_or_bytes):
    src = io.BytesIO(path_or_bytes) if isinstance(path_or_bytes, (bytes, bytearray)) else path_or_bytes
    im = Image.open(src).convert("RGBA")
    if im.size != (W, H):
        im = im.resize((W, H), Image.LANCZOS)
    return np.asarray(im)


def load_rgb(path):
    im = Image.open(path).convert("RGB")
    if im.size != (W, H):
        im = im.resize((W, H), Image.LANCZOS)
    return np.ascontiguousarray(np.asarray(im))


# --- the video -----------------------------------------------------------

def make_video(job, progress=lambda f: None, cancel: threading.Event = None):
    """job keys: assets (Path), background, pose, voice_wav, out_mp4,
    question_png (bytes or None), captions [{png: bytes, words: int}]"""
    assets = Path(job["assets"])
    samples, rate = read_wav(job["voice_wav"])
    speech_frames = int(np.ceil(len(samples) / rate * FPS))
    n_frames = speech_frames + int(TAIL_SECONDS * FPS)

    db = frame_db(samples, rate, n_frames)
    states, quiet = mouth_states(db)
    pauses = find_pauses(quiet)
    blinks = blink_frames(n_frames, seed=len(samples))

    char_set = TALKING_SETS.get(job.get("pose"), "plain")
    char = {name: Layer(load_rgba(assets / "character" / f"{char_set}_{name}.png"))
            for name in ("closed", "half", "open", "blink")}
    background = load_rgb(assets / "backgrounds" / f"{job['background']}.png")
    question = Layer(load_rgba(job["question_png"])) if job.get("question_png") else None
    captions = [Layer(load_rgba(c["png"])) for c in job["captions"]]
    starts = caption_starts([c["words"] for c in job["captions"]], pauses, speech_frames, n_frames)

    out = Path(job["out_mp4"])
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".part.mp4")
    cmd = [
        ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", str(job["voice_wav"]),
        "-af", "apad", "-t", f"{n_frames / FPS:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-tune", "animation",
        "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(tmp),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=NO_WINDOW)
    caption_index = 0
    frame = np.empty((H, W, 3), dtype=np.uint8)
    try:
        for i in range(n_frames):
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            frame[:] = background
            dy = int(round(BOUNCE_PX * np.sin(2 * np.pi * i / (BOUNCE_PERIOD * FPS))))
            if i in blinks and states[i] == 0:
                name = "blink"
            else:
                name = ("closed", "half", "open")[states[i]]
            char[name].draw(frame, dy)
            if question:
                question.draw(frame)
            while caption_index + 1 < len(starts) and i >= starts[caption_index + 1]:
                caption_index += 1
            if captions and i < speech_frames + FPS // 3:
                captions[caption_index].draw(frame)
            proc.stdin.write(frame.tobytes())
            if i % 6 == 0:
                progress(i / n_frames)
        proc.stdin.close()
        err = proc.stderr.read().decode("utf-8", "replace")
        if proc.wait() != 0:
            raise RuntimeError(err[-500:])
        tmp.replace(out)
        progress(1.0)
        return out
    except BaseException:
        proc.kill()
        proc.wait()
        tmp.unlink(missing_ok=True)
        raise
