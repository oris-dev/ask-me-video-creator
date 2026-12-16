"""Turn the raw art into app-ready images. The raw files are never changed.

Reads   assets/character_photos/pose1..16.png   (green screen, 1512x2688)
        assets/background/*.png                 (1512x2688)
Writes  assets/character/<set>_<state>.png      talking sets, 1080x1920 RGBA
        assets/poses/<name>.png                 single poses, 1080x1920 RGBA
        assets/backgrounds/bg_<name>.png        1080x1920 RGB

Steps: remove the corner sparkle watermark by reversing its white overlay,
remove the green, and for talking sets paste only the mouth (or eyes) of each
variant onto the base frame, so hair and body never shimmer between frames.

Run by hand:  .venv\\Scripts\\python -m tools.process_art
"""
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
RAW_CHAR = ROOT / "assets" / "character_photos"
RAW_BG = ROOT / "assets" / "background"
OUT_CHAR = ROOT / "assets" / "character"
OUT_POSES = ROOT / "assets" / "poses"
OUT_BG = ROOT / "assets" / "backgrounds"
OUT_SIZE = (1080, 1920)

# Talking sets: raw pose numbers for closed / half / open mouth and blink.
SETS = {
    "plain": {"closed": 10, "half": 9, "open": 8, "blink": 7},
    "tea": {"closed": 3, "half": 11, "open": 12, "blink": 13},
    "idea": {"closed": 2, "half": 14, "open": 15, "blink": 16},
}
# Single poses for the image post (and for the pose the script asks for).
POSES = {"invite": 1, "idea": 2, "tea": 3, "heart": 4, "think": 5, "wave": 6, "listen": 10}
BACKGROUNDS = {"flowers1": "bg_plain", "flowers2": "bg_accent", "house": "bg_room"}

# Watermark: a white sparkle with soft alpha, same place in every raw image.
WM_BOX = (2518, 2634, 1342, 1458)  # y0, y1, x0, x1
WM_REFERENCE = "flowers2.png"      # flat coral area, used to measure the alpha
EYE_MOUTH_SPLIT_Y = 1430           # raw pixels: above = eyes, below = mouth


def load(path):
    return np.asarray(Image.open(path).convert("RGB")).astype(np.float32)


def measure_watermark_alpha():
    y0, y1, x0, x1 = WM_BOX
    patch = load(RAW_BG / WM_REFERENCE)[y0:y1, x0:x1]
    ring = np.concatenate([patch[:6].reshape(-1, 3), patch[-6:].reshape(-1, 3),
                           patch[:, :6].reshape(-1, 3), patch[:, -6:].reshape(-1, 3)])
    bg = np.median(ring, axis=0)
    # Blue and green have the most room above the coral, so they measure best.
    a_b = (patch[:, :, 2] - bg[2]) / (255 - bg[2])
    a_g = (patch[:, :, 1] - bg[1]) / (255 - bg[1])
    alpha = np.clip((a_b + a_g) / 2, 0, 0.9)
    alpha[alpha < 0.02] = 0
    return alpha


def remove_watermark(img, alpha):
    y0, y1, x0, x1 = WM_BOX
    a = alpha[..., None]
    patch = img[y0:y1, x0:x1]
    img[y0:y1, x0:x1] = np.clip((patch - a * 255) / (1 - a), 0, 255)
    return img


def key_green(img):
    """Return RGBA: alpha from how much greener than red/blue a pixel is."""
    r, g, b = img[:, :, 0], img[:, :, 1], img[:, :, 2]
    excess = g - np.maximum(r, b)
    alpha = 1 - np.clip((excess - 30) / (110 - 30), 0, 1)
    out = img.copy()
    # Despill: edge pixels keep no more green than their red/blue allow.
    out[:, :, 1] = np.minimum(g, np.maximum(r, b) + 8)
    return np.dstack([out, alpha * 255])


def soft_mask(diff, keep, grow=31, blur=18):
    """Feathered mask around the changed pixels inside 'keep'."""
    m = Image.fromarray(((diff & keep) * 255).astype(np.uint8))
    m = m.filter(ImageFilter.MaxFilter(grow)).filter(ImageFilter.GaussianBlur(blur))
    return np.asarray(m).astype(np.float32)[..., None] / 255


def to_png(arr, path, mode):
    im = Image.fromarray(np.clip(arr, 0, 255).round().astype(np.uint8), mode)
    im.resize(OUT_SIZE, Image.LANCZOS).save(path, optimize=True)
    print("wrote", path.relative_to(ROOT))


def raw_pose(n, alpha):
    return remove_watermark(load(RAW_CHAR / f"pose{n}.png"), alpha)


def main():
    for d in (OUT_CHAR, OUT_POSES, OUT_BG):
        d.mkdir(parents=True, exist_ok=True)
    alpha = measure_watermark_alpha()

    h = load(RAW_CHAR / "pose1.png").shape[0]
    rows = np.arange(h)[:, None]
    eyes_area = rows < EYE_MOUTH_SPLIT_Y
    mouth_area = ~eyes_area

    for name, frames in SETS.items():
        base = raw_pose(frames["closed"], alpha)
        variants = {k: raw_pose(n, alpha) for k, n in frames.items() if k != "closed"}
        changed = {k: np.abs(v - base).sum(axis=2) > 60 for k, v in variants.items()}
        # One mouth mask for half and open, so both cover the same face area.
        mouth = soft_mask(changed["half"] | changed["open"], mouth_area)
        eyes = soft_mask(changed["blink"], eyes_area)
        to_png(key_green(base), OUT_CHAR / f"{name}_closed.png", "RGBA")
        for k, v in variants.items():
            m = eyes if k == "blink" else mouth
            to_png(key_green(base * (1 - m) + v * m), OUT_CHAR / f"{name}_{k}.png", "RGBA")

    for name, n in POSES.items():
        to_png(key_green(raw_pose(n, alpha)), OUT_POSES / f"{name}.png", "RGBA")

    for raw, name in BACKGROUNDS.items():
        img = remove_watermark(load(RAW_BG / f"{raw}.png"), alpha)
        to_png(img, OUT_BG / f"{name}.png", "RGB")


if __name__ == "__main__":
    main()
