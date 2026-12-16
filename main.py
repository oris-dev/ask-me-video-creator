"""Ask Me: opens the app window and exposes Python functions to the UI."""
import base64
import json
import os
import sys
from pathlib import Path

import webview
from dotenv import load_dotenv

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
    webview.start(debug=os.getenv("APP_DEBUG") == "1")


if __name__ == "__main__":
    main()
