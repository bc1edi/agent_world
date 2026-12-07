"""Building-styled room interiors, live weather/sky windows, nighttime glow, and furniture interactions.

Designed for 480x320 @ 20 FPS on Raspberry Pi 4:
- Static room backdrops, radial glow sprites, and furniture sprites are pre-rendered and cached.
- Live weather windows and ambient micro-animations touch only small visible regions per frame.
"""

from dataclasses import dataclass, field
import math
import random
import time
import zlib

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from materialize import GONE_SECONDS, HOLOGRAM_SECONDS, burn, hologram
from sun import TWILIGHT_STEPS
from weather import FLASH_PERIOD_SECONDS, FLASH_SECONDS

WIDTH, HEIGHT = 480, 320
HEADER_HEIGHT = 24
GROUND_Y = 292
EXIT_X = 60
PIXEL_SCALE = 2

ROOM_SLOT = 132
ROOM_FIRST_X = 214
STAND_BESIDE = 66
ROOM_HOME_X = 130
PENDING_EFFECT_SECONDS = 120
REPEATED_CHANGE_SECONDS = 15

INK_STRONG = (20, 19, 14)
PAPER = (247, 247, 244)
MUTED = (90, 88, 82)
ACCENT = (245, 78, 0)
MASCOT = (44, 201, 126)
MASCOT_HI = (128, 237, 183)
MASCOT_SHADE = (31, 138, 101)
WARNING = (255, 200, 0)
DESTRUCTIVE = (180, 35, 24)
NEON_CYAN = (110, 220, 245)
NEON_MAGENTA = (255, 70, 170)

OBJECT_COLORS = [ACCENT, MASCOT, NEON_CYAN, WARNING, NEON_MAGENTA, (150, 90, 220), (20, 150, 190)]

# Legacy default themes kept for compatibility with external callers.
ROOM_THEMES = {
    "light": {
        "wall": (238, 234, 224), "wainscot": (220, 210, 192), "trim": (176, 160, 136),
        "floor": (196, 160, 118), "plank": (176, 140, 100),
        "window_sky": (206, 226, 238), "window_city": (170, 186, 204), "lamp_cord": (90, 88, 82),
    },
    "dark": {
        "wall": (34, 30, 54), "wainscot": (26, 22, 42), "trim": (60, 54, 90),
        "floor": (54, 40, 34), "plank": (42, 30, 26),
        "window_sky": (24, 30, 70), "window_city": (40, 50, 96), "lamp_cord": (90, 90, 120),
    },
}

ARCHETYPE_BADGES = {
    "project": "DEV LAB",
    "gallery": "GALLERY",
    "cinema": "CINEMA",
    "library": "LIBRARY",
    "music": "AUDIO LAB",
    "market": "MARKET",
    "studio": "3D STUDIO",
    "warehouse": "DEPOT",
    "vault": "VAULT",
    "folder": "LOFT",
}

DOOR_STYLES = {
    "project": "sliding",
    "studio": "sliding",
    "vault": "sliding",
    "library": "arch",
    "gallery": "arch",
    "cinema": "curtain",
    "warehouse": "industrial",
    "market": "industrial",
    "folder": "standard",
    "music": "standard",
}

WINDOW_KINDS = {
    "project": "industrial",
    "gallery": "tall",
    "cinema": "none",
    "library": "arch",
    "music": "control",
    "market": "wide",
    "studio": "industrial",
    "warehouse": "clerestory",
    "vault": "none",
    "folder": "residential",
}

# Curated high-contrast light (day) and dark (night) palettes per archetype.
ARCHETYPE_PALETTES = {
    "project": {
        "light": {
            "wall": (226, 232, 238), "wall_alt": (212, 220, 230), "wainscot": (192, 202, 214),
            "trim": (118, 134, 152), "floor": (176, 184, 196), "floor_alt": (160, 170, 184),
            "accent": ACCENT, "accent2": (24, 152, 194), "lamp": (236, 250, 255),
            "lamp_glow": (120, 220, 255), "frame": (84, 96, 114), "panel": (184, 194, 208),
        },
        "dark": {
            "wall": (22, 28, 44), "wall_alt": (28, 36, 56), "wainscot": (16, 22, 36),
            "trim": (58, 94, 126), "floor": (26, 32, 48), "floor_alt": (18, 24, 38),
            "accent": NEON_CYAN, "accent2": ACCENT, "lamp": (185, 242, 255),
            "lamp_glow": (90, 210, 250), "frame": (52, 74, 102), "panel": (32, 42, 66),
        },
    },
    "gallery": {
        "light": {
            "wall": (244, 241, 234), "wall_alt": (235, 231, 222), "wainscot": (226, 220, 210),
            "trim": (168, 158, 144), "floor": (204, 198, 188), "floor_alt": (188, 182, 172),
            "accent": (184, 62, 146), "accent2": (208, 170, 92), "lamp": (255, 248, 228),
            "lamp_glow": (255, 228, 168), "frame": (124, 114, 102), "panel": (232, 226, 216),
        },
        "dark": {
            "wall": (34, 24, 46), "wall_alt": (42, 30, 56), "wainscot": (24, 16, 36),
            "trim": (98, 70, 128), "floor": (40, 32, 52), "floor_alt": (30, 24, 42),
            "accent": NEON_MAGENTA, "accent2": (214, 178, 108), "lamp": (255, 240, 206),
            "lamp_glow": (255, 212, 146), "frame": (84, 60, 108), "panel": (46, 34, 62),
        },
    },
    "cinema": {
        "light": {
            "wall": (118, 42, 58), "wall_alt": (98, 32, 48), "wainscot": (74, 24, 36),
            "trim": (198, 152, 64), "floor": (70, 34, 44), "floor_alt": (56, 26, 36),
            "accent": WARNING, "accent2": (245, 112, 52), "lamp": (255, 218, 116),
            "lamp_glow": (255, 184, 78), "frame": (156, 114, 42), "panel": (86, 28, 42),
        },
        "dark": {
            "wall": (46, 14, 26), "wall_alt": (36, 10, 20), "wainscot": (28, 8, 16),
            "trim": (158, 110, 36), "floor": (32, 14, 22), "floor_alt": (22, 10, 16),
            "accent": WARNING, "accent2": (255, 110, 60), "lamp": (255, 204, 96),
            "lamp_glow": (255, 168, 60), "frame": (128, 86, 28), "panel": (56, 18, 32),
        },
    },
    "library": {
        "light": {
            "wall": (236, 226, 204), "wall_alt": (222, 210, 186), "wainscot": (146, 104, 66),
            "trim": (106, 72, 42), "floor": (176, 134, 88), "floor_alt": (156, 114, 72),
            "accent": MASCOT_SHADE, "accent2": (198, 160, 64), "lamp": (255, 232, 164),
            "lamp_glow": (255, 202, 108), "frame": (102, 68, 40), "panel": (166, 120, 78),
        },
        "dark": {
            "wall": (38, 30, 28), "wall_alt": (48, 38, 34), "wainscot": (62, 40, 26),
            "trim": (118, 86, 46), "floor": (54, 36, 24), "floor_alt": (40, 26, 18),
            "accent": MASCOT, "accent2": (212, 174, 74), "lamp": (255, 224, 138),
            "lamp_glow": (255, 192, 92), "frame": (92, 62, 34), "panel": (74, 48, 30),
        },
    },
    "music": {
        "light": {
            "wall": (74, 72, 94), "wall_alt": (60, 58, 78), "wainscot": (50, 48, 68),
            "trim": (104, 110, 140), "floor": (86, 84, 102), "floor_alt": (70, 68, 86),
            "accent": NEON_CYAN, "accent2": NEON_MAGENTA, "lamp": (184, 242, 255),
            "lamp_glow": (110, 220, 245), "frame": (42, 42, 58), "panel": (56, 54, 74),
        },
        "dark": {
            "wall": (20, 16, 36), "wall_alt": (28, 22, 48), "wainscot": (14, 12, 26),
            "trim": (58, 64, 106), "floor": (22, 20, 38), "floor_alt": (16, 14, 28),
            "accent": NEON_CYAN, "accent2": NEON_MAGENTA, "lamp": (140, 236, 255),
            "lamp_glow": (110, 220, 245), "frame": (44, 48, 82), "panel": (26, 22, 46),
        },
    },
    "market": {
        "light": {
            "wall": (232, 206, 184), "wall_alt": (212, 176, 148), "wainscot": (184, 136, 100),
            "trim": (140, 90, 58), "floor": (196, 188, 174), "floor_alt": (176, 168, 154),
            "accent": ACCENT, "accent2": WARNING, "lamp": (255, 226, 136),
            "lamp_glow": (255, 198, 94), "frame": (118, 76, 48), "panel": (202, 162, 128),
        },
        "dark": {
            "wall": (52, 34, 28), "wall_alt": (64, 42, 34), "wainscot": (40, 24, 20),
            "trim": (122, 74, 46), "floor": (46, 40, 38), "floor_alt": (36, 30, 28),
            "accent": (245, 98, 26), "accent2": WARNING, "lamp": (255, 218, 120),
            "lamp_glow": (255, 182, 78), "frame": (94, 58, 36), "panel": (60, 38, 30),
        },
    },
    "studio": {
        "light": {
            "wall": (210, 234, 234), "wall_alt": (192, 220, 222), "wainscot": (168, 202, 206),
            "trim": (66, 134, 138), "floor": (184, 196, 198), "floor_alt": (166, 180, 184),
            "accent": MASCOT_SHADE, "accent2": (44, 174, 194), "lamp": (222, 255, 244),
            "lamp_glow": (128, 237, 183), "frame": (52, 104, 110), "panel": (182, 212, 214),
        },
        "dark": {
            "wall": (16, 38, 46), "wall_alt": (22, 48, 58), "wainscot": (12, 28, 36),
            "trim": (44, 126, 132), "floor": (20, 36, 44), "floor_alt": (14, 26, 34),
            "accent": MASCOT, "accent2": NEON_CYAN, "lamp": (176, 250, 224),
            "lamp_glow": (70, 220, 165), "frame": (34, 92, 98), "panel": (22, 50, 60),
        },
    },
    "warehouse": {
        "light": {
            "wall": (204, 210, 216), "wall_alt": (188, 194, 202), "wainscot": (152, 158, 168),
            "trim": (88, 96, 108), "floor": (168, 170, 174), "floor_alt": (150, 154, 160),
            "accent": WARNING, "accent2": (72, 136, 172), "lamp": (236, 248, 255),
            "lamp_glow": (198, 230, 255), "frame": (74, 82, 94), "panel": (172, 178, 188),
        },
        "dark": {
            "wall": (26, 30, 44), "wall_alt": (34, 38, 54), "wainscot": (20, 24, 36),
            "trim": (72, 82, 108), "floor": (30, 34, 44), "floor_alt": (22, 26, 34),
            "accent": WARNING, "accent2": (80, 162, 204), "lamp": (210, 236, 255),
            "lamp_glow": (168, 214, 250), "frame": (56, 66, 90), "panel": (34, 40, 58),
        },
    },
    "vault": {
        "light": {
            "wall": (176, 182, 194), "wall_alt": (158, 164, 178), "wainscot": (132, 138, 152),
            "trim": (80, 86, 100), "floor": (146, 152, 164), "floor_alt": (128, 134, 146),
            "accent": (234, 174, 18), "accent2": MASCOT, "lamp": (255, 224, 130),
            "lamp_glow": (255, 194, 70), "frame": (64, 70, 84), "panel": (148, 154, 168),
        },
        "dark": {
            "wall": (26, 28, 38), "wall_alt": (34, 38, 50), "wainscot": (18, 20, 28),
            "trim": (74, 80, 98), "floor": (24, 26, 36), "floor_alt": (18, 20, 28),
            "accent": WARNING, "accent2": MASCOT, "lamp": (255, 210, 100),
            "lamp_glow": (255, 180, 52), "frame": (56, 60, 76), "panel": (36, 40, 54),
        },
    },
    "folder": {
        "light": {
            "wall": (240, 235, 224), "wall_alt": (232, 226, 212), "wainscot": (220, 210, 192),
            "trim": (174, 156, 132), "floor": (196, 160, 118), "floor_alt": (176, 140, 100),
            "accent": ACCENT, "accent2": MASCOT_SHADE, "lamp": (255, 232, 160),
            "lamp_glow": (255, 205, 118), "frame": (144, 126, 104), "panel": (226, 218, 202),
        },
        "dark": {
            "wall": (34, 30, 52), "wall_alt": (40, 36, 62), "wainscot": (26, 22, 42),
            "trim": (66, 60, 96), "floor": (54, 40, 34), "floor_alt": (42, 30, 26),
            "accent": (245, 106, 36), "accent2": NEON_CYAN, "lamp": (255, 216, 124),
            "lamp_glow": (255, 188, 92), "frame": (58, 54, 88), "panel": (42, 38, 66),
        },
    },
}

SUBFOLDER_ROLES = {
    "core": frozenset({"src", "pi", "app", "core", "lib", "pkg", "engine"}),
    "tests": frozenset({"test", "tests", "spec", "qa"}),
    "docs": frozenset({"doc", "docs", "notes", "wiki"}),
    "assets": frozenset({"asset", "assets", "sprite", "sprites", "img", "images", "clips", "media"}),
    "ops": frozenset({"hook", "hooks", "adapter", "adapters", "api", "tool", "tools", "script", "scripts"}),
}

ARCHETYPE_PROP_POOLS = {
    "project": ("whiteboard", "coffee_machine", "wall_clock", "potted_plant"),
    "gallery": ("framed_print", "potted_plant", "wall_clock"),
    "cinema": ("framed_print", "coffee_machine"),
    "library": ("wall_clock", "potted_plant", "windowsill_cat", "framed_print"),
    "music": ("wall_clock", "coffee_machine", "framed_print"),
    "market": ("potted_plant", "wall_clock", "coffee_machine"),
    "studio": ("whiteboard", "potted_plant", "coffee_machine", "wall_clock"),
    "warehouse": ("wall_clock", "whiteboard", "coffee_machine"),
    "vault": ("wall_clock", "whiteboard"),
    "folder": ("potted_plant", "wall_clock", "coffee_machine", "framed_print", "windowsill_cat", "whiteboard"),
}

_FONT_CACHE = {}


def _get_font(size=9, bold=True):
    key = (size, bold)
    if key not in _FONT_CACHE:
        name = "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf"
        try:
            _FONT_CACHE[key] = ImageFont.truetype(f"/usr/share/fonts/truetype/dejavu/{name}", size)
        except OSError:
            _FONT_CACHE[key] = ImageFont.load_default()
    return _FONT_CACHE[key]


def _clamp_rgb(color, shift=(0, 0, 0)):
    return (
        max(0, min(255, int(color[0] + shift[0]))),
        max(0, min(255, int(color[1] + shift[1]))),
        max(0, min(255, int(color[2] + shift[2]))),
    )


def _blend(c1, c2, t):
    t = max(0.0, min(1.0, float(t)))
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def is_file_name(name):
    return "." in name.strip(".") or name == "file protetto"


def scaled(image, factor=PIXEL_SCALE):
    return image.resize((image.width * factor, image.height * factor), Image.NEAREST)


def subfolder_role(name):
    """Map safe public subfolder names to a semantic room accent role, or None."""
    key = (name or "").strip().lower()
    for role, names in SUBFOLDER_ROLES.items():
        if key in names:
            return role
    return None


@dataclass(frozen=True)
class RoomStyle:
    archetype: str
    badge: str
    role: str
    depth: int
    floor_label: str
    has_skylight: bool
    door_style: str
    window_kind: str
    accent_color: tuple
    seed: int
    tint: tuple
    props: tuple

    def palette(self, daylight=True):
        base = ARCHETYPE_PALETTES.get(self.archetype, ARCHETYPE_PALETTES["folder"])
        raw = base["light" if daylight else "dark"]
        tinted = dict(raw)
        for key in ("wall", "wall_alt", "wainscot", "floor", "floor_alt", "panel"):
            tinted[key] = _clamp_rgb(raw[key], self.tint)
        return tinted


def _node_archetype(node):
    if not isinstance(node, dict):
        return None
    building_type = node.get("t")
    if building_type in ARCHETYPE_BADGES:
        return building_type
    kind = node.get("k")
    if kind in ("vault", "warehouse", "project"):
        return kind
    return None


def resolve_room_style(path, world_map=None):
    """Resolve visual archetype, semantic role, floor depth, and deterministic props for a room path."""
    parts = tuple(path) if path else ()
    root_node = world_map.node((parts[0],)) if (world_map is not None and parts) else None
    cur_node = world_map.node(parts) if (world_map is not None and parts) else None

    archetype = _node_archetype(root_node) or "folder"
    if cur_node is not None:
        cur_type = cur_node.get("t")
        cur_kind = cur_node.get("k")
        if cur_type in ARCHETYPE_BADGES:
            archetype = cur_type
        elif cur_kind in ("vault", "warehouse", "project"):
            archetype = cur_kind

    depth = max(1, len(parts))
    role = subfolder_role(parts[-1]) if parts else None
    seed = zlib.crc32("/".join(parts).encode("utf-8")) & 0xFFFFFFFF
    rng = random.Random(seed)
    tint = (rng.randint(-6, 6), rng.randint(-6, 6), rng.randint(-6, 6))

    pool = list(ARCHETYPE_PROP_POOLS.get(archetype, ARCHETYPE_PROP_POOLS["folder"]))
    rng.shuffle(pool)
    count = min(len(pool), 2 + (seed % 2))
    props = tuple(pool[:count])

    accent_color = ARCHETYPE_PALETTES[archetype]["light"]["accent"]
    return RoomStyle(
        archetype=archetype,
        badge=ARCHETYPE_BADGES[archetype],
        role=role,
        depth=depth,
        floor_label=f"F{depth}",
        has_skylight=depth >= 4,
        door_style=DOOR_STYLES[archetype],
        window_kind=WINDOW_KINDS[archetype],
        accent_color=accent_color,
        seed=seed,
        tint=tint,
        props=props,
    )


class NightGlow:
    """Pre-rendered radial RGBA glow sprites cached once for cheap nighttime compositing."""

    def __init__(self):
        self._cache = {}

    def radial(self, width, height, color, max_alpha=54, power=2.0):
        key = ("radial", width, height, color, max_alpha, power)
        if key not in self._cache:
            yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
            nx = (xx - (width - 1) / 2.0) / max(1.0, width / 2.0)
            ny = (yy - (height - 1) / 2.0) / max(1.0, height / 2.0)
            dist = np.sqrt(nx * nx + ny * ny)
            falloff = np.clip(1.0 - dist, 0.0, 1.0) ** power
            alpha = (falloff * max_alpha).astype(np.uint8)
            rgba = np.empty((height, width, 4), dtype=np.uint8)
            rgba[..., 0] = color[0]
            rgba[..., 1] = color[1]
            rgba[..., 2] = color[2]
            rgba[..., 3] = alpha
            self._cache[key] = Image.fromarray(rgba, "RGBA")
        return self._cache[key]

    def cone(self, width, height, color, max_alpha=36):
        key = ("cone", width, height, color, max_alpha)
        if key not in self._cache:
            yy, xx = np.mgrid[0:height, 0:width].astype(np.float32)
            ny = yy / max(1.0, height - 1.0)
            half_span = 0.14 + 0.36 * ny
            nx = np.abs(xx / max(1.0, width - 1.0) - 0.5)
            inside = np.clip(1.0 - nx / np.maximum(0.01, half_span), 0.0, 1.0)
            vertical = (1.0 - ny) ** 1.15
            alpha = (inside * vertical * max_alpha).astype(np.uint8)
            rgba = np.empty((height, width, 4), dtype=np.uint8)
            rgba[..., 0] = color[0]
            rgba[..., 1] = color[1]
            rgba[..., 2] = color[2]
            rgba[..., 3] = alpha
            self._cache[key] = Image.fromarray(rgba, "RGBA")
        return self._cache[key]

    def trapezoid(self, width, height, color, max_alpha=64):
        key = ("trap", width, height, color, max_alpha)
        if key not in self._cache:
            img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            inset = width // 5
            d.polygon(
                [(inset, 0), (width - inset, 0), (width - 1, height - 1), (0, height - 1)],
                fill=color + (max_alpha,),
            )
            self._cache[key] = img
        return self._cache[key]

    @staticmethod
    def blit(view, sprite, center_x, center_y):
        left = int(center_x - sprite.width // 2)
        top = int(center_y - sprite.height // 2)
        sx0 = max(0, -left)
        sy0 = max(0, -top)
        sx1 = min(sprite.width, view.width - left)
        sy1 = min(sprite.height, view.height - top)
        if sx1 <= sx0 or sy1 <= sy0:
            return
        dx, dy = max(0, left), max(0, top)
        view.alpha_composite(sprite, (dx, dy), (sx0, sy0, sx1, sy1))


NIGHT_GLOW = NightGlow()


def _lightning_strength(now):
    bucket = int(now // FLASH_PERIOD_SECONDS)
    start = bucket * FLASH_PERIOD_SECONDS + (zlib.crc32(str(bucket).encode()) % 5000) / 1000.0
    age = now - start
    return max(0.0, 1.0 - age / FLASH_SECONDS) if 0.0 <= age < FLASH_SECONDS else 0.0


def _window_layout_for_width(style, total_width):
    """Deterministic window rects (world coords) matching the static backdrop."""
    kind = style.window_kind
    rects = []
    if kind == "none":
        return rects
    if kind == "control":
        spacing = 340
        for x in range(180, total_width - 80, spacing):
            rects.append((x - 62, 74, x + 62, 162, kind))
        return rects
    if kind == "clerestory":
        spacing = 240
        for x in range(150, total_width - 60, spacing):
            rects.append((x - 44, 52, x + 44, 96, kind))
        return rects
    if kind == "wide":
        spacing = 310
        for x in range(170, total_width - 70, spacing):
            rects.append((x - 54, 62, x + 54, 146, kind))
        return rects
    if kind == "tall":
        spacing = 330
        for x in range(185, total_width - 70, spacing):
            rects.append((x - 36, 56, x + 36, 174, kind))
        return rects
    if kind == "arch":
        spacing = 310
        for x in range(175, total_width - 70, spacing):
            rects.append((x - 40, 56, x + 40, 170, kind))
        return rects
    if kind == "industrial":
        spacing = 290
        for x in range(165, total_width - 65, spacing):
            rects.append((x - 46, 56, x + 46, 168, kind))
        return rects
    # residential (folder/loft)
    spacing = 300
    for x in range(165, total_width - 65, spacing):
        rects.append((x - 42, 62, x + 42, 164, kind))
    return rects


def _skylight_layout_for_width(style, total_width):
    if not style.has_skylight:
        return []
    rects = []
    for x in range(110, total_width - 60, 220):
        rects.append((x - 54, HEADER_HEIGHT + 3, x + 54, HEADER_HEIGHT + 17))
    return rects


def _sky_colors(daylight, twilight_step, weather_condition, flash_strength):
    if daylight:
        top = (176, 214, 238)
        bot = (224, 238, 246)
        city = (150, 170, 192)
        if twilight_step and twilight_step > 0:
            p = min(1.0, twilight_step / max(1, TWILIGHT_STEPS))
            if p < 0.55:
                k = p / 0.55
                top = _blend(top, (180, 128, 138), k)
                bot = _blend(bot, (248, 174, 108), k)
                city = _blend(city, (118, 92, 114), k)
            else:
                k = (p - 0.55) / 0.45
                top = _blend((180, 128, 138), (44, 42, 92), k)
                bot = _blend((248, 174, 108), (112, 74, 118), k)
                city = _blend((118, 92, 114), (48, 46, 86), k)
    else:
        top = (14, 20, 52)
        bot = (30, 42, 86)
        city = (20, 26, 56)

    if weather_condition in ("clouds", "rain", "thunder"):
        tint = (126, 138, 156) if daylight else (18, 22, 42)
        amt = 0.35 if weather_condition == "clouds" else (0.58 if weather_condition == "rain" else 0.72)
        top = _blend(top, tint, amt)
        bot = _blend(bot, tint, amt)
    elif weather_condition == "fog":
        fog = (224, 230, 236) if daylight else (66, 74, 104)
        top = _blend(top, fog, 0.72)
        bot = _blend(bot, fog, 0.78)
        city = _blend(city, fog, 0.55)
    elif weather_condition == "snow":
        snow = (198, 210, 226) if daylight else (36, 44, 72)
        top = _blend(top, snow, 0.42)
        bot = _blend(bot, snow, 0.48)

    if flash_strength > 0.01:
        top = _blend(top, (236, 244, 255), min(0.85, flash_strength * 0.85))
        bot = _blend(bot, (248, 252, 255), min(0.9, flash_strength * 0.9))
    return top, bot, city


def _draw_mullions(draw, x0, y0, x1, y1, kind, frame_color, wall_color):
    cx = (x0 + x1) // 2
    cy = (y0 + y1) // 2
    if kind == "arch":
        # Mask top corners back into wall color to form an arch
        arch_h = min(28, (x1 - x0) // 2)
        draw.pieslice([x0 - 2, y0 - 2, x1 + 2, y0 + arch_h * 2], 180, 360, fill=None, outline=frame_color, width=3)
        # Clean corner spandrels
        steps = 8
        rx = (x1 - x0) / 2.0
        for i in range(steps):
            ty = y0 + int(arch_h * i / steps)
            dy = arch_h - (ty - y0)
            span = math.sqrt(max(0.0, 1.0 - (dy / max(1.0, arch_h)) ** 2)) * rx
            lx = int(cx - span)
            rx_edge = int(cx + span)
            if lx > x0:
                draw.rectangle([x0, ty, lx, ty + max(1, arch_h // steps + 1)], fill=wall_color)
            if rx_edge < x1:
                draw.rectangle([rx_edge, ty, x1, ty + max(1, arch_h // steps + 1)], fill=wall_color)
        draw.arc([x0, y0, x1, y0 + arch_h * 2], 180, 360, fill=frame_color, width=3)
        draw.line([x0, y0 + arch_h, x0, y1], fill=frame_color, width=3)
        draw.line([x1, y0 + arch_h, x1, y1], fill=frame_color, width=3)
        draw.line([x0 - 3, y1, x1 + 3, y1], fill=frame_color, width=4)
        draw.line([cx, y0 + 2, cx, y1], fill=frame_color, width=2)
        draw.line([x0 + 2, cy + 6, x1 - 2, cy + 6], fill=frame_color, width=2)
    elif kind == "industrial":
        draw.rectangle([x0 - 2, y0 - 2, x1 + 2, y1 + 2], outline=frame_color, width=3)
        draw.line([cx, y0, cx, y1], fill=frame_color, width=2)
        third = (y1 - y0) // 3
        draw.line([x0, y0 + third, x1, y0 + third], fill=frame_color, width=2)
        draw.line([x0, y0 + third * 2, x1, y0 + third * 2], fill=frame_color, width=2)
    elif kind == "tall":
        draw.rectangle([x0 - 2, y0 - 2, x1 + 2, y1 + 2], outline=frame_color, width=3)
        draw.line([x0, y0 + (y1 - y0) // 3, x1, y0 + (y1 - y0) // 3], fill=frame_color, width=2)
    elif kind == "wide":
        draw.rectangle([x0 - 2, y0 - 2, x1 + 2, y1 + 2], outline=frame_color, width=3)
        w = x1 - x0
        draw.line([x0 + w // 3, y0, x0 + w // 3, y1], fill=frame_color, width=2)
        draw.line([x0 + (2 * w) // 3, y0, x0 + (2 * w) // 3, y1], fill=frame_color, width=2)
        draw.line([x0, y0 + 22, x1, y0 + 22], fill=frame_color, width=2)
    elif kind == "clerestory":
        draw.rectangle([x0 - 2, y0 - 2, x1 + 2, y1 + 2], outline=frame_color, width=2)
        w = x1 - x0
        for step in (1, 2):
            px = x0 + (w * step) // 3
            draw.line([px, y0, px, y1], fill=frame_color, width=2)
    else:
        # residential
        draw.rectangle([x0 - 3, y0 - 3, x1 + 3, y1 + 3], outline=frame_color, width=3)
        draw.line([cx, y0, cx, y1], fill=frame_color, width=3)
        draw.line([x0, cy, x1, cy], fill=frame_color, width=3)
        draw.rectangle([x0 - 6, y1 + 1, x1 + 6, y1 + 6], fill=frame_color)


def draw_live_windows(
    view,
    draw,
    camera_left,
    style,
    weather_condition,
    daylight,
    twilight_step,
    now,
    window_rects=None,
    skylight_rects=None,
    flash_strength=None,
    ambient_anchors=None,
):
    """Draw live sky, depth-scaled skyline, weather, lightning floor patch, and room micro-animations."""
    cam = int(camera_left)
    pal = style.palette(daylight)
    if flash_strength is None:
        flash_strength = _lightning_strength(now) if weather_condition == "thunder" else 0.0

    sky_top, sky_bot, city_col = _sky_colors(daylight, twilight_step, weather_condition, flash_strength)
    sky_mid = _blend(sky_top, sky_bot, 0.52)

    if window_rects is None:
        window_rects = _window_layout_for_width(style, cam + WIDTH + 360)
    if skylight_rects is None:
        skylight_rects = _skylight_layout_for_width(style, cam + WIDTH + 360)

    # Depth scales down skyline height (higher floors look over distant roofs)
    skyline_scale = max(0.16, 0.62 - (style.depth - 1) * 0.14)

    for idx, rect in enumerate(window_rects):
        wx0, wy0, wx1, wy1, kind = rect
        sx0, sx1 = wx0 - cam, wx1 - cam
        if sx1 < -4 or sx0 > WIDTH + 4:
            continue

        if kind == "control":
            # Studio control room interior observation glass (dark glass + acoustic sheen + console silhouettes)
            glass_bg = (24, 30, 44) if daylight else (10, 14, 28)
            draw.rectangle([sx0, wy0, sx1, wy1], fill=glass_bg)
            # Subtle console & monitor silhouette inside control booth
            draw.rectangle([sx0 + 10, wy1 - 24, sx1 - 10, wy1 - 1], fill=(38, 42, 60) if daylight else (20, 24, 42))
            draw.rectangle([sx0 + 22, wy1 - 44, sx0 + 50, wy1 - 26], fill=(16, 48, 62))
            draw.rectangle([sx1 - 52, wy1 - 42, sx1 - 24, wy1 - 26], fill=(56, 24, 58))
            # Animated mini waveform inside booth monitor
            for bx in range(sx0 + 25, sx0 + 48, 3):
                h = 3 + int((math.sin(now * 5.0 + bx * 0.35) + 1.0) * 4.5)
                draw.line([bx, wy1 - 35 - h // 2, bx, wy1 - 35 + h // 2], fill=NEON_CYAN)
            # Diagonal glass sheen
            draw.line([sx0 + 10, wy0 + 8, sx0 + 28, wy0 + 26], fill=(120, 140, 170), width=1)
            draw.line([sx0 + 18, wy0 + 8, sx0 + 30, wy0 + 20], fill=(120, 140, 170), width=1)
            draw.rectangle([sx0 - 2, wy0 - 2, sx1 + 2, wy1 + 2], outline=pal["frame"], width=3)
            continue

        # Exterior window: 3-band sky gradient (very fast, crisp)
        h = wy1 - wy0
        b1 = wy0 + h // 3
        b2 = wy0 + (2 * h) // 3
        draw.rectangle([sx0, wy0, sx1, b1], fill=sky_top)
        draw.rectangle([sx0, b1, sx1, b2], fill=sky_mid)
        draw.rectangle([sx0, b2, sx1, wy1], fill=sky_bot)

        # Twinkling stars at night (or deep twilight) when not heavy fog
        if (not daylight or twilight_step >= TWILIGHT_STEPS - 2) and weather_condition != "fog":
            srng = random.Random(style.seed + idx * 97 + 13)
            for s_i in range(6):
                stx = sx0 + 6 + srng.randint(0, max(4, (sx1 - sx0) - 12))
                sty = wy0 + 6 + srng.randint(0, max(4, h // 2 - 4))
                twinkle = math.sin(now * 2.4 + s_i * 1.7 + idx)
                if twinkle > -0.25:
                    col = (245, 248, 255) if twinkle > 0.45 else (156, 176, 220)
                    draw.point((stx, sty), fill=col)

        # Depth-scaled skyline silhouettes
        if kind != "clerestory":
            brng = random.Random(style.seed + idx * 31)
            span = max(12, sx1 - sx0)
            cols = max(3, span // 16)
            bw = span // cols
            max_bh = int(h * skyline_scale)
            for b_i in range(cols):
                bx0 = sx0 + b_i * bw + 1
                bx1 = min(sx1 - 1, bx0 + bw - 3)
                bh = brng.randint(max(6, max_bh // 2), max(10, max_bh))
                by0 = wy1 - bh
                draw.rectangle([bx0, by0, bx1, wy1], fill=city_col)
                if not daylight and bh > 14:
                    # Tiny warm lit office windows on distant skyline
                    for wy_dot in range(by0 + 4, wy1 - 4, 7):
                        for wx_dot in range(bx0 + 3, bx1 - 2, 5):
                            if brng.random() < 0.35:
                                draw.point((wx_dot, wy_dot), fill=(255, 218, 128))

        # Weather overlays strictly inside window rect
        w_span = max(4, sx1 - sx0)
        if weather_condition in ("clouds", "fog"):
            mist_col = (232, 238, 246) if daylight else (92, 102, 136)
            bands = 3 if weather_condition == "fog" else 2
            for m_i in range(bands):
                my = wy0 + 14 + m_i * max(12, h // (bands + 1))
                mw = max(18, w_span // 2)
                mx = sx0 + int((now * (10 + m_i * 4) + m_i * 37 + idx * 19) % (w_span + mw)) - mw
                cx0, cx1 = max(sx0 + 1, mx), min(sx1 - 1, mx + mw)
                if cx1 > cx0:
                    draw.rectangle([cx0, my, cx1, min(wy1 - 1, my + 4)], fill=mist_col)
        elif weather_condition in ("rain", "thunder"):
            rain_col = (146, 174, 212) if daylight else (152, 184, 236)
            count = max(6, (w_span * h) // 650)
            for r_i in range(count):
                rx = sx0 + int((r_i * 23 + idx * 13 - now * 48) % w_span)
                ry = wy0 + int((r_i * 19 + now * (160 + (r_i % 3) * 35)) % max(6, h - 8))
                ex = max(sx0 + 1, rx - 3)
                ey = min(wy1 - 1, ry + 8)
                draw.line([rx, ry, ex, ey], fill=rain_col, width=1)
            # Tiny rain drips along sill
            for d_i in range(3):
                dx = sx0 + 6 + int(((d_i * 31 + int(now * 3) * 11 + idx * 7) % max(4, w_span - 12)))
                draw.rectangle([dx, wy1 - 2, dx + 2, wy1], fill=(210, 232, 250))
        elif weather_condition == "snow":
            flake_col = (255, 255, 255)
            count = max(6, (w_span * h) // 720)
            for f_i in range(count):
                fx = sx0 + int((f_i * 19 + math.sin(now * 1.4 + f_i) * 6 + idx * 11) % max(4, w_span - 3))
                fy = wy0 + int((f_i * 17 + now * (20 + (f_i % 3) * 8)) % max(4, h - 3))
                draw.rectangle([fx, fy, fx + 1, fy + 1], fill=flake_col)

        # Re-draw mullions and frame cleanly in front of weather
        _draw_mullions(draw, sx0, wy0, sx1, wy1, kind, pal["frame"], pal["wall"])

        # Lightning floor light patch below window during thunder flash
        if weather_condition == "thunder" and flash_strength > 0.08:
            patch = NIGHT_GLOW.trapezoid(max(40, (sx1 - sx0) + 24), 24, (220, 236, 255), int(70 * flash_strength))
            NIGHT_GLOW.blit(view, patch, (sx0 + sx1) // 2, GROUND_Y + 13)

    # Ceiling skylight strips at depth >= 4
    for idx, (lx0, ly0, lx1, ly1) in enumerate(skylight_rects):
        sx0, sx1 = lx0 - cam, lx1 - cam
        if sx1 < -4 or sx0 > WIDTH + 4:
            continue
        draw.rectangle([sx0, ly0, sx1, ly1], fill=sky_top)
        if not daylight and weather_condition != "fog":
            for s_i in range(3):
                stx = sx0 + 12 + s_i * 32
                if math.sin(now * 2.2 + s_i + idx) > 0:
                    draw.point((stx, ly0 + 5 + (s_i % 2) * 3), fill=(240, 245, 255))
        elif weather_condition in ("rain", "thunder"):
            rain_col = (146, 174, 212) if daylight else (164, 196, 244)
            for r_i in range(4):
                rx = sx0 + int((r_i * 27 - now * 40) % max(8, sx1 - sx0 - 4))
                draw.line([rx + 2, ly0 + 1, rx, ly1 - 1], fill=rain_col)
        draw.rectangle([sx0 - 2, ly0 - 1, sx1 + 2, ly1 + 1], outline=pal["frame"], width=2)
        cx = (sx0 + sx1) // 2
        draw.line([cx, ly0, cx, ly1], fill=pal["frame"], width=2)

    # Ambient room micro-animations (cheap: a handful of pixels/rectangles)
    _draw_ambient_micro_fx(view, draw, cam, style, daylight, now, ambient_anchors)


def _draw_ambient_micro_fx(view, draw, cam, style, daylight, now, ambient_anchors):
    anchors = ambient_anchors or ()
    arch = style.archetype

    if arch == "music":
        # Stereo VU meter bars beside control-room windows
        for ax, ay in anchors:
            sx = ax - cam
            if -40 < sx < WIDTH + 40:
                draw.rectangle([sx - 15, ay - 28, sx + 15, ay + 2], fill=(12, 14, 24), outline=(66, 74, 108))
                for bar in range(5):
                    phase = now * (3.2 + bar * 0.7) + ax * 0.05 + bar * 1.1
                    level = int((math.sin(phase) * 0.5 + 0.5) * 6) + 1
                    bx = sx - 12 + bar * 5
                    for seg in range(level):
                        sy = ay - 3 - seg * 4
                        col = MASCOT if seg < 3 else (WARNING if seg < 5 else NEON_MAGENTA)
                        draw.rectangle([bx, sy - 2, bx + 3, sy], fill=col)

    elif arch == "cinema":
        # Subtle projector porthole flicker + drifting dust motes in beam
        for ax, ay in anchors:
            sx = ax - cam
            if -140 < sx < WIDTH + 140:
                flicker = int(math.sin(now * 14.0 + ax) * 18)
                lens_col = _clamp_rgb((255, 232, 160), (flicker, flicker, 0))
                draw.ellipse([sx - 5, ay - 5, sx + 5, ay + 5], fill=lens_col)
                # 5 drifting motes along diagonal beam toward bottom-right
                for m_i in range(5):
                    t = ((now * 0.14 + m_i * 0.21 + (ax % 7) * 0.1) % 1.0)
                    mx = int(sx + 10 + t * 110 + math.sin(now * 1.6 + m_i * 2.0) * 4)
                    my = int(ay + 6 + t * 88 + math.cos(now * 1.2 + m_i) * 3)
                    if 0 <= mx < WIDTH and HEADER_HEIGHT < my < GROUND_Y:
                        draw.point((mx, my), fill=(255, 236, 180))

    elif arch in ("project", "vault") or style.role in ("ops", "tests", "core"):
        # Tiny blinking status LEDs on server racks / vault panels / ops patch panels
        for idx, (ax, ay) in enumerate(anchors):
            sx = ax - cam
            if -12 < sx < WIDTH + 12:
                blink = int(now * (2.0 + (idx % 3)) + idx * 1.3) % 3
                if blink == 0:
                    col = MASCOT_HI if (idx % 2 == 0) else (WARNING if arch == "vault" else NEON_CYAN)
                elif blink == 1:
                    col = MASCOT_SHADE if (idx % 2 == 0) else (120, 90, 24)
                else:
                    col = (44, 54, 68)
                draw.rectangle([sx, ay, sx + 2, ay + 2], fill=col)


class FurnitureMaker:
    """Crisp pixel-art furniture sprites (44x56 @ 1x, scaled 2x -> 88x112) cached by category & variant."""

    def __init__(self):
        self._cache = {}

    def get(self, category, name):
        variant = zlib.crc32(name.encode("utf-8")) % 3
        key = (category, variant)
        if key not in self._cache:
            image = Image.new("RGBA", (44, 56), (0, 0, 0, 0))
            draw = ImageDraw.Draw(image)
            painter = getattr(self, "_" + category, self._other)
            painter(draw, random.Random(f"{category}{variant}"))
            self._cache[key] = scaled(image)
        return self._cache[key]

    @staticmethod
    def _code(draw, rng):
        # Desk surface + top highlight + legs
        draw.rectangle([2, 34, 41, 37], fill=(144, 98, 60))
        draw.line([2, 34, 41, 34], fill=(176, 128, 84))
        draw.rectangle([4, 38, 6, 55], fill=(104, 70, 44))
        draw.rectangle([37, 38, 39, 55], fill=(104, 70, 44))
        draw.rectangle([6, 40, 37, 42], fill=(92, 60, 36))
        # Monitor bezel & screen
        draw.rectangle([9, 11, 34, 30], fill=(32, 34, 46), outline=(58, 62, 80))
        draw.rectangle([11, 13, 32, 28], fill=(14, 20, 34))
        for row in range(5):
            width = rng.randint(5, 16)
            indent = rng.choice([0, 2, 4])
            draw.rectangle(
                [12 + indent, 14 + row * 3, min(31, 12 + indent + width), 15 + row * 3],
                fill=rng.choice(OBJECT_COLORS),
            )
        # Monitor stand + mini keyboard + mug
        draw.rectangle([20, 30, 23, 33], fill=(42, 44, 56))
        draw.rectangle([15, 33, 28, 34], fill=(48, 50, 64))
        draw.rectangle([12, 35, 29, 36], fill=(210, 214, 224))
        draw.rectangle([35, 30, 38, 34], fill=rng.choice([ACCENT, MASCOT, WARNING]))
        draw.point((39, 32), fill=PAPER)

    @staticmethod
    def _doc(draw, rng):
        draw.rectangle([4, 2, 39, 55], fill=(122, 84, 50), outline=(78, 52, 28))
        draw.rectangle([3, 1, 40, 3], fill=(148, 104, 64))
        for shelf_top in (6, 22, 38):
            draw.rectangle([6, shelf_top, 37, shelf_top + 13], fill=(88, 58, 34))
            x = 7
            while x < 36:
                width = rng.randint(2, 4)
                height = rng.randint(10, 13)
                col = rng.choice(OBJECT_COLORS)
                draw.rectangle([x, shelf_top + 14 - height, x + width, shelf_top + 13], fill=col)
                draw.line([x, shelf_top + 14 - height, x + width, shelf_top + 14 - height], fill=PAPER)
                x += width + 1
            draw.rectangle([5, shelf_top + 14, 38, shelf_top + 15], fill=(78, 52, 28))

    @staticmethod
    def _image(draw, rng):
        draw.line([10, 55, 22, 5], fill=(116, 80, 48), width=2)
        draw.line([34, 55, 22, 5], fill=(116, 80, 48), width=2)
        draw.rectangle([6, 10, 37, 36], fill=(250, 248, 240), outline=(116, 80, 48))
        draw.rectangle([9, 13, 34, 33], fill=rng.choice([(206, 226, 238), (255, 241, 230), (210, 250, 230)]))
        draw.ellipse([23, 15, 30, 22], fill=WARNING)
        draw.polygon([(9, 33), (18, 20), (27, 33)], fill=rng.choice([MASCOT, (150, 90, 220), ACCENT]))
        draw.polygon([(20, 33), (28, 24), (34, 33)], fill=MASCOT_SHADE)
        draw.rectangle([4, 36, 39, 38], fill=(138, 96, 58))

    @staticmethod
    def _audio(draw, rng):
        for left in (4, 25):
            draw.rectangle([left, 14, left + 15, 55], fill=(34, 32, 44), outline=(74, 72, 90))
            draw.line([left + 1, 15, left + 14, 15], fill=(94, 92, 114))
            draw.ellipse([left + 3, 18, left + 12, 27], fill=(56, 54, 72), outline=NEON_CYAN)
            draw.ellipse([left + 6, 21, left + 9, 24], fill=(24, 24, 34))
            draw.ellipse([left + 2, 32, left + 13, 43], fill=(56, 54, 72), outline=NEON_MAGENTA)
            draw.ellipse([left + 6, 36, left + 9, 39], fill=(20, 20, 28))
            draw.rectangle([left + 4, 49, left + 6, 51], fill=MASCOT_HI)
            draw.rectangle([left + 9, 49, left + 11, 51], fill=WARNING)

    @staticmethod
    def _video(draw, rng):
        draw.rectangle([4, 40, 39, 55], fill=(118, 82, 50), outline=(78, 52, 28))
        draw.rectangle([7, 44, 36, 52], fill=(82, 56, 34))
        draw.rectangle([2, 10, 41, 38], fill=(28, 28, 40), outline=(62, 64, 82))
        draw.rectangle([4, 12, 39, 36], fill=rng.choice([(40, 90, 140), (92, 40, 112), (30, 110, 92)]))
        draw.polygon([(18, 18), (18, 30), (28, 24)], fill=PAPER)
        draw.rectangle([6, 34, 37, 35], fill=(20, 24, 36))
        draw.rectangle([6, 34, 20, 35], fill=ACCENT)

    @staticmethod
    def _archive(draw, rng):
        for left, top in ((4, 38), (22, 38), (12, 21)):
            draw.rectangle([left, top, left + 17, top + 16], fill=(176, 126, 70), outline=(112, 76, 38))
            draw.line([left + 1, top + 1, left + 16, top + 1], fill=(204, 156, 98))
            draw.line([left, top + 5, left + 17, top + 5], fill=(112, 76, 38))
            draw.rectangle([left + 6, top + 8, left + 11, top + 11], fill=PAPER)

    @staticmethod
    def _studio(draw, rng):
        draw.rectangle([12, 34, 31, 55], fill=(216, 214, 206), outline=(144, 142, 134))
        draw.rectangle([10, 32, 33, 35], fill=(242, 240, 234))
        draw.rectangle([14, 31, 29, 32], fill=MASCOT_HI)
        front = [(14, 14), (26, 14), (26, 26), (14, 26)]
        back = [(x + 5, y - 5) for x, y in front]
        for (x1, y1), (x2, y2) in zip(back, back[1:] + back[:1]):
            draw.line([x1, y1, x2, y2], fill=MASCOT_SHADE, width=1)
        for (x1, y1), (x2, y2) in zip(front, back):
            draw.line([x1, y1, x2, y2], fill=MASCOT, width=1)
        for (x1, y1), (x2, y2) in zip(front, front[1:] + front[:1]):
            draw.line([x1, y1, x2, y2], fill=MASCOT_HI, width=1)

    @staticmethod
    def _data(draw, rng):
        draw.rectangle([8, 8, 35, 55], fill=(148, 154, 170), outline=(92, 98, 114))
        draw.line([9, 9, 34, 9], fill=(192, 198, 214))
        for drawer_top in (11, 26, 41):
            draw.rectangle([10, drawer_top, 33, drawer_top + 12], fill=(172, 178, 192), outline=(106, 110, 126))
            draw.rectangle([18, drawer_top + 3, 25, drawer_top + 5], fill=rng.choice(OBJECT_COLORS))
            draw.rectangle([19, drawer_top + 8, 24, drawer_top + 9], fill=(84, 88, 102))

    @staticmethod
    def _vault(draw, rng):
        draw.rectangle([6, 22, 37, 55], fill=(60, 66, 82), outline=(36, 40, 52))
        draw.line([7, 23, 36, 23], fill=(96, 104, 126))
        draw.ellipse([13, 29, 29, 45], fill=(154, 160, 176), outline=(36, 40, 52))
        draw.line([21, 31, 21, 43], fill=(36, 40, 52))
        draw.line([15, 37, 27, 37], fill=(36, 40, 52))
        draw.rectangle([30, 33, 34, 41], fill=WARNING)
        draw.rectangle([31, 30, 33, 31], fill=MASCOT_HI)

    @staticmethod
    def _other(draw, rng):
        draw.rectangle([8, 30, 35, 55], fill=(196, 150, 96), outline=(136, 96, 52))
        draw.line([9, 31, 34, 31], fill=(224, 182, 128))
        draw.line([8, 36, 35, 36], fill=(136, 96, 52))
        draw.rectangle([18, 30, 25, 40], fill=(224, 196, 148))


FURNITURE = FurnitureMaker()


def draw_interaction_fx(view, draw, item, center_x, sprite_w, sprite_h, interaction, now, avatar_x, ground_y=GROUND_Y):
    """Draw rich per-interaction visual reactions on the active furniture item and/or avatar."""
    if not interaction:
        return
    left = int(center_x - sprite_w / 2) if center_x is not None else 0
    top = int(ground_y - sprite_h) if sprite_h else ground_y - 96
    right = left + sprite_w
    bottom = int(ground_y)
    pulse = 0.5 + 0.5 * math.sin(now * 6.0)

    if interaction == "read":
        if center_x is not None:
            col = _blend(NEON_CYAN, WARNING, 0.25 + 0.2 * pulse)
            draw.rounded_rectangle([left - 5, top - 5, right + 5, bottom + 2], radius=6, outline=col, width=2)
            # Gentle horizontal scan highlight gliding down item
            scan_y = top + 6 + int(((now * 34) % max(12, sprite_h - 12)))
            draw.line([left + 4, scan_y, right - 4, scan_y], fill=NEON_CYAN, width=2)
            # Floating mini open-book / page indicator above item
            by = top - 34 + int(math.sin(now * 3.5) * 2)
            bx = int(center_x)
            draw.rounded_rectangle([bx - 11, by - 7, bx + 11, by + 6], radius=3, fill=PAPER, outline=NEON_CYAN, width=1)
            draw.line([bx, by - 5, bx, by + 4], fill=MUTED, width=1)
            draw.line([bx - 8, by - 3, bx - 2, by - 3], fill=INK_STRONG, width=1)
            draw.line([bx - 8, by, bx - 3, by], fill=MUTED, width=1)
            draw.line([bx + 2, by - 3, bx + 8, by - 3], fill=INK_STRONG, width=1)
            draw.line([bx + 2, by, bx + 7, by], fill=MUTED, width=1)

    elif interaction == "edit":
        if center_x is not None:
            col = _blend(ACCENT, WARNING, pulse * 0.45)
            draw.rounded_rectangle([left - 6, top - 6, right + 6, bottom + 2], radius=6, outline=col, width=3)
            # Live scrolling code lines overlaid on _code monitor screen (1x [11..32, 13..28] -> 2x [22..64, 26..56])
            if item is not None and item.category == "code":
                sx0, sy0 = left + 22, top + 26
                sx1, sy1 = left + 64, top + 56
                draw.rectangle([sx0, sy0, sx1, sy1], fill=(12, 18, 32))
                scroll = int(now * 6)
                for row in range(6):
                    line_id = row + scroll
                    lw = 8 + ((line_id * 17) % 26)
                    ind = ((line_id * 7) % 3) * 4
                    ly = sy0 + 3 + row * 4
                    lcol = OBJECT_COLORS[line_id % len(OBJECT_COLORS)]
                    draw.rectangle([sx0 + 3 + ind, ly, min(sx1 - 3, sx0 + 3 + ind + lw), ly + 2], fill=lcol)
                # Blinking cursor at bottom code line
                if int(now * 5) % 2 == 0:
                    draw.rectangle([sx0 + 4, sy1 - 5, sx0 + 8, sy1 - 2], fill=MASCOT_HI)
            # Rising pixel edit sparks around any furniture type
            for sp in range(4):
                age = (now * 1.4 + sp * 0.27) % 1.0
                sx = int(center_x + math.sin(sp * 2.3 + now * 2.0) * (sprite_w * 0.34))
                sy = int(top + 24 - age * 38)
                scol = ACCENT if sp % 2 == 0 else WARNING
                sz = 2 if age < 0.6 else 1
                draw.rectangle([sx, sy, sx + sz, sy + sz], fill=scol)

    elif interaction == "search":
        # Vertical radar/scanline beam sweeping smoothly across the visible room
        sweep_x = int(((math.sin(now * 2.2) * 0.5 + 0.5) * (WIDTH - 24)) + 12)
        beam = NIGHT_GLOW.radial(26, GROUND_Y - HEADER_HEIGHT, NEON_CYAN, max_alpha=42, power=1.6)
        NIGHT_GLOW.blit(view, beam, sweep_x, (HEADER_HEIGHT + GROUND_Y) // 2)
        draw.line([sweep_x, HEADER_HEIGHT + 4, sweep_x, ground_y], fill=NEON_CYAN, width=2)
        # Small corner reticle brackets on target item if present
        if center_x is not None:
            for (rx, ry, dx, dy) in (
                (left - 4, top - 4, 8, 8),
                (right + 4, top - 4, -8, 8),
                (left - 4, bottom, 8, -8),
                (right + 4, bottom, -8, -8),
            ):
                draw.line([rx, ry, rx + dx, ry], fill=NEON_CYAN, width=2)
                draw.line([rx, ry, rx, ry + dy], fill=NEON_CYAN, width=2)

    elif interaction == "shell":
        # Compact holographic terminal panel near avatar
        pw, ph = 82, 46
        ax = int(avatar_x if avatar_x is not None else (center_x or WIDTH // 2))
        px = max(8, min(WIDTH - pw - 8, ax - pw // 2))
        py = max(HEADER_HEIGHT + 10, int(ground_y - 126))
        glow = NIGHT_GLOW.radial(pw + 20, ph + 16, MASCOT, max_alpha=36, power=2.0)
        NIGHT_GLOW.blit(view, glow, px + pw // 2, py + ph // 2)
        draw.rounded_rectangle([px, py, px + pw, py + ph], radius=4, fill=(10, 18, 26), outline=MASCOT_HI, width=2)
        # Mini window title bar dots
        draw.rectangle([px + 2, py + 2, px + pw - 2, py + 9], fill=(18, 32, 44))
        draw.rectangle([px + 5, py + 4, px + 7, py + 6], fill=ACCENT)
        draw.rectangle([px + 10, py + 4, px + 12, py + 6], fill=WARNING)
        draw.rectangle([px + 15, py + 4, px + 17, py + 6], fill=MASCOT)
        # Scrolling green/amber micro-lines
        tick = int(now * 5)
        for row in range(5):
            lid = tick + row
            ly = py + 13 + row * 6
            lw = 14 + ((lid * 19) % (pw - 26))
            col = MASCOT_HI if (lid % 4 != 0) else WARNING
            draw.rectangle([px + 6, ly, px + 8, ly + 2], fill=NEON_CYAN)
            draw.rectangle([px + 11, ly, min(px + pw - 6, px + 11 + lw), ly + 2], fill=col)
        # Blinking cursor
        if int(now * 4) % 2 == 0:
            draw.rectangle([px + 6, py + ph - 7, px + 11, py + ph - 4], fill=MASCOT_HI)

    elif interaction == "web":
        # Expanding pixel radio waves + cyan data packets rising above avatar
        ax = int(avatar_x if avatar_x is not None else (center_x or WIDTH // 2))
        ay = int(ground_y - 82)
        for ring in range(3):
            phase = (now * 1.1 + ring / 3.0) % 1.0
            rad = int(8 + phase * 32)
            col = NEON_CYAN if phase < 0.6 else (70, 150, 195)
            draw.arc([ax - rad, ay - rad, ax + rad, ay + rad], 210, 330, fill=col, width=2)
        for pkt in range(3):
            phase = (now * 1.5 + pkt * 0.33) % 1.0
            px = ax + int(math.sin(pkt * 2.2 + phase * 4.0) * 18)
            py = int(ay - 8 - phase * 44)
            draw.rectangle([px - 2, py - 2, px + 2, py + 2], fill=NEON_CYAN if pkt % 2 == 0 else MASCOT_HI)

    elif interaction == "wait":
        if center_x is not None:
            col = _blend(WARNING, PAPER, pulse * 0.35)
            draw.rounded_rectangle([left - 5, top - 5, right + 5, bottom + 2], radius=6, outline=col, width=2)
            glow = NIGHT_GLOW.radial(sprite_w + 26, sprite_h + 18, WARNING, max_alpha=int(24 + 18 * pulse), power=2.0)
            NIGHT_GLOW.blit(view, glow, center_x, top + sprite_h // 2)
            # Three pulsing dots above item
            dy = top - 30
            active_dot = int(now * 3) % 3
            for d_i in range(3):
                dx = int(center_x) - 10 + d_i * 10
                r = 3 if d_i == active_dot else 2
                draw.ellipse([dx - r, dy - r, dx + r, dy + r], fill=WARNING if d_i == active_dot else MUTED)

    elif interaction == "error":
        if center_x is not None:
            col = _blend(DESTRUCTIVE, (255, 110, 90), pulse * 0.65)
            draw.rounded_rectangle([left - 6, top - 6, right + 6, bottom + 2], radius=6, outline=col, width=3)
            # Red warning triangle / exclamation badge above item
            bx, by = int(center_x), top - 32
            draw.polygon([(bx, by - 10), (bx - 10, by + 6), (bx + 10, by + 6)], fill=DESTRUCTIVE, outline=PAPER)
            draw.rectangle([bx - 1, by - 5, bx + 1, by], fill=PAPER)
            draw.rectangle([bx - 1, by + 2, bx + 1, by + 4], fill=PAPER)


@dataclass
class RoomItem:
    name: str
    kind: str
    category: str = "other"
    building_type: str = None


@dataclass
class RoomContext:
    """Decoupled runtime context passed to Room so rooms.py has zero imports from world.py."""
    world_map: object = None
    ui: dict = field(default_factory=lambda: {"files": "files", "exit": "exit", "inside": "inside"})
    draw_door: object = None
    draw_plaque: object = None
    draw_exit: object = None
    theme: dict = None
    daylight: bool = True
    sky_state: tuple = ("day", 0)
    weather_condition: str = "clear"
    flash_strength: float = None
    font_plaque: object = None
    theme_getter: object = None
    sky_getter: object = None
    weather_getter: object = None

    def current_theme(self):
        if self.theme_getter is not None:
            return self.theme_getter()
        if self.theme is not None:
            return self.theme
        return {
            "daylight": self.daylight,
            "shadow": (176, 174, 166) if self.daylight else (6, 6, 18),
            "plaque_bg": (255, 255, 255) if self.daylight else (18, 22, 58),
            "plaque_outline": (200, 198, 190) if self.daylight else (60, 140, 170),
            "plaque_text": (38, 37, 30) if self.daylight else NEON_CYAN,
            "neon_bg": (255, 241, 230) if self.daylight else (40, 8, 40),
            "neon_outline": ACCENT if self.daylight else NEON_MAGENTA,
            "neon_text": (184, 54, 0) if self.daylight else NEON_MAGENTA,
        }

    def is_daylight(self):
        t = self.current_theme()
        return bool(t.get("daylight", self.daylight))

    def current_sky(self, now):
        if self.sky_getter is not None:
            return self.sky_getter(now)
        return self.sky_state

    def current_weather(self):
        if self.weather_getter is not None:
            return self.weather_getter()
        return self.weather_condition


class Room:
    """Archetype-styled interior room: subfolders are doors, files are furniture items.

    Slots stay anchored in place: new items materialize at the end, removed items burn into ash.
    """

    wraps = False

    def __init__(self, path, ctx=None):
        self.path = tuple(path)
        self.ctx = ctx if ctx is not None else RoomContext()
        self.hook_files = None
        self.extra_items = {}
        self.items = []
        self.lot_index = {}
        self.born = {}
        self.dying = {}
        self.removed = set()
        self.ash_x = {}
        self.changed_at = {}
        self.version = 0
        self.drawn_at = 0.0
        self._effect_sprites = {}
        self._backdrop_key = None
        self._backdrop_strip = None
        self._window_rects = []
        self._skylight_rects = []
        self._lamp_positions = []
        self._ambient_anchors = []
        self._strip_key = None
        self._strip = None
        self.style_info = resolve_room_style(self.path, self.ctx.world_map)
        self.door_style = self.style_info.door_style
        self.rebuild_from_map()

    @property
    def lots(self):
        return [item for item in self.items if item]

    def rebuild_from_map(self):
        self.style_info = resolve_room_style(self.path, self.ctx.world_map)
        self.door_style = self.style_info.door_style
        self._backdrop_key = None

        wm = self.ctx.world_map
        node = wm.node(self.path) if wm is not None else None
        children = wm.children(self.path) if wm is not None else []
        doors = [RoomItem(child["n"], "door", child.get("k", "folder"), child.get("t")) for child in children]
        if self.hook_files is not None:
            files, more = self.hook_files, 0
        else:
            files, more = (node.get("x", []) if node else []), (node.get("xn", 0) if node else 0)
        wanted = doors + [RoomItem(str(name)[:40], "file", str(category)[:12]) for name, category in files]
        if more:
            files_word = self.ctx.ui.get("files", "files")
            wanted.append(RoomItem(f"+{more} {files_word}", "more", "archive"))
        wanted = {item.name: item for item in wanted if item.name not in self.removed}
        for name, item in self.extra_items.items():
            wanted.setdefault(name, item)
        slots = []
        for old in self.items:
            if old is None:
                slots.append(None)
            elif old.name in wanted:
                slots.append(wanted.pop(old.name))
            elif old.name in self.dying:
                slots.append(old)
        self._set_slots(slots + list(wanted.values()))

    def _set_slots(self, slots):
        while slots and slots[-1] is None:
            slots.pop()
        self.items = slots
        self.lot_index = {item.name: index for index, item in enumerate(slots) if item}
        self.version += 1

    def set_files(self, listing):
        files = [
            (str(item[0])[:40], str(item[1])[:12])
            for item in listing[:24]
            if isinstance(item, (list, tuple)) and len(item) == 2
        ]
        if files:
            self.hook_files = files
            self.rebuild_from_map()

    def lot_x(self, name):
        if name not in self.lot_index:
            if name in self.removed:
                return self.ash_x.get(name, ROOM_FIRST_X)
            item = RoomItem(name, "file" if is_file_name(name) else "door", "other")
            self.removed.discard(name)
            self.extra_items[name] = item
            self._set_slots(self.items + [item])
        return ROOM_FIRST_X + self.lot_index[name] * ROOM_SLOT

    def create(self, name, kind, category, now):
        """Materialize a newly created file or subfolder as a hologram."""
        self.ash_x.pop(name, None)
        self.dying.pop(name, None)
        self.removed.discard(name)
        self.lot_x(name)
        item = self.items[self.lot_index[name]]
        item.kind, item.category = ("door", category) if kind == "folder" else ("file", category)
        if name not in self.born and now - self.changed_at.get(name, 0.0) > REPEATED_CHANGE_SECONDS:
            self.born[name] = [now, None]
        self.changed_at[name] = now
        self._effect_sprites.pop(name, None)
        self.version += 1

    def remove(self, name, now):
        """Mark a deleted item to burn into ash."""
        if name in self.lot_index and name not in self.dying:
            self.born.pop(name, None)
            self.changed_at.pop(name, None)
            self.dying[name] = [now, None]
            self.version += 1

    def _forget(self, name):
        self.dying.pop(name, None)
        self.extra_items.pop(name, None)
        self._effect_sprites.pop(name, None)
        self.removed.add(name)
        index = self.lot_index.get(name)
        if index is not None:
            self.ash_x[name] = ROOM_FIRST_X + index * ROOM_SLOT
            slots = list(self.items)
            slots[index] = None
            self._set_slots(slots)

    @property
    def length(self):
        return max(WIDTH, ROOM_FIRST_X + len(self.items) * ROOM_SLOT + 40)

    def invalidate(self):
        self._backdrop_key = None
        self._strip_key = None

    # ------------------------------------------------------------------
    # Static room backdrop strip (pre-rendered once per theme & length)
    # ------------------------------------------------------------------

    def _ensure_backdrop_strip(self, daylight):
        total_w = self.length
        key = (daylight, total_w, self.style_info.archetype, self.style_info.seed, self.style_info.role)
        if self._backdrop_key == key and self._backdrop_strip is not None:
            return self._backdrop_strip

        style = self.style_info
        pal = style.palette(daylight)
        strip = Image.new("RGBA", (total_w, HEIGHT), pal["wall"] + (255,))
        draw = ImageDraw.Draw(strip)

        self._window_rects = _window_layout_for_width(style, total_w)
        self._skylight_rects = _skylight_layout_for_width(style, total_w)
        self._lamp_positions = []
        self._ambient_anchors = []

        # Archetype wall, wainscot, ceiling fixtures, and floor
        painter = getattr(self, f"_paint_{style.archetype}", self._paint_folder)
        painter(strip, draw, total_w, pal, daylight)

        # Semantic subfolder role accent
        if style.role:
            self._paint_role_accent(draw, total_w, pal, style.role, daylight)

        # Deterministic passive background props (2-3 props)
        self._paint_passive_props(draw, total_w, pal, daylight)

        # Architectural floor number stencil near exit door
        stencil_col = _blend(pal["wall"], pal["trim"], 0.65)
        draw.text((EXIT_X + 46, HEADER_HEIGHT + 16), style.floor_label, font=_get_font(10, True), fill=stencil_col)

        # Static window frames (live sky & weather fill them per frame)
        for wx0, wy0, wx1, wy1, kind in self._window_rects:
            if kind != "control":
                draw.rectangle([wx0 - 2, wy0 - 2, wx1 + 2, wy1 + 2], outline=pal["frame"], width=2)

        self._backdrop_strip = strip
        self._backdrop_key = key
        return strip

    def backdrop(self, travel, now=None):
        """Return a 480x320 RGBA room backdrop with live sky/weather windows and nighttime glow."""
        if now is None:
            now = time.time()
        daylight = self.ctx.is_daylight()
        strip = self._ensure_backdrop_strip(daylight)
        cam = min(max(0, int(travel)), max(0, strip.width - WIDTH))
        view = strip.crop((cam, 0, cam + WIDTH, HEIGHT)).copy()
        draw = ImageDraw.Draw(view)

        _, twilight_step = self.ctx.current_sky(now)
        weather = self.ctx.current_weather()
        flash = self.ctx.flash_strength
        if flash is None:
            flash = _lightning_strength(now) if weather == "thunder" else 0.0

        draw_live_windows(
            view,
            draw,
            cam,
            self.style_info,
            weather,
            daylight,
            twilight_step,
            now,
            window_rects=self._window_rects,
            skylight_rects=self._skylight_rects,
            flash_strength=flash,
            ambient_anchors=self._ambient_anchors,
        )

        # Soft nighttime radial glows on ceiling lamps / step-lights
        if not daylight:
            pal = self.style_info.palette(False)
            for lx, ly, kind in self._lamp_positions:
                sx = lx - cam
                if -70 < sx < WIDTH + 70:
                    if kind == "cone":
                        glow = NIGHT_GLOW.cone(92, 110, pal["lamp_glow"], max_alpha=38)
                        NIGHT_GLOW.blit(view, glow, sx, ly + 52)
                    elif kind == "step":
                        glow = NIGHT_GLOW.radial(34, 18, pal["lamp_glow"], max_alpha=62, power=1.8)
                        NIGHT_GLOW.blit(view, glow, sx, ly)
                    elif kind == "linear":
                        glow = NIGHT_GLOW.radial(118, 56, pal["lamp_glow"], max_alpha=40, power=2.0)
                        NIGHT_GLOW.blit(view, glow, sx, ly + 12)
                    elif kind == "bulb":
                        glow = NIGHT_GLOW.radial(36, 36, pal["lamp_glow"], max_alpha=54, power=1.8)
                        NIGHT_GLOW.blit(view, glow, sx, ly)
                    else:
                        glow = NIGHT_GLOW.radial(96, 74, pal["lamp_glow"], max_alpha=48, power=2.0)
                        NIGHT_GLOW.blit(view, glow, sx, ly + 14)

        return view

    # ------------------------------------------------------------------
    # 10 Archetype Backdrop Painters
    # ------------------------------------------------------------------

    def _paint_project(self, strip, draw, w, pal, daylight):
        # Architectural slate/concrete wall panels
        for x in range(0, w, 96):
            if (x // 96) % 2 == 1:
                draw.rectangle([x, HEADER_HEIGHT, min(w, x + 96), GROUND_Y - 68], fill=pal["wall_alt"])
            draw.line([x, HEADER_HEIGHT, x, GROUND_Y - 68], fill=pal["trim"], width=1)
        # Subtle circuit accent line along wall
        cy = GROUND_Y - 88
        draw.line([0, cy, w, cy], fill=pal["accent2"], width=1)
        for x in range(44, w, 88):
            draw.rectangle([x - 2, cy - 2, x + 2, cy + 2], fill=pal["accent"])
            draw.line([x, cy, x, cy - 10], fill=pal["accent2"], width=1)
        # Wainscot & baseboard
        draw.rectangle([0, GROUND_Y - 68, w, GROUND_Y], fill=pal["wainscot"])
        draw.rectangle([0, GROUND_Y - 70, w, GROUND_Y - 68], fill=pal["trim"])
        # Passive background server racks
        for x in range(260, w - 60, 420):
            draw.rectangle([x, GROUND_Y - 128, x + 36, GROUND_Y - 4], fill=pal["panel"], outline=pal["trim"])
            for ry in range(GROUND_Y - 120, GROUND_Y - 18, 14):
                draw.rectangle([x + 4, ry, x + 32, ry + 8], fill=pal["frame"])
                self._ambient_anchors.append((x + 7, ry + 3))
        # Linear LED ceiling light bars
        for x in range(130, w, 240):
            draw.line([x - 28, HEADER_HEIGHT, x - 28, HEADER_HEIGHT + 12], fill=pal["trim"])
            draw.line([x + 28, HEADER_HEIGHT, x + 28, HEADER_HEIGHT + 12], fill=pal["trim"])
            draw.rectangle([x - 36, HEADER_HEIGHT + 12, x + 36, HEADER_HEIGHT + 17], fill=pal["frame"])
            draw.rectangle([x - 32, HEADER_HEIGHT + 15, x + 32, HEADER_HEIGHT + 18], fill=pal["lamp"])
            self._lamp_positions.append((x, HEADER_HEIGHT + 18, "linear"))
        # Clean resin/grid floor
        draw.rectangle([0, GROUND_Y, w, HEIGHT], fill=pal["floor"])
        for y in range(GROUND_Y + 7, HEIGHT, 9):
            draw.line([0, y, w, y], fill=pal["floor_alt"])
        for x in range(0, w, 48):
            draw.line([x, GROUND_Y, x, HEIGHT], fill=pal["floor_alt"])
        draw.rectangle([0, GROUND_Y - 3, w, GROUND_Y], fill=pal["trim"])

    def _paint_gallery(self, strip, draw, w, pal, daylight):
        # Crisp museum wall + subtle dado rail
        draw.rectangle([0, GROUND_Y - 56, w, GROUND_Y], fill=pal["wainscot"])
        draw.rectangle([0, GROUND_Y - 58, w, GROUND_Y - 56], fill=pal["trim"])
        # Ceiling track bar + spotlights + light cones
        draw.rectangle([0, HEADER_HEIGHT + 6, w, HEADER_HEIGHT + 9], fill=pal["frame"])
        art_palette = [ACCENT, MASCOT, NEON_CYAN, WARNING, NEON_MAGENTA, pal["accent2"]]
        rng = random.Random(self.style_info.seed + 77)
        for idx, x in enumerate(range(105, w - 40, 175)):
            # Track spotlight housing
            draw.rectangle([x - 5, HEADER_HEIGHT + 9, x + 5, HEADER_HEIGHT + 16], fill=pal["frame"])
            draw.rectangle([x - 3, HEADER_HEIGHT + 16, x + 3, HEADER_HEIGHT + 18], fill=pal["lamp"])
            cone = NIGHT_GLOW.cone(86, 124, pal["lamp_glow"], max_alpha=24 if daylight else 36)
            NIGHT_GLOW.blit(strip, cone, x, HEADER_HEIGHT + 80)
            self._lamp_positions.append((x, HEADER_HEIGHT + 18, "cone"))
            # Passive framed abstract artworks between windows
            if not any(wx0 - 44 < x < wx1 + 44 for wx0, _, wx1, _, _ in self._window_rects):
                fx0, fy0, fx1, fy1 = x - 28, 86, x + 28, 152
                draw.rectangle([fx0, fy0, fx1, fy1], fill=pal["accent2"], outline=pal["frame"], width=2)
                draw.rectangle([fx0 + 4, fy0 + 4, fx1 - 4, fy1 - 4], fill=PAPER if daylight else (26, 20, 38))
                c1, c2, c3 = rng.choice(art_palette), rng.choice(art_palette), rng.choice(art_palette)
                if idx % 2 == 0:
                    draw.rectangle([fx0 + 8, fy0 + 8, fx0 + 28, fy0 + 36], fill=c1)
                    draw.ellipse([fx0 + 22, fy0 + 24, fx1 - 8, fy1 - 10], fill=c2)
                    draw.line([fx0 + 8, fy1 - 14, fx1 - 8, fy1 - 14], fill=c3, width=3)
                else:
                    draw.polygon([(fx0 + 8, fy1 - 8), (x, fy0 + 12), (fx1 - 8, fy1 - 8)], fill=c1)
                    draw.rectangle([fx0 + 10, fy0 + 10, fx0 + 24, fy0 + 24], fill=c2)
                # Tiny museum placard beside painting
                draw.rectangle([fx1 + 4, fy1 - 14, fx1 + 12, fy1 - 8], fill=pal["trim"])
                # Low museum bench silhouette
                if idx % 2 == 1:
                    draw.rectangle([x - 24, GROUND_Y - 22, x + 24, GROUND_Y - 16], fill=pal["trim"])
                    draw.rectangle([x - 20, GROUND_Y - 16, x - 16, GROUND_Y - 3], fill=pal["frame"])
                    draw.rectangle([x + 16, GROUND_Y - 16, x + 20, GROUND_Y - 3], fill=pal["frame"])
        # Stone/herringbone tile floor
        draw.rectangle([0, GROUND_Y, w, HEIGHT], fill=pal["floor"])
        for row, y in enumerate(range(GROUND_Y, HEIGHT, 8)):
            draw.line([0, y, w, y], fill=pal["floor_alt"])
            shift = (row % 2) * 20
            for x in range(shift, w, 40):
                draw.line([x, y, x + 12, y + 7], fill=pal["floor_alt"])
        draw.rectangle([0, GROUND_Y - 3, w, GROUND_Y], fill=pal["trim"])

    def _paint_cinema(self, strip, draw, w, pal, daylight):
        # Velvet wall with vertical acoustic wooden slats
        for x in range(0, w, 16):
            draw.rectangle([x, HEADER_HEIGHT, x + 4, GROUND_Y - 62], fill=pal["wall_alt"])
        draw.rectangle([0, GROUND_Y - 62, w, GROUND_Y], fill=pal["wainscot"])
        draw.rectangle([0, GROUND_Y - 64, w, GROUND_Y - 62], fill=pal["trim"])
        # Projection booth porthole + faint diagonal beam
        for x in range(150, w - 80, 420):
            py = HEADER_HEIGHT + 34
            draw.ellipse([x - 16, py - 16, x + 16, py + 16], fill=pal["frame"], outline=pal["trim"], width=2)
            draw.ellipse([x - 10, py - 10, x + 10, py + 10], fill=(20, 14, 24))
            beam_layer = Image.new("RGBA", (150, 130), (0, 0, 0, 0))
            bd = ImageDraw.Draw(beam_layer)
            bd.polygon([(6, 6), (20, 2), (148, 96), (112, 128)], fill=(255, 236, 175, 26 if daylight else 36))
            strip.alpha_composite(beam_layer, (x, py))
            self._ambient_anchors.append((x, py))
            self._lamp_positions.append((x, py, "bulb"))
        # Framed movie posters along wall
        poster_cols = [NEON_CYAN, ACCENT, MASCOT, NEON_MAGENTA]
        for idx, x in enumerate(range(270, w - 50, 210)):
            px0, py0, px1, py1 = x - 22, 84, x + 22, 156
            draw.rectangle([px0, py0, px1, py1], fill=(22, 12, 18), outline=pal["trim"], width=2)
            draw.rectangle([px0 + 4, py0 + 4, px1 - 4, py1 - 4], fill=poster_cols[idx % len(poster_cols)])
            draw.ellipse([x - 8, py0 + 16, x + 8, py0 + 32], fill=PAPER)
            draw.polygon([(px0 + 6, py1 - 6), (x, py0 + 34), (px1 - 6, py1 - 6)], fill=INK_STRONG)
            draw.rectangle([px0 + 6, py0 + 8, px1 - 6, py0 + 12], fill=WARNING)
        # Warm amber floor step-lights along baseboard
        for x in range(36, w, 64):
            draw.rectangle([x - 4, GROUND_Y - 7, x + 4, GROUND_Y - 3], fill=WARNING)
            self._lamp_positions.append((x, GROUND_Y - 5, "step"))
        # Dark theater carpet with subtle diamond pattern
        draw.rectangle([0, GROUND_Y, w, HEIGHT], fill=pal["floor"])
        for y in range(GROUND_Y + 4, HEIGHT, 8):
            for x in range((y % 16), w, 16):
                draw.point((x, y), fill=pal["accent"])
        draw.rectangle([0, GROUND_Y - 3, w, GROUND_Y], fill=pal["trim"])

    def _paint_library(self, strip, draw, w, pal, daylight):
        # Warm classic plaster + tall wood wainscot + pilaster columns
        draw.rectangle([0, GROUND_Y - 82, w, GROUND_Y], fill=pal["wainscot"])
        draw.rectangle([0, GROUND_Y - 86, w, GROUND_Y - 82], fill=pal["trim"])
        rng = random.Random(self.style_info.seed + 303)
        book_cols = [(154, 52, 46), (48, 108, 82), (54, 78, 126), (176, 134, 54), (112, 68, 98), (134, 86, 52)]
        # Passive full-wall background bookshelves in wall bays not occupied by windows
        for x in range(88, w - 60, 155):
            if any(wx0 - 44 < x < wx1 + 44 for wx0, _, wx1, _, _ in self._window_rects):
                continue
            bx0, by0, bx1, by1 = x - 34, 74, x + 34, GROUND_Y - 86
            draw.rectangle([bx0, by0, bx1, by1], fill=pal["trim"], outline=pal["frame"], width=2)
            for sy in range(by0 + 4, by1 - 12, 18):
                draw.rectangle([bx0 + 3, sy, bx1 - 3, sy + 14], fill=(54, 36, 24) if daylight else (26, 18, 14))
                cx = bx0 + 5
                while cx < bx1 - 7:
                    bw = rng.randint(3, 6)
                    bh = rng.randint(9, 13)
                    draw.rectangle([cx, sy + 14 - bh, cx + bw, sy + 13], fill=rng.choice(book_cols))
                    cx += bw + 1
        # Wooden pilaster columns
        for x in range(28, w, 155):
            draw.rectangle([x - 7, HEADER_HEIGHT, x + 7, GROUND_Y], fill=pal["wainscot"], outline=pal["trim"])
            draw.line([x - 2, HEADER_HEIGHT + 8, x - 2, GROUND_Y - 6], fill=pal["trim"])
            draw.line([x + 2, HEADER_HEIGHT + 8, x + 2, GROUND_Y - 6], fill=pal["trim"])
            draw.rectangle([x - 10, HEADER_HEIGHT, x + 10, HEADER_HEIGHT + 8], fill=pal["trim"])
        # Brass/emerald banker pendant lamps
        for x in range(110, w, 240):
            draw.line([x, HEADER_HEIGHT, x, HEADER_HEIGHT + 22], fill=pal["accent2"], width=2)
            draw.polygon([(x - 14, HEADER_HEIGHT + 34), (x + 14, HEADER_HEIGHT + 34), (x + 7, HEADER_HEIGHT + 22), (x - 7, HEADER_HEIGHT + 22)], fill=pal["accent"])
            draw.rectangle([x - 5, HEADER_HEIGHT + 34, x + 5, HEADER_HEIGHT + 37], fill=pal["lamp"])
            self._lamp_positions.append((x, HEADER_HEIGHT + 36, "pendant"))
        # Wood plank floor + patterned runner rug
        draw.rectangle([0, GROUND_Y, w, HEIGHT], fill=pal["floor"])
        for y in range(GROUND_Y + 6, HEIGHT, 8):
            draw.line([0, y, w, y], fill=pal["floor_alt"])
        # Patterned runner rug along center of floor
        draw.rectangle([20, GROUND_Y + 6, w - 20, HEIGHT - 5], fill=(128, 38, 46) if daylight else (76, 22, 32))
        draw.rectangle([20, GROUND_Y + 6, w - 20, GROUND_Y + 8], fill=pal["accent2"])
        draw.rectangle([20, HEIGHT - 7, w - 20, HEIGHT - 5], fill=pal["accent2"])
        for x in range(36, w - 36, 24):
            draw.rectangle([x, GROUND_Y + 12, x + 8, HEIGHT - 11], outline=pal["accent2"])
        draw.rectangle([0, GROUND_Y - 3, w, GROUND_Y], fill=pal["trim"])

    def _paint_music(self, strip, draw, w, pal, daylight):
        # Acoustic foam pyramid tiles across upper wall
        tile = 24
        for y in range(HEADER_HEIGHT, GROUND_Y - 64, tile):
            for x in range(0, w, tile):
                draw.rectangle([x, y, x + tile - 1, y + tile - 1], outline=pal["wall_alt"])
                draw.polygon([(x + tile // 2, y + 3), (x + tile - 3, y + tile // 2), (x + tile // 2, y + tile - 3), (x + 3, y + tile // 2)], fill=pal["wall_alt"])
        # Wainscot & neon cyan/magenta floor accent strips
        draw.rectangle([0, GROUND_Y - 64, w, GROUND_Y], fill=pal["wainscot"])
        draw.rectangle([0, GROUND_Y - 66, w, GROUND_Y - 64], fill=NEON_CYAN)
        # Ceiling acoustic baffles + edge glow
        for x in range(110, w, 200):
            draw.rectangle([x - 38, HEADER_HEIGHT + 6, x + 38, HEADER_HEIGHT + 14], fill=pal["frame"], outline=pal["trim"])
            draw.line([x - 34, HEADER_HEIGHT + 15, x + 34, HEADER_HEIGHT + 15], fill=NEON_CYAN, width=2)
            self._lamp_positions.append((x, HEADER_HEIGHT + 16, "linear"))
        # Register VU meter anchors beside each control-room glass window
        for wx0, wy0, wx1, wy1, _ in self._window_rects:
            self._ambient_anchors.append((wx1 + 24, wy1 - 6))
        # Dark studio floor + neon magenta baseboard strip
        draw.rectangle([0, GROUND_Y, w, HEIGHT], fill=pal["floor"])
        for x in range(0, w, 60):
            draw.line([x, GROUND_Y, x, HEIGHT], fill=pal["floor_alt"])
        draw.rectangle([0, GROUND_Y - 3, w, GROUND_Y - 1], fill=NEON_MAGENTA)

    def _paint_market(self, strip, draw, w, pal, daylight):
        # Warm brick courses on lower wall, corrugated panels above
        for y in range(HEADER_HEIGHT + 24, GROUND_Y - 72, 10):
            shift = ((y // 10) % 2) * 14
            for x in range(shift, w, 28):
                draw.rectangle([x, y, x + 26, y + 8], outline=pal["wall_alt"])
        draw.rectangle([0, GROUND_Y - 72, w, GROUND_Y], fill=pal["wainscot"])
        draw.rectangle([0, GROUND_Y - 74, w, GROUND_Y - 72], fill=pal["trim"])
        # Striped indoor market awning trim near ceiling
        stripe_w = 18
        for idx, x in enumerate(range(0, w, stripe_w)):
            col = pal["accent"] if idx % 2 == 0 else (PAPER if daylight else (196, 178, 152))
            draw.rectangle([x, HEADER_HEIGHT, x + stripe_w - 1, HEADER_HEIGHT + 15], fill=col)
            draw.pieslice([x, HEADER_HEIGHT + 10, x + stripe_w - 1, HEADER_HEIGHT + 22], 0, 180, fill=col)
        # Festive string lights with warm bulbs
        for seg in range(0, w, 120):
            pts = []
            for step in range(0, 121, 15):
                sag = int(math.sin(step / 120.0 * math.pi) * 14)
                pts.append((seg + step, HEADER_HEIGHT + 24 + sag))
            draw.line(pts, fill=pal["frame"], width=1)
            for bx, by in pts[1:-1:2]:
                draw.ellipse([bx - 3, by, bx + 3, by + 6], fill=pal["lamp"], outline=pal["accent2"])
                self._lamp_positions.append((bx, by + 3, "bulb"))
        # Passive stacked wooden market crates along background
        crate_tags = [MASCOT, WARNING, ACCENT, NEON_MAGENTA]
        for idx, x in enumerate(range(240, w - 60, 280)):
            for cx, cy in ((x, GROUND_Y - 26), (x + 24, GROUND_Y - 26), (x + 12, GROUND_Y - 46)):
                draw.rectangle([cx, cy, cx + 22, cy + 20], fill=(154, 102, 54) if daylight else (92, 60, 32), outline=pal["frame"])
                draw.line([cx, cy + 10, cx + 22, cy + 10], fill=pal["frame"])
                draw.rectangle([cx + 6, cy + 3, cx + 16, cy + 7], fill=crate_tags[(idx + cx) % len(crate_tags)])
        # Tiled concrete floor
        draw.rectangle([0, GROUND_Y, w, HEIGHT], fill=pal["floor"])
        for y in range(GROUND_Y, HEIGHT, 10):
            draw.line([0, y, w, y], fill=pal["floor_alt"])
        for x in range(0, w, 28):
            draw.line([x, GROUND_Y, x, HEIGHT], fill=pal["floor_alt"])
        draw.rectangle([0, GROUND_Y - 3, w, GROUND_Y], fill=pal["trim"])

    def _paint_studio(self, strip, draw, w, pal, daylight):
        # Teal blueprint-grid walls
        for x in range(0, w, 24):
            draw.line([x, HEADER_HEIGHT, x, GROUND_Y - 64], fill=pal["wall_alt"])
        for y in range(HEADER_HEIGHT, GROUND_Y - 64, 24):
            draw.line([0, y, w, y], fill=pal["wall_alt"])
        draw.rectangle([0, GROUND_Y - 64, w, GROUND_Y], fill=pal["wainscot"])
        draw.rectangle([0, GROUND_Y - 66, w, GROUND_Y - 64], fill=pal["trim"])
        # Articulated studio ceiling lamps
        for x in range(120, w, 220):
            draw.line([x, HEADER_HEIGHT, x - 10, HEADER_HEIGHT + 14], fill=pal["frame"], width=2)
            draw.line([x - 10, HEADER_HEIGHT + 14, x + 6, HEADER_HEIGHT + 26], fill=pal["frame"], width=2)
            draw.polygon([(x - 6, HEADER_HEIGHT + 34), (x + 18, HEADER_HEIGHT + 34), (x + 12, HEADER_HEIGHT + 24), (x, HEADER_HEIGHT + 24)], fill=pal["trim"])
            draw.rectangle([x - 2, HEADER_HEIGHT + 34, x + 14, HEADER_HEIGHT + 37], fill=pal["lamp"])
            self._lamp_positions.append((x + 6, HEADER_HEIGHT + 36, "pendant"))
        # Background wireframe blueprint boards & 3D printer silhouettes
        for x in range(280, w - 70, 320):
            if any(wx0 - 44 < x < wx1 + 44 for wx0, _, wx1, _, _ in self._window_rects):
                continue
            draw.rectangle([x - 32, 86, x + 32, 144], fill=(16, 54, 62), outline=pal["trim"], width=2)
            front = [(x - 14, 108), (x + 4, 108), (x + 4, 126), (x - 14, 126)]
            back = [(px + 9, py - 8) for px, py in front]
            for (x1, y1), (x2, y2) in zip(back, back[1:] + back[:1]):
                draw.line([x1, y1, x2, y2], fill=MASCOT_SHADE)
            for (x1, y1), (x2, y2) in zip(front, back):
                draw.line([x1, y1, x2, y2], fill=MASCOT)
            for (x1, y1), (x2, y2) in zip(front, front[1:] + front[:1]):
                draw.line([x1, y1, x2, y2], fill=MASCOT_HI)
            # 3D printer silhouette below board
            draw.rectangle([x - 16, GROUND_Y - 58, x + 16, GROUND_Y - 12], fill=pal["panel"], outline=pal["frame"], width=2)
            draw.rectangle([x - 12, GROUND_Y - 52, x + 12, GROUND_Y - 24], fill=(22, 42, 48))
            draw.line([x - 11, GROUND_Y - 40, x + 11, GROUND_Y - 40], fill=MASCOT_HI)
        # Technical floor with subtle zone markings
        draw.rectangle([0, GROUND_Y, w, HEIGHT], fill=pal["floor"])
        for x in range(20, w, 90):
            draw.line([x, GROUND_Y + 6, x + 44, GROUND_Y + 6], fill=pal["trim"], width=1)
            draw.line([x, GROUND_Y + 6, x, GROUND_Y + 14], fill=pal["trim"], width=1)
        draw.rectangle([0, GROUND_Y - 3, w, GROUND_Y], fill=pal["trim"])

    def _paint_warehouse(self, strip, draw, w, pal, daylight):
        # Corrugated industrial walls
        for x in range(0, w, 12):
            draw.line([x, HEADER_HEIGHT, x, GROUND_Y - 14], fill=pal["wall_alt"])
        # Tall industrial shelving silhouettes in background bays
        for x in range(95, w - 60, 240):
            sx0, sx1 = x - 44, x + 44
            draw.line([sx0, 108, sx0, GROUND_Y - 14], fill=pal["trim"], width=2)
            draw.line([sx1, 108, sx1, GROUND_Y - 14], fill=pal["trim"], width=2)
            for sy in (122, 160, 198, 236):
                draw.rectangle([sx0, sy, sx1, sy + 3], fill=pal["trim"])
                draw.rectangle([sx0 + 6, sy - 18, sx0 + 34, sy], fill=pal["panel"], outline=pal["frame"])
                draw.rectangle([sx0 + 42, sy - 14, sx1 - 6, sy], fill=pal["panel"], outline=pal["frame"])
        # Heavy vertical steel I-beam pillars
        for x in range(18, w, 240):
            draw.rectangle([x - 10, HEADER_HEIGHT, x + 10, GROUND_Y - 12], fill=pal["trim"], outline=pal["frame"])
            draw.rectangle([x - 4, HEADER_HEIGHT, x + 4, GROUND_Y - 12], fill=pal["panel"])
        # Industrial fluorescent ceiling tubes
        for x in range(138, w, 240):
            draw.line([x - 24, HEADER_HEIGHT, x - 24, HEADER_HEIGHT + 12], fill=pal["frame"])
            draw.line([x + 24, HEADER_HEIGHT, x + 24, HEADER_HEIGHT + 12], fill=pal["frame"])
            draw.rectangle([x - 32, HEADER_HEIGHT + 12, x + 32, HEADER_HEIGHT + 18], fill=pal["frame"])
            draw.rectangle([x - 28, HEADER_HEIGHT + 15, x + 28, HEADER_HEIGHT + 18], fill=pal["lamp"])
            self._lamp_positions.append((x, HEADER_HEIGHT + 18, "linear"))
        # Yellow-black hazard stripe baseboard
        draw.rectangle([0, GROUND_Y - 12, w, GROUND_Y], fill=WARNING)
        for x in range(-12, w + 12, 16):
            draw.polygon([(x, GROUND_Y), (x + 8, GROUND_Y), (x + 14, GROUND_Y - 12), (x + 6, GROUND_Y - 12)], fill=INK_STRONG)
        # Concrete floor slabs
        draw.rectangle([0, GROUND_Y, w, HEIGHT], fill=pal["floor"])
        for x in range(0, w, 80):
            draw.line([x, GROUND_Y, x, HEIGHT], fill=pal["floor_alt"], width=2)
        draw.line([0, GROUND_Y + 14, w, GROUND_Y + 14], fill=pal["floor_alt"])

    def _paint_vault(self, strip, draw, w, pal, daylight):
        # Riveted armored steel plates
        pw, ph = 80, 66
        for y in range(HEADER_HEIGHT, GROUND_Y - 12, ph):
            for x in range(0, w, pw):
                fill = pal["wall"] if ((x // pw + y // ph) % 2 == 0) else pal["wall_alt"]
                draw.rectangle([x, y, x + pw - 1, min(GROUND_Y - 1, y + ph - 1)], fill=fill, outline=pal["trim"])
                for rx, ry in ((x + 5, y + 5), (x + pw - 6, y + 5), (x + 5, min(GROUND_Y - 6, y + ph - 6)), (x + pw - 6, min(GROUND_Y - 6, y + ph - 6))):
                    draw.rectangle([rx, ry, rx + 2, ry + 2], fill=pal["frame"])
        # Amber security stripe across mid-wall
        sy = GROUND_Y - 76
        draw.rectangle([0, sy, w, sy + 7], fill=pal["accent"])
        draw.line([0, sy - 1, w, sy - 1], fill=pal["frame"])
        draw.line([0, sy + 8, w, sy + 8], fill=pal["frame"])
        # Circular armored bulkhead wall panels + status indicator LEDs
        for x in range(140, w - 60, 220):
            cy = 122
            draw.ellipse([x - 36, cy - 36, x + 36, cy + 36], fill=pal["panel"], outline=pal["frame"], width=3)
            draw.ellipse([x - 24, cy - 24, x + 24, cy + 24], fill=pal["wainscot"], outline=pal["trim"], width=2)
            draw.line([x - 16, cy, x + 16, cy], fill=pal["trim"], width=2)
            draw.line([x, cy - 16, x, cy + 16], fill=pal["trim"], width=2)
            # Status LED strip beside bulkhead
            draw.rectangle([x + 44, cy - 16, x + 54, cy + 16], fill=pal["frame"])
            self._ambient_anchors.append((x + 48, cy - 10))
            self._ambient_anchors.append((x + 48, cy))
            self._ambient_anchors.append((x + 48, cy + 10))
        # Caged bunker ceiling fixtures
        for x in range(110, w, 220):
            draw.rectangle([x - 16, HEADER_HEIGHT + 4, x + 16, HEADER_HEIGHT + 13], fill=pal["frame"])
            draw.rectangle([x - 12, HEADER_HEIGHT + 8, x + 12, HEADER_HEIGHT + 13], fill=pal["lamp"])
            self._lamp_positions.append((x, HEADER_HEIGHT + 14, "pendant"))
        # Reinforced steel deck floor
        draw.rectangle([0, GROUND_Y, w, HEIGHT], fill=pal["floor"])
        for y in range(GROUND_Y + 4, HEIGHT, 8):
            for x in range((y % 16), w, 20):
                draw.line([x, y, x + 4, y + 2], fill=pal["floor_alt"])
        draw.rectangle([0, GROUND_Y - 3, w, GROUND_Y], fill=pal["trim"])

    def _paint_folder(self, strip, draw, w, pal, daylight):
        # Cozy studio/loft with subtle vertical wallpaper stripes
        for x in range(0, w, 24):
            draw.rectangle([x, HEADER_HEIGHT, x + 10, GROUND_Y - 70], fill=pal["wall_alt"])
        draw.rectangle([0, GROUND_Y - 70, w, GROUND_Y], fill=pal["wainscot"])
        draw.rectangle([0, GROUND_Y - 72, w, GROUND_Y - 70], fill=pal["trim"])
        # Pendant lamps
        for x in range(120, w, 260):
            draw.line([x, HEADER_HEIGHT, x, HEADER_HEIGHT + 20], fill=pal["frame"], width=1)
            draw.polygon([(x - 12, HEADER_HEIGHT + 32), (x + 12, HEADER_HEIGHT + 32), (x + 6, HEADER_HEIGHT + 20), (x - 6, HEADER_HEIGHT + 20)], fill=pal["accent"])
            draw.rectangle([x - 4, HEADER_HEIGHT + 32, x + 4, HEADER_HEIGHT + 35], fill=pal["lamp"])
            self._lamp_positions.append((x, HEADER_HEIGHT + 35, "pendant"))
        # Warm wood planks floor
        draw.rectangle([0, GROUND_Y, w, HEIGHT], fill=pal["floor"])
        for y in range(GROUND_Y + 6, HEIGHT, 8):
            draw.line([0, y, w, y], fill=pal["floor_alt"])
        for idx, y in enumerate(range(GROUND_Y, HEIGHT, 8)):
            for x in range((idx % 2) * 32, w, 64):
                draw.line([x, y, x, y + 7], fill=pal["floor_alt"])
        draw.rectangle([0, GROUND_Y - 3, w, GROUND_Y], fill=pal["trim"])

    # ------------------------------------------------------------------
    # Semantic Subfolder Role Wall Accents & Passive Props
    # ------------------------------------------------------------------

    def _paint_role_accent(self, draw, w, pal, role, daylight):
        # Pick a clear wall anchor spot near x=112..145 or between windows
        x = 114
        for cand in (114, 248, 340, 140):
            if not any(wx0 - 32 < cand < wx1 + 32 for wx0, _, wx1, _, _ in self._window_rects):
                x = cand
                break
        if x > w - 40:
            x = max(70, w - 70)

        if role == "core":
            # Subtle circuit/gear wall emblem + status wall monitor
            draw.rectangle([x - 20, 88, x + 20, 120], fill=(16, 26, 40), outline=pal["accent"], width=2)
            draw.ellipse([x - 7, 97, x + 7, 111], outline=NEON_CYAN, width=2)
            draw.line([x - 14, 104, x - 7, 104], fill=MASCOT_HI)
            draw.line([x + 7, 104, x + 14, 104], fill=MASCOT_HI)
            self._ambient_anchors.append((x + 14, 93))

        elif role == "tests":
            # QA checklist board with green/amber/red status strip
            draw.rectangle([x - 20, 86, x + 20, 128], fill=PAPER if daylight else (26, 32, 48), outline=pal["trim"], width=2)
            for row, col in enumerate((MASCOT, MASCOT, WARNING, MASCOT)):
                ry = 93 + row * 8
                draw.rectangle([x - 15, ry, x - 11, ry + 4], fill=col)
                draw.line([x - 7, ry + 2, x + 14, ry + 2], fill=pal["frame"], width=2)
            self._ambient_anchors.append((x + 14, 91))

        elif role == "docs":
            # Compact pinned-notes corkboard
            draw.rectangle([x - 22, 86, x + 22, 124], fill=(176, 132, 84) if daylight else (104, 74, 44), outline=pal["frame"], width=2)
            for nx, ny, col in ((x - 16, 92, PAPER), (x - 2, 95, (255, 240, 170)), (x + 8, 91, (215, 242, 255)), (x - 10, 108, PAPER)):
                draw.rectangle([nx, ny, nx + 10, ny + 10], fill=col)
                draw.point((nx + 5, ny + 1), fill=ACCENT)

        elif role == "assets":
            # Color palette swatch board + pinned sketches
            draw.rectangle([x - 22, 86, x + 22, 124], fill=pal["panel"], outline=pal["trim"], width=2)
            swatches = (ACCENT, WARNING, MASCOT, NEON_CYAN, NEON_MAGENTA, (150, 90, 220))
            for idx, col in enumerate(swatches):
                sx = x - 17 + (idx % 3) * 12
                sy = 92 + (idx // 3) * 14
                draw.rectangle([sx, sy, sx + 9, sy + 10], fill=col, outline=INK_STRONG)

        elif role == "ops":
            # Patch-panel / blinking relay rack
            draw.rectangle([x - 18, 86, x + 18, 134], fill=(28, 32, 46), outline=pal["trim"], width=2)
            for row in range(4):
                ry = 92 + row * 10
                draw.line([x - 12, ry + 3, x + 4, ry + 3], fill=pal["trim"], width=2)
                self._ambient_anchors.append((x + 10, ry + 2))

    def _paint_passive_props(self, draw, w, pal, daylight):
        rng = random.Random(self.style_info.seed + 511)
        slots = [x for x in range(132, w - 40, 164) if not any(wx0 - 26 < x < wx1 + 26 for wx0, _, wx1, _, _ in self._window_rects)]
        if not slots:
            slots = [min(w - 36, 120)]

        for idx, prop in enumerate(self.style_info.props):
            px = slots[idx % len(slots)]
            if prop == "windowsill_cat":
                # Place curled pixel cat on the first residential/arch window sill if available
                sill_windows = [r for r in self._window_rects if r[4] in ("residential", "arch", "industrial")]
                if sill_windows:
                    wx0, _, wx1, wy1, _ = sill_windows[rng.randrange(len(sill_windows))]
                    cx = wx0 + 18
                    cy = wy1 - 1
                    cat_col = rng.choice([(226, 146, 72), (76, 74, 88), (234, 230, 222)])
                    draw.ellipse([cx - 8, cy - 8, cx + 8, cy + 1], fill=cat_col, outline=INK_STRONG)
                    draw.ellipse([cx + 4, cy - 10, cx + 11, cy - 3], fill=cat_col, outline=INK_STRONG)
                    draw.point((cx + 5, cy - 11), fill=cat_col)
                    draw.point((cx + 9, cy - 11), fill=cat_col)
                    draw.line([cx - 8, cy - 2, cx - 12, cy - 5], fill=cat_col, width=2)
                continue

            if prop == "potted_plant":
                py = GROUND_Y - 4
                draw.polygon([(px - 8, py - 14), (px + 8, py - 14), (px + 6, py), (px - 6, py)], fill=(176, 98, 62), outline=INK_STRONG)
                draw.ellipse([px - 10, py - 30, px + 2, py - 14], fill=MASCOT_SHADE)
                draw.ellipse([px - 2, py - 34, px + 10, py - 16], fill=MASCOT)
                draw.ellipse([px - 5, py - 26, px + 5, py - 14], fill=MASCOT_HI)

            elif prop == "wall_clock":
                cy = 72
                draw.ellipse([px - 11, cy - 11, px + 11, cy + 11], fill=PAPER if daylight else (218, 222, 234), outline=pal["frame"], width=2)
                draw.line([px, cy, px, cy - 6], fill=INK_STRONG, width=2)
                draw.line([px, cy, px + 5, cy + 2], fill=ACCENT, width=1)

            elif prop == "coffee_machine":
                py = GROUND_Y - 26
                draw.rectangle([px - 14, py, px + 14, GROUND_Y - 4], fill=pal["wainscot"], outline=pal["trim"])
                draw.rectangle([px - 8, py - 16, px + 6, py], fill=(56, 58, 68), outline=INK_STRONG)
                draw.rectangle([px - 5, py - 8, px + 3, py - 1], fill=(24, 24, 30))
                draw.rectangle([px - 3, py - 5, px + 1, py - 1], fill=PAPER)
                draw.point((px + 3, py - 13), fill=MASCOT_HI)

            elif prop == "framed_print":
                draw.rectangle([px - 14, 92, px + 14, 124], fill=PAPER if daylight else (36, 32, 54), outline=pal["frame"], width=2)
                draw.rectangle([px - 10, 96, px + 10, 120], fill=pal["accent2"])
                draw.ellipse([px - 5, 102, px + 5, 112], fill=pal["accent"])

            elif prop == "whiteboard":
                draw.rectangle([px - 24, 90, px + 24, 128], fill=(244, 246, 248) if daylight else (196, 204, 214), outline=pal["frame"], width=2)
                draw.rectangle([px - 18, 97, px - 6, 107], outline=ACCENT, width=1)
                draw.line([px - 6, 102, px + 4, 102], fill=INK_STRONG, width=1)
                draw.rectangle([px + 4, 97, px + 18, 107], outline=MASCOT_SHADE, width=1)
                draw.line([px - 16, 116, px + 14, 116], fill=(40, 110, 180), width=1)

    # ------------------------------------------------------------------
    # Foreground Strip, Doors, Furniture & Effects
    # ------------------------------------------------------------------

    def _static_strip(self):
        daylight = self.ctx.is_daylight()
        key = (self.version, daylight, self.door_style)
        if self._strip_key != key:
            strip = Image.new("RGBA", (self.length + WIDTH, HEIGHT), (0, 0, 0, 0))
            draw = ImageDraw.Draw(strip)
            self._draw_exit(strip, draw, EXIT_X)
            for index, item in enumerate(self.items):
                if item and item.name not in self.born and item.name not in self.dying:
                    self._draw_item(strip, draw, item, ROOM_FIRST_X + index * ROOM_SLOT, False, 0.0)
            self._strip, self._strip_key = strip, key
        return self._strip

    def _draw_door_frame_accent(self, draw, center_x):
        """Subtle architectural frame behind interior doors matching room.door_style."""
        pal = self.style_info.palette(self.ctx.is_daylight())
        ds = self.door_style
        if ds == "arch":
            draw.arc([center_x - 52, GROUND_Y - 144, center_x + 52, GROUND_Y - 76], 180, 360, fill=pal["trim"], width=3)
        elif ds == "curtain":
            draw.rectangle([center_x - 52, GROUND_Y - 134, center_x + 52, GROUND_Y - 124], fill=pal["accent"])
            draw.rectangle([center_x - 52, GROUND_Y - 124, center_x - 42, GROUND_Y], fill=pal["wall_alt"])
            draw.rectangle([center_x + 42, GROUND_Y - 124, center_x + 52, GROUND_Y], fill=pal["wall_alt"])
        elif ds == "sliding":
            draw.rectangle([center_x - 52, GROUND_Y - 134, center_x + 52, GROUND_Y - 128], fill=pal["frame"])
            draw.line([center_x - 44, GROUND_Y - 131, center_x + 44, GROUND_Y - 131], fill=pal["accent"], width=2)
        elif ds == "industrial":
            draw.rectangle([center_x - 52, GROUND_Y - 134, center_x + 52, GROUND_Y - 127], fill=WARNING)
            for hx in range(int(center_x) - 48, int(center_x) + 46, 14):
                draw.line([hx, GROUND_Y - 134, hx + 6, GROUND_Y - 127], fill=INK_STRONG, width=3)

    def _draw_exit(self, view, draw, center_x):
        if self.ctx.draw_exit is not None:
            self.ctx.draw_exit(view, draw, center_x)
            return
        # Clean fallback exit door for standalone usage/testing
        left, top = int(center_x - 36), GROUND_Y - 116
        draw.rectangle([left, top, left + 72, GROUND_Y], fill=(64, 58, 52), outline=ACCENT, width=3)
        draw.rectangle([left + 8, top + 8, left + 64, GROUND_Y - 2], fill=(42, 38, 36))
        label = self.ctx.ui.get("exit", "exit")
        font = _get_font(10, True)
        tw = draw.textlength(label, font=font)
        draw.rounded_rectangle([center_x - tw / 2 - 10, top + 34, center_x + tw / 2 + 10, top + 52], radius=3, fill=PAPER, outline=INK_STRONG)
        draw.text((center_x - tw / 2, top + 37), label, font=font, fill=INK_STRONG)

    def _draw_plaque(self, draw, center_x, top, name, highlighted, neon=False, locked=False, width_limit=ROOM_SLOT - 14):
        if self.ctx.draw_plaque is not None:
            self.ctx.draw_plaque(draw, center_x, top, name, highlighted, neon=neon, locked=locked, width_limit=width_limit)
            return
        theme = self.ctx.current_theme()
        font = self.ctx.font_plaque or _get_font(9, True)
        label = name
        while label and draw.textlength(label, font=font) > width_limit:
            label = label[:-1]
        if label != name:
            label = label[:-1] + "…" if label else "…"
        tw = draw.textlength(label, font=font)
        left, right = center_x - tw / 2 - 5, center_x + tw / 2 + 5
        if highlighted:
            fill, outline, tc = ACCENT, None, INK_STRONG
        elif neon:
            fill, outline, tc = theme["neon_bg"], theme["neon_outline"], theme["neon_text"]
        else:
            fill, outline, tc = theme["plaque_bg"], theme["plaque_outline"], theme["plaque_text"]
        draw.rounded_rectangle([left, top, right, top + 13], radius=3, fill=fill, outline=outline)
        draw.text((left + 5, top + 1), label, font=font, fill=tc)

    def _draw_door(self, view, draw, center_x, item, highlighted):
        self._draw_door_frame_accent(draw, center_x)
        if self.ctx.draw_door is not None:
            self.ctx.draw_door(
                view,
                draw,
                center_x,
                "folder",
                highlighted,
                item.name,
                neon=item.category == "project",
                locked=item.category in ("hidden", "vault"),
                label_width_limit=ROOM_SLOT - 14,
            )
            return
        # Clean fallback door styled by self.door_style
        pal = self.style_info.palette(self.ctx.is_daylight())
        left, top = int(center_x - 38), GROUND_Y - 120
        fill = pal["accent"] if highlighted else pal["panel"]
        draw.rectangle([left, top, left + 76, GROUND_Y], fill=fill, outline=pal["frame"], width=3)
        inner = (24, 30, 42) if not highlighted else (255, 232, 185)
        draw.rectangle([left + 8, top + 10, left + 68, GROUND_Y - 2], fill=inner)
        if self.door_style == "sliding":
            draw.line([center_x, top + 10, center_x, GROUND_Y - 2], fill=pal["frame"], width=2)
        else:
            draw.ellipse([left + 56, top + 64, left + 62, top + 70], fill=WARNING)
        self._draw_plaque(
            draw,
            center_x,
            top - 18,
            item.name,
            highlighted,
            neon=item.category == "project",
            locked=item.category in ("hidden", "vault"),
        )

    def _draw_item(self, view, draw, item, center_x, highlighted, now):
        if item.kind == "door":
            self._draw_door(view, draw, center_x, item, highlighted)
        else:
            self._draw_object(view, draw, item, center_x, highlighted, now)

    def _draw_object(self, view, draw, item, center_x, highlighted, now):
        sprite = FURNITURE.get(item.category, item.name)
        left, top = int(center_x - sprite.width / 2), GROUND_Y - sprite.height
        shadow = self.ctx.current_theme().get("shadow", (176, 174, 166))
        draw.ellipse([center_x - 40, GROUND_Y - 4, center_x + 40, GROUND_Y + 4], fill=shadow)
        if highlighted:
            draw.rounded_rectangle([left - 6, top - 6, left + sprite.width + 6, GROUND_Y + 2], radius=6, outline=ACCENT, width=3)
            arrow_y = top - 34 + int(math.sin(now * 5) * 3)
            draw.polygon([(center_x - 8, arrow_y), (center_x + 8, arrow_y), (center_x, arrow_y + 10)], fill=ACCENT)
        view.alpha_composite(sprite, (left, top))
        self._draw_plaque(draw, center_x, top - 20 if not highlighted else top - 22, item.name, highlighted, width_limit=ROOM_SLOT - 14)

    def _effect_sprite(self, item):
        if item.name not in self._effect_sprites:
            layer = Image.new("RGBA", (ROOM_SLOT, GROUND_Y + 8), (0, 0, 0, 0))
            self._draw_item(layer, ImageDraw.Draw(layer), item, ROOM_SLOT / 2, False, 0.0)
            bbox = layer.getbbox()
            top = bbox[1] if bbox else 0
            self._effect_sprites[item.name] = layer.crop((0, top, ROOM_SLOT, GROUND_Y + 2))
        return self._effect_sprites[item.name]

    def _draw_changes(self, view, camera_left, now):
        for changes, effect, duration in ((self.born, hologram, HOLOGRAM_SECONDS), (self.dying, burn, GONE_SECONDS)):
            for name, times in list(changes.items()):
                requested_at, seen_at = times
                center_x = ROOM_FIRST_X + self.lot_index.get(name, 0) * ROOM_SLOT - camera_left
                if seen_at is None and 0 <= center_x <= WIDTH:
                    seen_at = times[1] = now
                expired = (now - seen_at >= duration) if seen_at else now - requested_at > PENDING_EFFECT_SECONDS
                if expired or name not in self.lot_index:
                    if changes is self.dying:
                        self._forget(name)
                    else:
                        del self.born[name]
                        self.version += 1
                    continue
                if seen_at is None:
                    continue
                sprite = effect(self._effect_sprite(self.items[self.lot_index[name]]), now - seen_at)
                view.paste(sprite, (int(center_x - sprite.width / 2), GROUND_Y + 2 - sprite.height), sprite)

    def draw_foreground(self, view, camera_left, target_name, now, interaction=None, avatar_x=None):
        if now - self.drawn_at > REPEATED_CHANGE_SECONDS * 2 and None in self.items:
            self._set_slots([item for item in self.items if item])
        self.drawn_at = now
        strip = self._static_strip()
        left = min(max(0, int(camera_left)), max(0, strip.width - WIDTH))
        view.alpha_composite(strip.crop((left, 0, left + WIDTH, HEIGHT)))

        # Subtle nighttime glow around monitors and doors
        daylight = self.ctx.is_daylight()
        if not daylight:
            pal = self.style_info.palette(False)
            for index, item in enumerate(self.items):
                if not item or item.name in self.born or item.name in self.dying:
                    continue
                cx = ROOM_FIRST_X + index * ROOM_SLOT - camera_left
                if -56 < cx < WIDTH + 56:
                    if item.kind == "door":
                        glow = NIGHT_GLOW.radial(68, 56, pal["accent"], max_alpha=28, power=2.0)
                        NIGHT_GLOW.blit(view, glow, cx, GROUND_Y - 58)
                    elif item.category in ("code", "video", "studio"):
                        col = NEON_CYAN if item.category == "code" else (MASCOT_HI if item.category == "studio" else (120, 170, 255))
                        glow = NIGHT_GLOW.radial(58, 48, col, max_alpha=38, power=2.0)
                        NIGHT_GLOW.blit(view, glow, cx, GROUND_Y - 64)

        draw = ImageDraw.Draw(view)
        target_item = None
        target_cx = None
        if target_name in self.lot_index and target_name not in self.born and target_name not in self.dying:
            target_item = self.items[self.lot_index[target_name]]
            target_cx = self.lot_x(target_item.name) - camera_left
            self._draw_item(view, draw, target_item, target_cx, True, now)

        if interaction:
            sprite_w, sprite_h = (88, 112)
            if target_item is not None and target_item.kind == "door":
                sprite_w, sprite_h = (84, 120)
            draw_interaction_fx(
                view,
                draw,
                target_item,
                target_cx,
                sprite_w,
                sprite_h,
                interaction,
                now,
                avatar_x,
                GROUND_Y,
            )

        self._draw_changes(view, camera_left, now)
