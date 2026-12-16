"""Create simple placeholder art for every missing image file.

Real art can later replace any file with the same name and size, with no code
changes. Uses only the standard library, so it adds no dependency.

Run by hand:  python -m tools.make_placeholders
"""
import math
import struct
import zlib
from pathlib import Path

W, H = 1080, 1920
CLEAR = (0, 0, 0, 0)


def rgba(hex_color, alpha=255):
    h = hex_color.lstrip("#")
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)


SKIN = rgba("#E9B99A")
SKIN_DARK = rgba("#D49B7C")
BLUSH = rgba("#EFA48C")
HAIR = rgba("#2B211C")
SILVER = rgba("#C9C6C2")
TOP = rgba("#2F7F79")
GLASSES = rgba("#3A3330")
EYE = rgba("#2E2A27")
LIP = rgba("#9C4434")
MOUTH_IN = rgba("#5A1F18")
MUG = rgba("#E4572E")
BULB = rgba("#F2C94C")
GREY = rgba("#9A938A")


class Canvas:
    def __init__(self, fill=CLEAR):
        self.px = bytearray(bytes(fill) * (W * H))

    def rect(self, x0, y0, x1, y1, color):
        x0, x1 = max(0, int(x0)), min(W, int(x1))
        y0, y1 = max(0, int(y0)), min(H, int(y1))
        if x1 <= x0:
            return
        row = bytes(color) * (x1 - x0)
        for y in range(y0, y1):
            i = (y * W + x0) * 4
            self.px[i:i + len(row)] = row

    def ellipse(self, cx, cy, rx, ry, color, ring=0.0):
        """Filled ellipse. ring > 0 leaves a hole of that relative size."""
        for y in range(max(0, int(cy - ry)), min(H, int(cy + ry) + 1)):
            dy = (y - cy) / ry
            t = 1 - dy * dy
            if t < 0:
                continue
            half = rx * math.sqrt(t)
            if ring > 0 and abs(dy) < ring:
                inner = rx * ring * math.sqrt(1 - (dy / ring) ** 2)
                self.rect(cx - half, y, cx - inner, y + 1, color)
                self.rect(cx + inner, y, cx + half + 1, y + 1, color)
            else:
                self.rect(cx - half, y, cx + half + 1, y + 1, color)

    def limb(self, x0, y0, x1, y1, r, color):
        steps = max(1, int(math.hypot(x1 - x0, y1 - y0) / (r / 3)))
        for i in range(steps + 1):
            f = i / steps
            self.ellipse(x0 + (x1 - x0) * f, y0 + (y1 - y0) * f, r, r, color)

    def save(self, path):
        stride = W * 4
        raw = b"".join(
            b"\x00" + bytes(self.px[y * stride:(y + 1) * stride]) for y in range(H)
        )

        def chunk(kind, data):
            return (struct.pack(">I", len(data)) + kind + data
                    + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF))

        png = (b"\x89PNG\r\n\x1a\n"
               + chunk(b"IHDR", struct.pack(">IIBBBBB", W, H, 8, 6, 0, 0, 0))
               + chunk(b"IDAT", zlib.compress(raw, 6))
               + chunk(b"IEND", b""))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)


# --- character ---------------------------------------------------------------

HEAD_X, HEAD_Y = 540, 1000
EYES = ((465, 990), (615, 990))


def draw_hair_back(c):
    for i in range(23):
        a = math.radians(150 + i * 10)          # around the top and sides
        x = HEAD_X + 235 * math.cos(a)
        y = HEAD_Y - 20 + 265 * math.sin(a)
        c.ellipse(x, y, 82, 82, HAIR)
    for side in (-1, 1):                         # long curls down to the shoulders
        for k in range(5):
            c.ellipse(HEAD_X + side * (215 + 10 * (k % 2)), HEAD_Y + 60 + k * 70, 78, 78, HAIR)


def draw_face(c, mouth):
    c.ellipse(HEAD_X, HEAD_Y, 200, 245, SKIN)
    for x, y in EYES:
        c.ellipse(x, y, 16, 20, EYE)
        c.rect(x - 45, y - 78, x + 45, y - 66, HAIR)          # eyebrow
        c.ellipse(x, y, 64, 54, GLASSES, ring=0.86)            # glasses
    c.rect(527, 984, 553, 994, GLASSES)                        # glasses bridge
    c.ellipse(HEAD_X, 1062, 16, 11, SKIN_DARK)                 # nose
    c.ellipse(420, 1085, 34, 20, BLUSH)
    c.ellipse(660, 1085, 34, 20, BLUSH)
    for x in (418, 662):                                       # laugh lines
        c.rect(x - 2, 1040, x + 2, 1070, SKIN_DARK)
    if mouth == "closed":
        c.ellipse(HEAD_X, 1135, 50, 8, LIP)
    elif mouth == "half":
        c.ellipse(HEAD_X, 1137, 44, 20, LIP)
        c.ellipse(HEAD_X, 1139, 33, 11, MOUTH_IN)
    else:
        c.ellipse(HEAD_X, 1142, 46, 36, LIP)
        c.ellipse(HEAD_X, 1145, 35, 26, MOUTH_IN)
    # front curls and silver strands
    for x in range(380, 720, 56):
        c.ellipse(x, 775 + (x % 3) * 6, 48, 42, HAIR)
    for x, y in ((370, 830), (452, 760), (640, 770), (720, 880), (330, 1010)):
        c.ellipse(x, y, 30, 9, SILVER)


def draw_body(c):
    c.rect(488, 1180, 592, 1450, SKIN)                         # neck
    c.ellipse(HEAD_X, 1900, 390, 480, TOP)


def draw_pose(c, pose):
    if pose == "wave":
        c.limb(820, 1560, 900, 1260, 58, TOP)
        c.ellipse(905, 1180, 62, 72, SKIN)
    elif pose == "think":
        c.limb(760, 1650, 640, 1330, 58, TOP)
        c.ellipse(610, 1260, 62, 56, SKIN)
    elif pose == "listen":
        c.limb(820, 1600, 820, 1200, 58, TOP)
        c.ellipse(790, 1040, 56, 66, SKIN)
    elif pose == "tea":
        c.limb(260, 1650, 440, 1520, 58, TOP)
        c.limb(820, 1650, 640, 1520, 58, TOP)
        c.rect(470, 1420, 610, 1580, MUG)
        c.ellipse(635, 1495, 38, 44, MUG, ring=0.55)
        c.ellipse(440, 1510, 50, 46, SKIN)
        c.ellipse(640, 1510, 50, 46, SKIN)
    elif pose == "idea":
        c.limb(820, 1560, 880, 1250, 58, TOP)
        c.ellipse(885, 1180, 50, 62, SKIN)
        c.ellipse(860, 640, 78, 88, BULB)
        c.rect(830, 720, 890, 780, GREY)
    elif pose == "invite":
        c.limb(250, 1620, 170, 1480, 58, TOP)
        c.limb(830, 1620, 910, 1480, 58, TOP)
        c.ellipse(160, 1420, 62, 56, SKIN)
        c.ellipse(920, 1420, 62, 56, SKIN)


def character(mouth="closed", pose=None):
    c = Canvas()
    draw_hair_back(c)
    draw_body(c)
    draw_face(c, mouth)
    draw_pose(c, pose)
    return c


def blink():
    """Overlay with only closed eyelids, aligned with every character image."""
    c = Canvas()
    for x, y in EYES:
        c.ellipse(x, y, 26, 28, SKIN)
        c.rect(x - 22, y + 2, x + 22, y + 8, EYE)
    return c


# --- backgrounds -------------------------------------------------------------

def bg_plain():
    return Canvas(rgba("#FBF4E9"))


def bg_room():
    c = Canvas(rgba("#CFDAD0"))
    c.rect(0, 1380, W, H, rgba("#D9D2C7"))                     # floor
    c.rect(120, 260, 540, 800, rgba("#FBF4E9"))                # window
    c.rect(120, 520, 540, 540, rgba("#D9D2C7"))
    c.rect(320, 260, 340, 800, rgba("#D9D2C7"))
    c.rect(700, 620, 1000, 640, rgba("#A9B8AC"))               # shelf
    c.ellipse(760, 580, 34, 40, rgba("#E4572E"))               # small vase
    c.ellipse(900, 560, 50, 60, rgba("#2F7F79"))               # plant
    return c


def bg_accent():
    c = Canvas(rgba("#FBF4E9"))
    c.ellipse(940, 260, 460, 460, rgba("#F6C9B8"))
    c.ellipse(100, 1700, 420, 420, rgba("#CFDAD0"))
    return c


def all_images():
    images = {
        "character/mouth_closed.png": lambda: character("closed"),
        "character/mouth_half.png": lambda: character("half"),
        "character/mouth_open.png": lambda: character("open"),
        "character/blink.png": blink,
        "backgrounds/bg_plain.png": bg_plain,
        "backgrounds/bg_room.png": bg_room,
        "backgrounds/bg_accent.png": bg_accent,
    }
    for pose in ("wave", "think", "listen", "tea", "idea", "invite"):
        images[f"poses/{pose}.png"] = lambda p=pose: character("closed", p)
    return images


def ensure_placeholders(assets_dir):
    """Create only the images that are missing. Returns the created names."""
    created = []
    for name, make in all_images().items():
        path = Path(assets_dir) / name
        if not path.exists():
            make().save(path)
            created.append(name)
    return created


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent / "assets"
    made = ensure_placeholders(root)
    print("Created:", ", ".join(made) if made else "nothing, all images exist")
