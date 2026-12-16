"""Ask Me: opens the app window and exposes Python functions to the UI."""
import base64
import json
import os
import sys
from pathlib import Path

import webview
from dotenv import load_dotenv

from tools.make_placeholders import ensure_placeholders

FROZEN = getattr(sys, "frozen", False)
# APP_DIR: where the .exe (or main.py) lives. .env is read from here, never bundled.
APP_DIR = Path(sys.executable).parent if FROZEN else Path(__file__).resolve().parent
# RES_DIR: bundled read-only resources (ui, assets, json files).
RES_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
ASSETS = RES_DIR / "assets"
IMAGE_FOLDERS = ("character", "poses", "backgrounds")
STYLES = ("story", "question", "tip", "softer", "shorter")

load_dotenv(APP_DIR / ".env")


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def image_names(folder):
    return sorted(p.stem for p in (ASSETS / folder).glob("*.png"))


class Api:
    """Every public method here can be called from JS as window.pywebview.api.<name>."""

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

    def get_image(self, name):
        """Return an image as a data URL. name looks like 'poses/tea'."""
        folder, _, stem = name.partition("/")
        if folder not in IMAGE_FOLDERS or not stem or "/" in stem or "\\" in stem or ".." in stem:
            raise ValueError("bad image name")
        path = ASSETS / folder / f"{stem}.png"
        data = base64.b64encode(path.read_bytes()).decode("ascii")
        return f"data:image/png;base64,{data}"


def main():
    ensure_placeholders(ASSETS)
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
