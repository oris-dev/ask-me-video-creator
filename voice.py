"""Her voice: turn a recording (from the app or any audio file, such as a
WhatsApp .ogg) into one clean WAV file for the video.

Only the long silence at the very start and end is trimmed. Pauses, breaths
and resets inside the recording are kept. Loudness is evened out with
ffmpeg loudnorm, because her volume ranges from a whisper to normal speech.
"""
import os
import subprocess
import sys
import wave
from pathlib import Path

AUDIO_EXTENSIONS = (".ogg", ".opus", ".oga", ".wav", ".mp3", ".m4a", ".aac", ".webm", ".flac", ".amr", ".3gp")
SAMPLE_RATE = 48000

# Trim only silence longer than these at the edges; anything quieter than
# EDGE_DB counts as silence there. Low enough to keep a whispered first word.
EDGE_DB = "-50dB"
TRIM = (
    f"silenceremove=start_periods=1:start_threshold={EDGE_DB}:start_silence=0.25,"
    "areverse,"
    f"silenceremove=start_periods=1:start_threshold={EDGE_DB}:start_silence=0.4,"
    "areverse"
)
LOUDNORM = "loudnorm=I=-16:TP=-1.5:LRA=11"

# Hide the console window ffmpeg would open on Windows.
NO_WINDOW = 0x08000000 if sys.platform == "win32" else 0


def ffmpeg_exe():
    """The bundled ffmpeg in the built app, else the one from imageio-ffmpeg."""
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    bundled = base / "ffmpeg" / "ffmpeg.exe"
    if bundled.exists():
        return str(bundled)
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run_ffmpeg(args, timeout=300):
    cmd = [ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *args]
    result = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
    if result.returncode != 0:
        raise RuntimeError(result.stderr.decode("utf-8", "replace")[-500:])


def prepare_voice(source, out_wav):
    """Convert any audio file to a trimmed, loudness-normalized mono WAV."""
    out_wav = Path(out_wav)
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_wav.with_suffix(".tmp.wav")
    run_ffmpeg(["-i", str(source), "-vn", "-af", f"{TRIM},{LOUDNORM}",
                "-ac", "1", "-ar", str(SAMPLE_RATE), "-c:a", "pcm_s16le", str(tmp)])
    seconds = wav_seconds(tmp)
    if seconds < 1.0:
        tmp.unlink(missing_ok=True)
        raise ValueError("too short")
    os.replace(tmp, out_wav)
    return seconds


def wav_seconds(path):
    with wave.open(str(path), "rb") as w:
        return w.getnframes() / float(w.getframerate())
