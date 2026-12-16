"""Ask Me: opens the app window and exposes Python functions to the UI."""
import base64
import json
import os
import sys
from pathlib import Path

import webview
from dotenv import load_dotenv

import shutil
import threading
import time

import video_maker
import voice
from script_writer import make_writer

FROZEN = getattr(sys, "frozen", False)
# APP_DIR: where the .exe (or main.py) lives. .env is read from here, never bundled.
APP_DIR = Path(sys.executable).parent if FROZEN else Path(__file__).resolve().parent
# RES_DIR: bundled read-only resources (ui, assets, json files).
RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
ASSETS = RES_DIR / "assets"
IMAGE_FOLDERS = ("character", "poses", "backgrounds")
STYLES = ("story", "question", "tip", "softer", "shorter")
FONT_FILES = ("Rubik-Regular.ttf", "Rubik-Bold.ttf")

load_dotenv(APP_DIR / ".env")

# Her draft lives in her own app-data folder, so closing the window loses nothing.
DATA_DIR = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "AskMe"
DRAFT_FILE = DATA_DIR / "draft.json"
VOICE_WAV = DATA_DIR / "voice.wav"
VIDEO_FILE = DATA_DIR / "video.mp4"


def desktop_dir():
    """The real Desktop folder, also when OneDrive has moved it."""
    if sys.platform == "win32":
        import ctypes
        buf = ctypes.create_unicode_buffer(260)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 0x10, None, 0, buf) == 0 and buf.value:
            return Path(buf.value)
    return Path.home() / "Desktop"


def free_path(folder, base, ext):
    """folder/base.ext, or base (2).ext and so on, never overwriting a file."""
    path = folder / f"{base}{ext}"
    n = 2
    while path.exists():
        path = folder / f"{base} ({n}){ext}"
        n += 1
    return path


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def image_names(folder):
    return sorted(p.stem for p in (ASSETS / folder).glob("*.png"))


class Api:
    """Every public method here can be called from JS as window.pywebview.api.<name>."""

    def __init__(self):
        self._writer = make_writer(RES_DIR)
        self._video = {"state": "idle", "progress": 0.0, "seconds": 0.0}
        self._cancel = threading.Event()
        self._thread = None

    # --- voice -----------------------------------------------------------

    def voice_info(self):
        if VOICE_WAV.exists():
            return {"ready": True, "seconds": round(voice.wav_seconds(VOICE_WAV), 1)}
        return {"ready": False, "seconds": 0}

    def save_recording(self, data_url):
        """A recording made in the window (webm/opus as a data URL)."""
        _, _, b64 = data_url.partition(",")
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        raw = DATA_DIR / "recording.webm"
        raw.write_bytes(base64.b64decode(b64))
        return self._prepare_voice(raw)

    def choose_voice_file(self, label):
        """Let her pick any audio file, such as a WhatsApp voice message."""
        patterns = ";".join("*" + ext for ext in voice.AUDIO_EXTENSIONS)
        result = webview.windows[0].create_file_dialog(
            webview.FileDialog.OPEN, file_types=(f"{label} ({patterns})",))
        if not result:
            return None
        return self._prepare_voice(Path(result[0] if isinstance(result, (list, tuple)) else result))

    def _prepare_voice(self, source):
        try:
            seconds = voice.prepare_voice(source, VOICE_WAV)
            return {"ok": True, "seconds": round(seconds, 1)}
        except ValueError:
            return {"ok": False, "error": "voice_too_short"}
        except Exception as err:
            print("voice failed:", type(err).__name__, str(err)[:300])
            return {"ok": False, "error": "voice_error"}

    def get_voice_url(self):
        data = base64.b64encode(VOICE_WAV.read_bytes()).decode("ascii")
        return f"data:audio/wav;base64,{data}"

    # --- video -----------------------------------------------------------

    def start_video(self, job):
        """Start making the video in a background thread; poll video_status."""
        if self._thread and self._thread.is_alive():
            return False
        if not VOICE_WAV.exists():
            return False
        decode = lambda url: base64.b64decode(url.partition(",")[2]) if url else None
        full_job = {
            "assets": ASSETS,
            "background": job["background"] if job.get("background") in image_names("backgrounds") else "bg_plain",
            "pose": job.get("pose"),
            "voice_wav": VOICE_WAV,
            "out_mp4": VIDEO_FILE,
            "question_png": decode(job.get("question_png")),
            "captions": [{"png": decode(c["png"]), "words": int(c["words"])} for c in job.get("captions", [])],
        }
        self._cancel.clear()
        self._video = {"state": "running", "progress": 0.0, "seconds": 0.0}
        self._thread = threading.Thread(target=self._run_video, args=(full_job,), daemon=True)
        self._thread.start()
        return True

    def _run_video(self, job):
        started = time.monotonic()

        def progress(fraction):
            self._video["progress"] = round(fraction, 3)

        try:
            video_maker.make_video(job, progress, self._cancel)
            self._video["state"] = "done"
        except video_maker.Cancelled:
            self._video["state"] = "cancelled"
        except Exception as err:
            print("video failed:", type(err).__name__, str(err)[:300])
            self._video["state"] = "error"
        self._video["seconds"] = round(time.monotonic() - started, 1)
        print("video", self._video["state"], "in", self._video["seconds"], "s")

    def video_status(self):
        return dict(self._video)

    def cancel_video(self):
        self._cancel.set()
        return True

    def get_video_url(self):
        data = base64.b64encode(VIDEO_FILE.read_bytes()).decode("ascii")
        return f"data:video/mp4;base64,{data}"

    def save_video(self, base_name):
        safe = "".join(ch for ch in base_name if ch not in '<>:"/\\|?*').strip() or "video"
        path = free_path(desktop_dir(), safe, ".mp4")
        shutil.copyfile(VIDEO_FILE, path)
        return path.name

    def write_script(self, question, answer, style, previous=None):
        """Runs in pywebview's worker thread, so the window never freezes."""
        try:
            return self._writer.write_script(question, answer, style, previous)
        except Exception as err:  # never leave her without a script
            print("write_script failed:", type(err).__name__)
            script = self._writer.offline_script(question or "", answer or "", style if style in STYLES else "tip")
            return {"status": "ok", "script": script, "source": "offline", "note": "offline", "problems": []}

    def load_draft(self):
        try:
            return json.loads(DRAFT_FILE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None

    def save_draft(self, draft):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = DRAFT_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(draft, ensure_ascii=False), encoding="utf-8")
        tmp.replace(DRAFT_FILE)
        return True

    def get_startup(self):
        return {
            "strings": read_json(RES_DIR / "ui" / "strings.he.json"),
            "theme": read_json(RES_DIR / "theme.json"),
            "sample_versions": read_json(RES_DIR / "demo" / "sample_script.json")["versions"],
            "styles": list(STYLES),
            "backgrounds": image_names("backgrounds"),
            "poses": image_names("poses"),
            "ai_ready": bool(os.getenv("GEMINI_API_KEY")),
        }

    def get_font(self, file_name):
        """Return a bundled font as a data URL, so no font comes from the internet."""
        if file_name not in FONT_FILES:
            raise ValueError("bad font name")
        data = base64.b64encode((ASSETS / "fonts" / file_name).read_bytes()).decode("ascii")
        return f"data:font/ttf;base64,{data}"

    def save_png(self, data_url, base_name):
        """Save a PNG drawn in the UI to her desktop. Returns the file name."""
        prefix = "data:image/png;base64,"
        if not data_url.startswith(prefix):
            raise ValueError("not a png")
        safe = "".join(ch for ch in base_name if ch not in '<>:"/\\|?*').strip() or "post"
        path = free_path(desktop_dir(), safe, ".png")
        path.write_bytes(base64.b64decode(data_url[len(prefix):]))
        return path.name

    def get_image(self, name):
        """Return an image as a data URL. name looks like 'poses/tea'."""
        folder, _, stem = name.partition("/")
        if folder not in IMAGE_FOLDERS or not stem or "/" in stem or "\\" in stem or ".." in stem:
            raise ValueError("bad image name")
        path = ASSETS / folder / f"{stem}.png"
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:image/png;base64,{data}"


def allow_microphone():
    """Let the app's own window use the microphone without a browser popup.
    pywebview has no option for this, so we hook WebView2's permission event."""
    if sys.platform != "win32":
        return
    try:
        from webview.platforms import edgechromium
    except Exception as err:  # another backend: the page will ask instead
        print("microphone hook skipped:", type(err).__name__)
        return
    original = edgechromium.EdgeChrome.on_webview_ready

    def on_ready(self, sender, args):
        original(self, sender, args)
        if args.IsSuccess:
            sender.CoreWebView2.PermissionRequested += _grant_microphone

    edgechromium.EdgeChrome.on_webview_ready = on_ready


def _grant_microphone(sender, args):
    from Microsoft.Web.WebView2.Core import CoreWebView2PermissionKind, CoreWebView2PermissionState
    if args.PermissionKind == CoreWebView2PermissionKind.Microphone:
        args.State = CoreWebView2PermissionState.Allow


def main():
    strings = read_json(RES_DIR / "ui" / "strings.he.json")
    webview.create_window(
        strings["app_title"],
        str(RES_DIR / "ui" / "index.html"),
        js_api=Api(),
        width=1280,
        height=860,
        min_size=(900, 640),
    )
    allow_microphone()
    webview.start(debug=os.getenv("APP_DEBUG") == "1")


if __name__ == "__main__":
    main()
