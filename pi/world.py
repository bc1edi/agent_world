#!/usr/bin/env python3
import json
import math
import os
import random
import socket
import threading
import time
import zlib
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFont, ImageOps

from cast import Cast, CastSprites, Crowd, Passers
from effects import draw_effects, live_effects
from materialize import GONE_SECONDS, HOLOGRAM_SECONDS, burn, hologram
from citymap import CityMapView, CityStyle
from sun import TWILIGHT_STEPS, Sky
from weather import Weather, WeatherFx

WIDTH, HEIGHT = 480, 320
BASE_DIR = Path(__file__).resolve().parent
FRAMEBUFFER = os.environ.get("AGENT_WORLD_FB", "/dev/fb1")
PROFILE_NAME = os.environ.get("AGENT_WORLD_PROFILE", "claude")


def load_profile(folder, name):
    """Il profilo pubblico, più le scelte di casa (indirizzi, lingua) in <nome>.local.json, che resta fuori dal repo."""
    profile = json.loads((folder / f"{name}.json").read_text())
    local = folder / f"{name}.local.json"
    if local.exists():
        profile.update(json.loads(local.read_text()))
    return profile


PROFILE = load_profile(BASE_DIR / "profiles", PROFILE_NAME)
UDP_PORT = int(os.environ.get("AGENT_WORLD_PORT", PROFILE["port"]))
ALLOWED_SENDERS = set(os.environ.get("AGENT_WORLD_ALLOWED", ",".join(PROFILE["allowed_senders"])).split(","))
PROTAGONIST_NAME = PROFILE["protagonist"]["name"]
SPRITE_PREFIX = PROFILE["protagonist"]["sprites"]
ROOT_LABEL = PROFILE["root_label"]
UI_TEXTS = {
    "it": {"idle": "IN PAUSA", "working": "LAVORA", "waiting": "TI ASPETTA", "done": "FATTO", "error": "ERRORE",
           "exit": "esci", "inside": "dentro", "files": "file"},
    "en": {"idle": "IDLE", "working": "WORKING", "waiting": "WAITING", "done": "DONE", "error": "ERROR",
           "exit": "exit", "inside": "inside", "files": "files"},
}
UI = UI_TEXTS[PROFILE.get("language", "it")]
MAP_PATH = Path(os.environ.get("AGENT_WORLD_MAP", BASE_DIR / "map.json"))
LOCATION_PATH = Path(os.environ.get("AGENT_WORLD_LOCATION", BASE_DIR / "location.json"))

FRAMES_PER_SECOND = 20
SESSION_FORGET_SECONDS = 30 * 60
IDLE_WANDER_SECONDS = 12
MAP_CHECK_SECONDS = 5

HEADER_HEIGHT = 24
GROUND_Y = 292
LOT_WIDTH = 230
FIRST_LOT_X = 190
EXIT_X = 60
WALK_SPEED_MIN = 75
WALK_SPEED_MAX = 300
WALK_ACCELERATION_PER_PIXEL = 0.9
WALK_FRAMES_PER_PIXEL = 0.14
CAMERA_DEADZONE = 90
TELEPORT_DISTANCE = 700
TELEPORT_LANDING = 200
PIXEL_SCALE = 2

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
PLAQUE_DARK = (18, 22, 58)

STATE_BADGES = {
    "idle": (UI["idle"], MUTED, PAPER),
    "working": (UI["working"], ACCENT, PAPER),
    "waiting": (UI["waiting"], WARNING, INK_STRONG),
    "done": (UI["done"], MASCOT_SHADE, PAPER),
    "error": (UI["error"], DESTRUCTIVE, PAPER),
}


THEME_FIXED = "AGENT_WORLD_THEME" in os.environ
THEME_NAME = os.environ.get("AGENT_WORLD_THEME", "light")
THEMES = {
    "dark": {
        "daylight": False,
        "ground": (12, 13, 34), "ground_edge": (46, 92, 120), "ground_dash": (40, 48, 90),
        "sidewalk": (24, 26, 52), "shadow": (6, 6, 18), "pole": (8, 9, 22), "lamp": (255, 200, 120),
        "header_bg": (0, 0, 0), "header_text": PAPER, "header_muted": (170, 168, 160),
        "chip_bg": (0, 0, 0), "chip_text": PAPER, "crumb": (200, 198, 190),
        "plaque_bg": PLAQUE_DARK, "plaque_outline": (60, 140, 170), "plaque_text": NEON_CYAN,
        "neon_bg": (40, 8, 40), "neon_outline": NEON_MAGENTA, "neon_text": NEON_MAGENTA,
        "exit_bg": (16, 40, 34), "exit_text": MASCOT_HI,
        "map_bg": (10, 11, 30), "map_grid": (16, 18, 44), "map_road": (46, 52, 90),
        "map_inner": (18, 20, 48), "map_inner_outline": (30, 34, 70), "map_text": PAPER, "map_muted": (150, 156, 190),
        "map_plot": (20, 22, 50), "map_label_bg": (10, 11, 30), "map_label_text": (200, 204, 225),
    },
    "light": {
        "daylight": True,
        "ground": (214, 212, 204), "ground_edge": (90, 88, 82), "ground_dash": (240, 239, 234),
        "sidewalk": (232, 230, 222), "shadow": (176, 174, 166), "pole": (110, 108, 100), "lamp": (255, 214, 140),
        "header_bg": PAPER, "header_text": (38, 37, 30), "header_muted": (90, 88, 82),
        "chip_bg": (239, 238, 232), "chip_text": (38, 37, 30), "crumb": (90, 88, 82),
        "plaque_bg": (255, 255, 255), "plaque_outline": (200, 198, 190), "plaque_text": (38, 37, 30),
        "neon_bg": (255, 241, 230), "neon_outline": ACCENT, "neon_text": (184, 54, 0),
        "exit_bg": (210, 250, 230), "exit_text": MASCOT_SHADE,
        "map_bg": PAPER, "map_grid": (236, 235, 230), "map_road": (208, 206, 198),
        "map_inner": (255, 255, 255), "map_inner_outline": (216, 214, 206), "map_text": (38, 37, 30), "map_muted": (90, 88, 82),
        "map_plot": (255, 255, 255), "map_label_bg": PAPER, "map_label_text": (38, 37, 30),
    },
}
THEME = THEMES.get(THEME_NAME, THEMES["light"])
DAYLIGHT_WARMTH = np.array([1.0, 0.99, 0.965], dtype=np.float32)
DAYLIGHT_BASE = float(os.environ.get("AGENT_WORLD_DAY_BASE", "0.34"))
DAYLIGHT_GAIN = float(os.environ.get("AGENT_WORLD_DAY_GAIN", "0.66"))
DAYLIGHT_CHROMA = float(os.environ.get("AGENT_WORLD_DAY_CHROMA", "1.45"))
DAY_SKY_TOP = (206, 224, 234)
DAY_SKY_HORIZON = (247, 247, 244)


def daylight(image, haze=0.0, base=None, gain=None, chroma_strength=None):
    if not THEME["daylight"]:
        return image
    base = DAYLIGHT_BASE if base is None else base
    gain = DAYLIGHT_GAIN if gain is None else gain
    chroma_strength = DAYLIGHT_CHROMA if chroma_strength is None else chroma_strength
    pixels = np.asarray(image.convert("RGBA")).astype(np.float32) / 255
    rgb, alpha = pixels[..., :3], pixels[..., 3:]
    luminance = rgb @ np.array([0.299, 0.587, 0.114], dtype=np.float32)
    chroma = rgb - luminance[..., None]
    lifted = (base + gain * luminance)[..., None] * DAYLIGHT_WARMTH + chroma * chroma_strength
    if haze:
        lifted = lifted * (1 - haze) + np.array(DAY_SKY_HORIZON, dtype=np.float32) / 255 * haze
    result = np.concatenate([np.clip(lifted, 0, 1), alpha], axis=-1)
    return Image.fromarray((result * 255).astype(np.uint8), "RGBA")


def day_sky():
    sky = Image.new("RGB", (WIDTH, HEIGHT))
    draw = ImageDraw.Draw(sky)
    for y in range(HEIGHT):
        progress = min(1.0, max(0.0, (y - HEADER_HEIGHT) / (GROUND_Y - 80 - HEADER_HEIGHT)))
        draw.line([0, y, WIDTH, y], fill=tuple(int(top + (bottom - top) * progress) for top, bottom in zip(DAY_SKY_TOP, DAY_SKY_HORIZON)))
    draw.ellipse([360, 46, 404, 90], fill=(255, 238, 205))
    rng = random.Random(7)
    for _ in range(6):
        x, y, width = rng.randint(0, WIDTH), rng.randint(40, 130), rng.randint(40, 90)
        draw.rounded_rectangle([x, y, x + width, y + 10], radius=5, fill=(255, 255, 255))
        draw.rounded_rectangle([x + width // 4, y - 6, x + width * 3 // 4, y + 4], radius=5, fill=(255, 255, 255))
    return sky


def load_font(name, size):
    return ImageFont.truetype(f"/usr/share/fonts/truetype/dejavu/{name}", size)


FONT_TITLE = load_font("DejaVuSans-Bold.ttf", 13)
FONT_TEXT = load_font("DejaVuSans.ttf", 11)
FONT_PLAQUE = load_font("DejaVuSans-Bold.ttf", 9)
FONT_BUBBLE = load_font("DejaVuSans-Bold.ttf", 18)


def fit_text(draw, text, font, max_width):
    if draw.textlength(text, font=font) <= max_width:
        return text
    while text and draw.textlength(text + "…", font=font) > max_width:
        text = text[:-1]
    return text + "…"


def is_file_name(name):
    return "." in name.strip(".") or name == "file protetto"


def scaled(image, factor=PIXEL_SCALE):
    return image.resize((image.width * factor, image.height * factor), Image.NEAREST)


POSE_FRAME_COUNTS = {"type": 4, "scratch": 4, "cheer": 4, "back": 1}
POSE_FRAMES_PER_SECOND = {"type": 6, "scratch": 4, "cheer": 5, "back": 1}
CHEER_SECONDS = 4
ENTER_SECONDS = 0.5


def load_sprites():
    folder = BASE_DIR / "sprites"
    stand = Image.open(folder / f"{SPRITE_PREFIX}-stand.png").convert("RGBA")
    sheet = Image.open(folder / f"{SPRITE_PREFIX}-walk.png").convert("RGBA")
    frame_width = sheet.width // 8
    walk_right = [sheet.crop((index * frame_width, 0, (index + 1) * frame_width, sheet.height)) for index in range(8)]
    sprites = {
        "stand_right": stand,
        "stand_left": ImageOps.mirror(stand),
        "walk_right": walk_right,
        "walk_left": [ImageOps.mirror(frame) for frame in walk_right],
        "fallen": Image.open(folder / f"{SPRITE_PREFIX}-fallen.png").convert("RGBA"),
    }
    for pose, count in POSE_FRAME_COUNTS.items():
        path = folder / f"{SPRITE_PREFIX}-{pose}.png"
        if not path.exists():
            continue
        strip = Image.open(path).convert("RGBA")
        width = strip.width // count
        frames = [strip.crop((index * width, 0, (index + 1) * width, strip.height)) for index in range(count)]
        sprites[f"{pose}_right"] = frames
        sprites[f"{pose}_left"] = [ImageOps.mirror(frame) for frame in frames]
    return sprites


SPRITES = load_sprites()
CAST_CONFIG = PROFILE.get("cast")
CAST = None
if CAST_CONFIG:
    CAST = Cast(CAST_CONFIG, CastSprites(BASE_DIR / "sprites", CAST_CONFIG["sprites"], sorted(set(CAST_CONFIG["by_kind"].values()) | {CAST_CONFIG["web"], CAST_CONFIG["long"]})),
                GROUND_Y, EXIT_X)
    PASSERS = Passers(CAST.sprites, GROUND_Y)
    CROWD = Crowd(GROUND_Y)
else:
    PASSERS = CROWD = None


class Scenery:
    LAYER_PARALLAX = {"sky": 0.05, "far": 0.18, "mid": 0.5, "front": 1.35}
    FRONT_POLE_SPACING = 620
    DOOR_TILES = {
        "folder": (224, 16, 272, 80),
        "folder_open": (224, 96, 272, 160),
        "file": (48, 16, 96, 80),
        "file_open": (224, 176, 272, 240),
    }
    TOWER_SPECS = [
        {"box": (0, 35, 85, 209), "roof": 36, "floor": (104, 126), "base": 148},
        {"box": (197, 0, 298, 209), "roof": 52, "floor": (69, 86), "base": 188},
        {"box": (308, 47, 402, 209), "roof": 40, "floor": (70, 82), "base": 105},
        {"box": (415, 36, 493, 209), "roof": 30, "floor": (100, 120), "base": 153},
    ]
    PROJECT_TOWER = 1
    PLAIN_TOWERS = [0, 2, 3]
    PROPS = ["control-box-1.png", "control-box-2.png", "control-box-3.png"]

    def __init__(self, folder):
        load = lambda name: Image.open(folder / name).convert("RGBA")
        if THEME["daylight"]:
            self.skies = [day_sky()]
        else:
            self.skies = [load("skyline-a.png").convert("RGB"), load("skyline-b.png").convert("RGB")]
        self.far = daylight(load("buildings-bg.png"), haze=0.6, base=0.5, gain=0.5, chroma_strength=0.8)
        near_strip = load("near-buildings-bg.png")
        if THEME["daylight"]:
            self.mid = daylight(near_strip, haze=0.38, base=0.42, gain=0.58, chroma_strength=1.1)
        else:
            self.mid = ImageEnhance.Brightness(near_strip.convert("RGB")).enhance(0.55).convert("RGBA")
            self.mid.putalpha(near_strip.getchannel("A"))
        self.tower_parts = []
        for spec in self.TOWER_SPECS:
            tower = daylight(near_strip.crop(spec["box"]))
            self.tower_parts.append({
                "roof": scaled(tower.crop((0, 0, tower.width, spec["roof"]))),
                "floor": scaled(tower.crop((0, spec["floor"][0], tower.width, spec["floor"][1]))),
                "base": scaled(tower.crop((0, spec["base"], tower.width, tower.height))),
            })
        tileset = daylight(load("tileset.png"))
        self.doors = {kind: scaled(tileset.crop(box)) for kind, box in self.DOOR_TILES.items()}
        self.exit_arrow = scaled(daylight(load("banner-arrow.png")))
        self.props = [daylight(load(name)) for name in self.PROPS]
        self._buildings = {}

    def tower(self, variant, floors):
        key = ("tower", variant, floors)
        if key not in self._buildings:
            parts = self.tower_parts[variant]
            height = parts["roof"].height + floors * parts["floor"].height + parts["base"].height
            image = Image.new("RGBA", (parts["roof"].width, height))
            y = 0
            image.alpha_composite(parts["roof"], (0, y))
            y += parts["roof"].height
            for _ in range(floors):
                image.alpha_composite(parts["floor"], (0, y))
                y += parts["floor"].height
            image.alpha_composite(parts["base"], (0, y))
            self._buildings[key] = image
        return self._buildings[key]

    def warehouse(self):
        key = ("warehouse",)
        if key not in self._buildings:
            image = Image.new("RGBA", (200, 150))
            draw = ImageDraw.Draw(image)
            draw.polygon([(0, 30), (100, 0), (200, 30)], fill=(34, 38, 70))
            draw.rectangle([0, 30, 199, 149], fill=(28, 32, 60))
            for x in range(6, 200, 12):
                draw.line([x, 34, x, 149], fill=(40, 46, 84))
            draw.rectangle([0, 30, 199, 34], fill=(60, 140, 170))
            self._buildings[key] = daylight(image)
        return self._buildings[key]

    def vault(self):
        key = ("vault",)
        if key not in self._buildings:
            image = Image.new("RGBA", (190, 190))
            draw = ImageDraw.Draw(image)
            draw.rectangle([0, 20, 189, 189], fill=(30, 34, 52))
            draw.rectangle([0, 10, 189, 24], fill=(52, 58, 84))
            for x in range(14, 190, 34):
                draw.rectangle([x, 30, x + 10, 189], fill=(40, 46, 70))
            draw.rectangle([0, 20, 189, 22], fill=(255, 200, 0))
            self._buildings[key] = daylight(image)
        return self._buildings[key]

    @staticmethod
    def vault_door(draw, center_x, highlighted):
        radius = 40
        center_y = GROUND_Y - radius - 6
        draw.rectangle([center_x - radius - 6, GROUND_Y - 2 * radius - 14, center_x + radius + 6, GROUND_Y], fill=(20, 22, 34))
        draw.ellipse([center_x - radius, center_y - radius, center_x + radius, center_y + radius],
                     fill=(150, 156, 170) if highlighted else (110, 116, 130), outline=(60, 64, 80), width=4)
        draw.ellipse([center_x - 12, center_y - 12, center_x + 12, center_y + 12], outline=(40, 44, 58), width=4)
        for angle in range(0, 360, 60):
            radians = math.radians(angle)
            draw.line([center_x + math.cos(radians) * 12, center_y + math.sin(radians) * 12,
                       center_x + math.cos(radians) * 26, center_y + math.sin(radians) * 26], fill=(40, 44, 58), width=3)
        draw_padlock(draw, center_x + radius - 6, center_y - radius + 2)

    @staticmethod
    def _tile(view, layer, offset, top, opaque=False):
        x = -int(offset) % layer.width - layer.width
        while x < WIDTH:
            if opaque:
                view.paste(layer, (x, top))
            else:
                view.alpha_composite(layer, (x, top))
            x += layer.width

    def backdrop(self, path, travel):
        key = (path, int(travel))
        if getattr(self, "_backdrop_key", None) != key:
            self._backdrop_key = key
            self._backdrop = self._compose_backdrop(path, travel)
        return self._backdrop.copy()

    def _compose_backdrop(self, path, travel):
        view = Image.new("RGBA", (WIDTH, HEIGHT), (DAY_SKY_HORIZON if THEME["daylight"] else (13, 14, 44)) + (255,))
        sky = self.skies[len(path) % len(self.skies)]
        self._tile(view, sky, travel * self.LAYER_PARALLAX["sky"], 0 if THEME["daylight"] else HEADER_HEIGHT - 84, opaque=True)
        self._tile(view, self.far, travel * self.LAYER_PARALLAX["far"], GROUND_Y - self.far.height - 70)
        self._tile(view, self.mid, travel * self.LAYER_PARALLAX["mid"], GROUND_Y - self.mid.height - 8)
        draw = ImageDraw.Draw(view)
        draw.rectangle([0, GROUND_Y - 8, WIDTH, GROUND_Y], fill=THEME["sidewalk"])
        draw.rectangle([0, GROUND_Y, WIDTH, HEIGHT], fill=THEME["ground"])
        draw.rectangle([0, GROUND_Y, WIDTH, GROUND_Y + 2], fill=THEME["ground_edge"])
        dash_offset = int(travel) % 40
        for x in range(-dash_offset, WIDTH, 40):
            draw.rectangle([x, GROUND_Y + 16, x + 20, GROUND_Y + 17], fill=THEME["ground_dash"])
        return view

    def foreground(self, draw, travel):
        spacing = self.FRONT_POLE_SPACING
        offset = travel * self.LAYER_PARALLAX["front"]
        x = -int(offset) % spacing - spacing // 2
        while x < WIDTH + spacing:
            draw.rectangle([x - 2, 64, x + 2, HEIGHT], fill=THEME["pole"])
            draw.rectangle([x - 2, 64, x + 22, 68], fill=THEME["pole"])
            draw.rectangle([x + 14, 68, x + 26, 73], fill=THEME["lamp"])
            draw.rectangle([x - 6, HEIGHT - 8, x + 6, HEIGHT], fill=THEME["pole"])
            x += spacing


def draw_padlock(draw, x, y):
    draw.arc([x - 5, y - 9, x + 5, y + 1], 180, 360, fill=WARNING, width=2)
    draw.rectangle([x - 7, y - 3, x + 7, y + 8], fill=WARNING)
    draw.rectangle([x - 1, y + 1, x + 1, y + 5], fill=INK_STRONG)


SCENERY = Scenery(BASE_DIR / "scenery" / "warped")


class Facades:
    WIDTH_1X, HEIGHT_1X = 104, 120
    DOOR_LEFT_1X, DOOR_RIGHT_1X = 26, 78
    SIGN_TEXT = {
        "gallery": "GALLERIA",
        "cinema": "CINEMA",
        "library": "BIBLIOTECA",
        "music": "MUSICA",
        "market": "MERCATO",
        "studio": "STUDIO 3D",
    }

    def __init__(self):
        self.sign_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 8)
        self._cache = {}

    def get(self, building_type):
        if building_type not in self._cache:
            image = Image.new("RGBA", (self.WIDTH_1X, self.HEIGHT_1X))
            draw = ImageDraw.Draw(image)
            draw.fontmode = "1"
            getattr(self, "_draw_" + building_type)(draw, random.Random(building_type))
            self._cache[building_type] = scaled(daylight(image))
        return self._cache[building_type]

    def _sign(self, draw, top, text, background, foreground, outline=None):
        text_width = draw.textlength(text, font=self.sign_font)
        left = (self.WIDTH_1X - text_width) / 2 - 4
        draw.rectangle([left, top, left + text_width + 8, top + 11], fill=background, outline=outline)
        draw.text((left + 4, top + 1), text, font=self.sign_font, fill=foreground)

    def _body(self, draw, top, color, trim):
        draw.rectangle([0, top, self.WIDTH_1X - 1, self.HEIGHT_1X - 1], fill=color)
        draw.rectangle([0, top, self.WIDTH_1X - 1, top + 2], fill=trim)
        draw.rectangle([self.DOOR_LEFT_1X - 3, 50, self.DOOR_RIGHT_1X + 2, self.HEIGHT_1X - 1], fill=tuple(c // 2 for c in color))

    def _draw_gallery(self, draw, rng):
        self._body(draw, 4, (44, 30, 74), NEON_MAGENTA)
        self._sign(draw, 12, self.SIGN_TEXT["gallery"], (24, 10, 40), NEON_MAGENTA, NEON_MAGENTA)
        palette = [ACCENT, MASCOT, NEON_CYAN, WARNING, NEON_MAGENTA, PAPER]
        for left in (3, self.DOOR_RIGHT_1X + 6):
            draw.rectangle([left, 34, left + 19, 106], fill=(16, 12, 30), outline=(120, 90, 160))
            for frame_top in range(38, 100, 22):
                draw.rectangle([left + 3, frame_top, left + 16, frame_top + 15], fill=(200, 180, 140))
                draw.rectangle([left + 4, frame_top + 1, left + 15, frame_top + 14], fill=rng.choice(palette))
                draw.rectangle([left + 6, frame_top + 6, left + 11, frame_top + 11], fill=rng.choice(palette))

    def _draw_cinema(self, draw, rng):
        self._body(draw, 10, (70, 16, 34), (255, 120, 60))
        draw.rectangle([8, 2, self.WIDTH_1X - 9, 30], fill=(30, 6, 16), outline=WARNING)
        self._sign(draw, 10, self.SIGN_TEXT["cinema"], (30, 6, 16), WARNING)
        for left in (4, self.DOOR_RIGHT_1X + 6):
            draw.rectangle([left, 40, left + 18, 82], fill=(20, 10, 20), outline=WARNING)
            draw.rectangle([left + 2, 42, left + 16, 80], fill=rng.choice([NEON_CYAN, ACCENT, MASCOT]))
            draw.ellipse([left + 5, 50, left + 13, 58], fill=PAPER)
            draw.polygon([(left + 3, 79), (left + 9, 62), (left + 15, 79)], fill=INK_STRONG)

    def _draw_library(self, draw, rng):
        stone, shade = (82, 78, 104), (56, 52, 76)
        draw.polygon([(0, 22), (self.WIDTH_1X // 2, 2), (self.WIDTH_1X - 1, 22)], fill=stone, outline=PAPER)
        self._body(draw, 22, shade, stone)
        self._sign(draw, 24, self.SIGN_TEXT["library"], stone, INK_STRONG)
        for column_x in (4, 14, self.DOOR_RIGHT_1X + 6, self.DOOR_RIGHT_1X + 16):
            draw.rectangle([column_x, 38, column_x + 6, 112], fill=(150, 146, 170))
            draw.rectangle([column_x - 1, 36, column_x + 7, 38], fill=PAPER)
            draw.line([column_x + 2, 40, column_x + 2, 110], fill=(120, 116, 140))
        draw.rectangle([0, 112, self.WIDTH_1X - 1, 119], fill=stone)
        draw.line([0, 115, self.WIDTH_1X - 1, 115], fill=shade)

    def _draw_music(self, draw, rng):
        self._body(draw, 6, (16, 10, 34), NEON_CYAN)
        self._sign(draw, 12, self.SIGN_TEXT["music"], (10, 6, 24), NEON_CYAN, NEON_CYAN)
        for left in (4, self.DOOR_RIGHT_1X + 6):
            draw.rectangle([left, 36, left + 18, 100], fill=(8, 6, 18), outline=(60, 60, 120))
            draw.ellipse([left + 3, 72, left + 15, 84], fill=(30, 30, 50), outline=(90, 90, 140))
            draw.ellipse([left + 7, 76, left + 11, 80], fill=(90, 90, 140))

    def _draw_market(self, draw, rng):
        self._body(draw, 30, (50, 40, 30), ACCENT)
        self._sign(draw, 8, self.SIGN_TEXT["market"], (40, 20, 10), ACCENT, ACCENT)
        for stripe in range(0, self.WIDTH_1X, 8):
            color = ACCENT if (stripe // 8) % 2 == 0 else PAPER
            draw.rectangle([stripe, 24, stripe + 7, 36], fill=color)
            draw.pieslice([stripe, 32, stripe + 7, 40], 0, 180, fill=color)
        for left in (3, self.DOOR_RIGHT_1X + 5):
            for row in range(3):
                for column in range(2):
                    x, y = left + column * 10, 86 + row * -12
                    draw.rectangle([x, y, x + 8, y + 9], fill=(140, 90, 40), outline=(90, 56, 24))
                    draw.rectangle([x + 2, y + 2, x + 6, y + 4], fill=rng.choice([MASCOT, WARNING, ACCENT, NEON_MAGENTA]))

    def _draw_studio(self, draw, rng):
        self._body(draw, 6, (18, 44, 54), MASCOT)
        self._sign(draw, 12, self.SIGN_TEXT["studio"], (8, 24, 30), MASCOT_HI, MASCOT)
        for left in (4, self.DOOR_RIGHT_1X + 6):
            draw.rectangle([left, 36, left + 18, 100], fill=(8, 22, 28), outline=(40, 100, 110))
            front = [(left + 4, 60), (left + 12, 60), (left + 12, 68), (left + 4, 68)]
            back = [(x + 3, y - 4) for x, y in front]
            for (x1, y1), (x2, y2) in zip(front, front[1:] + front[:1]):
                draw.line([x1, y1, x2, y2], fill=MASCOT_HI)
            for (x1, y1), (x2, y2) in zip(back, back[1:] + back[:1]):
                draw.line([x1, y1, x2, y2], fill=MASCOT_SHADE)
            for (x1, y1), (x2, y2) in zip(front, back):
                draw.line([x1, y1, x2, y2], fill=MASCOT)


FACADES = Facades()


def draw_facade_animation(draw, building_type, left, top, now):
    if building_type == "cinema":
        for index, x in enumerate(range(left + 20, left + 190, 12)):
            lit = (index + int(now * 6)) % 3 == 0
            for y in (top + 6, top + 58):
                draw.rectangle([x, y, x + 3, y + 3], fill=WARNING if lit else (90, 60, 10))
    elif building_type == "music":
        for column_index, base_x in enumerate((left + 12, left + 168)):
            for bar in range(4):
                height = int(10 + 18 * abs(math.sin(now * (3 + bar) + bar * 1.7 + column_index)))
                x = base_x + bar * 7
                draw.rectangle([x, top + 140 - height, x + 4, top + 140], fill=NEON_MAGENTA if bar % 2 else NEON_CYAN)


RECENCY_BRIGHTNESS = {"hot": 1.0, "recent": 1.0, "quiet": 0.72, "asleep": 0.45}
HOT_SECONDS = 2 * 86400
RECENT_SECONDS = 60 * 86400
QUIET_SECONDS = 365 * 86400


def recency_level(modified_at, now):
    if not modified_at:
        return "recent"
    age = now - modified_at
    if age < HOT_SECONDS:
        return "hot"
    if age < RECENT_SECONDS:
        return "recent"
    if age < QUIET_SECONDS:
        return "quiet"
    return "asleep"


_dimmed_cache = {}


def dimmed(image, level, cache_key):
    brightness = RECENCY_BRIGHTNESS[level]
    if brightness >= 1.0:
        return image
    key = (cache_key, level)
    if key not in _dimmed_cache:
        alpha = image.getchannel("A")
        muted = ImageEnhance.Color(image.convert("RGB")).enhance(brightness)
        if THEME["daylight"]:
            faded = Image.blend(muted, Image.new("RGB", muted.size, DAY_SKY_HORIZON), (1 - brightness) * 0.75)
        else:
            faded = ImageEnhance.Brightness(muted).enhance(brightness)
        faded.putalpha(alpha)
        _dimmed_cache[key] = faded
    return _dimmed_cache[key]


def draw_beacon(draw, x, y, now):
    if int(now * 2) % 2 == 0:
        draw.rectangle([x - 2, y - 2, x + 2, y + 2], fill=(255, 60, 60))
        draw.rectangle([x - 4, y, x + 4, y], fill=(255, 120, 120))


class WorldMap:
    def __init__(self, path):
        self.path = path
        self.loaded_mtime = None
        self.root = []
        self.checked_at = 0.0

    def refresh(self, now):
        if now - self.checked_at < MAP_CHECK_SECONDS:
            return False
        self.checked_at = now
        try:
            mtime = self.path.stat().st_mtime
        except OSError:
            return False
        if mtime == self.loaded_mtime:
            return False
        try:
            self.root = json.loads(self.path.read_text())["streets"]
        except (OSError, ValueError, KeyError):
            return False
        self.loaded_mtime = mtime
        return True

    def children(self, street_path):
        nodes = self.root
        for name in street_path:
            node = next((child for child in nodes if child["n"] == name), None)
            if node is None:
                return []
            nodes = node.get("c", [])
        return nodes

    def node(self, street_path):
        nodes, found = self.root, None
        for name in street_path:
            found = next((child for child in nodes if child["n"] == name), None)
            if found is None:
                return None
            nodes = found.get("c", [])
        return found


WORLD_MAP = WorldMap(MAP_PATH)


@dataclass
class Lot:
    name: str
    kind: str
    floors: int = 0
    dirty: int = 0
    building_type: str = None
    modified_at: float = 0.0


class Street:
    def __init__(self, path):
        self.path = path
        self.lots = []
        self.lot_index = {}
        self.rebuild_from_map()

    def rebuild_from_map(self):
        visited = [lot for lot in self.lots if lot.kind in ("file", "unknown")]
        self.lots, self.lot_index = [], {}
        for node in WORLD_MAP.children(self.path):
            self._add(Lot(node["n"], node.get("k", "folder"), node.get("f", 0), node.get("d", 0), node.get("t"), node.get("m", 0.0)))
        for lot in visited:
            if lot.name not in self.lot_index:
                self._add(lot)

    def _add(self, lot):
        self.lot_index[lot.name] = len(self.lots)
        self.lots.append(lot)

    @property
    def wraps(self):
        return self.path == ()

    def lot_x(self, name):
        if name not in self.lot_index:
            self._add(Lot(name, "file" if self.path and is_file_name(name) else "unknown"))
        index = self.lot_index[name]
        if self.wraps:
            return LOT_WIDTH // 2 + index * LOT_WIDTH
        return FIRST_LOT_X + index * LOT_WIDTH

    @property
    def length(self):
        if self.wraps:
            return max(3, len(self.lots)) * LOT_WIDTH
        return max(WIDTH, FIRST_LOT_X + len(self.lots) * LOT_WIDTH)

    def _static_strip(self, now):
        key = (WORLD_MAP.loaded_mtime, len(self.lots), int(now // 600), THEME_NAME)
        if getattr(self, "_strip_key", None) != key:
            for lot in list(self.lots):
                self.lot_x(lot.name)
            strip = Image.new("RGBA", (self.length + WIDTH, HEIGHT))
            draw = ImageDraw.Draw(strip)
            if not self.wraps:
                self._draw_exit(strip, draw, EXIT_X)
            repeats = (0, self.length) if self.wraps else (0,)
            for lot in list(self.lots):
                for shift in repeats:
                    center_x = self.lot_x(lot.name) + shift
                    draw.rectangle([center_x - 96, GROUND_Y - 8, center_x + 104, GROUND_Y - 1], fill=THEME["shadow"])
                    self._draw_lot(strip, draw, lot, center_x, False, now, dynamic=False)
            self._strip, self._strip_key = strip, key
        return self._strip

    def draw_foreground(self, view, camera_left, target_name, now):
        strip = self._static_strip(now)
        left = camera_left % self.length if self.wraps else camera_left
        view.alpha_composite(strip.crop((left, 0, left + WIDTH, HEIGHT)))
        draw = ImageDraw.Draw(view)
        for lot in list(self.lots):
            center_x = screen_x(self, self.lot_x(lot.name), camera_left)
            if -LOT_WIDTH < center_x < WIDTH + LOT_WIDTH:
                if lot.name == target_name:
                    self._draw_lot(view, draw, lot, center_x, True, now)
                else:
                    self._draw_lot(view, draw, lot, center_x, False, now, static=False)

    def _draw_lot(self, view, draw, lot, center_x, highlighted, now, static=True, dynamic=True):
        """static: parti che non cambiano (finiscono nella striscia in cache); dynamic: luci e animazioni."""
        variant_seed = zlib.crc32(("/".join(self.path) + "/" + lot.name).encode())
        if lot.kind == "vault":
            if static:
                building = SCENERY.vault()
                view.alpha_composite(building, (int(center_x - building.width / 2), GROUND_Y - building.height))
                Scenery.vault_door(draw, center_x, highlighted)
                self._draw_plaque(draw, center_x, GROUND_Y - building.height - 18, lot.name, highlighted, locked=True)
            return
        if lot.kind == "file":
            if static:
                self._draw_door(view, draw, center_x, "file", highlighted, lot.name)
            return
        if lot.kind == "warehouse":
            if static:
                building = SCENERY.warehouse()
                view.alpha_composite(building, (int(center_x - building.width / 2), GROUND_Y - building.height))
                self._draw_door(view, draw, center_x, "folder", highlighted, lot.name)
            return
        level = recency_level(lot.modified_at, now)
        if lot.building_type in Facades.SIGN_TEXT and lot.kind == "folder":
            building = dimmed(FACADES.get(lot.building_type), level, ("facade", lot.building_type))
            left, top = int(center_x - building.width / 2), GROUND_Y - building.height
            if static:
                view.alpha_composite(building, (left, top))
                self._draw_door(view, draw, center_x, "folder", highlighted, lot.name)
            if dynamic:
                if level in ("hot", "recent"):
                    draw_facade_animation(draw, lot.building_type, left, top, now)
                if level == "hot":
                    draw_beacon(draw, center_x, top - 4, now)
            return
        variant = Scenery.PROJECT_TOWER if lot.kind == "project" else Scenery.PLAIN_TOWERS[variant_seed % len(Scenery.PLAIN_TOWERS)]
        building = dimmed(SCENERY.tower(variant, lot.floors + 1), level, ("tower", variant, lot.floors + 1))
        if static:
            view.alpha_composite(building, (int(center_x - building.width / 2), GROUND_Y - building.height))
            if lot.kind != "project" and lot.kind != "hidden":
                prop = SCENERY.props[variant_seed % len(SCENERY.props)]
                if variant_seed % 3 == 0:
                    view.alpha_composite(prop, (int(center_x + LOT_WIDTH / 2 - prop.width / 2), GROUND_Y - prop.height))
            self._draw_door(view, draw, center_x, "folder", highlighted, lot.name, neon=lot.kind == "project",
                            locked=lot.kind == "hidden")
            if lot.dirty:
                draw_scaffold(draw, center_x + building.width / 2 - 10, GROUND_Y - building.height + 30)
        if dynamic and level == "hot":
            draw_beacon(draw, center_x, GROUND_Y - building.height - 4, now)

    @staticmethod
    def _draw_door(view, draw, center_x, kind, highlighted, name, neon=False, locked=False, label_width_limit=LOT_WIDTH - 40):
        door = SCENERY.doors[kind + "_open" if highlighted else kind]
        top = GROUND_Y - door.height
        view.alpha_composite(door, (int(center_x - door.width / 2), top))
        Street._draw_plaque(draw, center_x, top - 18, name, highlighted, neon=neon, locked=locked, width_limit=label_width_limit)

    @staticmethod
    def _draw_plaque(draw, center_x, top, name, highlighted, neon=False, locked=False, width_limit=LOT_WIDTH - 40):
        label = fit_text(draw, name, FONT_PLAQUE, width_limit)
        label_width = draw.textlength(label, font=FONT_PLAQUE)
        extra = 14 if locked else 0
        left, right = center_x - label_width / 2 - 5 - extra / 2, center_x + label_width / 2 + 5 + extra / 2
        if highlighted:
            fill, outline, text_color = ACCENT, None, INK_STRONG
        elif neon:
            fill, outline, text_color = THEME["neon_bg"], THEME["neon_outline"], THEME["neon_text"]
        else:
            fill, outline, text_color = THEME["plaque_bg"], THEME["plaque_outline"], THEME["plaque_text"]
        draw.rounded_rectangle([left, top, right, top + 13], radius=3, fill=fill, outline=outline)
        draw.text((left + 5 + extra, top + 1), label, font=FONT_PLAQUE, fill=text_color)
        if locked:
            draw_padlock(draw, left + 9, top + 4)

    @staticmethod
    def _draw_exit(view, draw, center_x):
        """La porta d'uscita ha un colore tutto suo, la scritta e una freccetta."""
        door = exit_door_sprite()
        top = GROUND_Y - door.height
        view.alpha_composite(door, (int(center_x - door.width / 2), top))
        label_width = draw.textlength(UI["exit"], font=FONT_TEXT)
        arrow_width, gap = 7, 5
        left = center_x - (arrow_width + gap + label_width) / 2
        sign_top = top + 34
        draw.rounded_rectangle([left - 7, sign_top, left + arrow_width + gap + label_width + 7, sign_top + 18],
                               radius=3, fill=PAPER, outline=INK_STRONG)
        draw.polygon([(left, sign_top + 9), (left + arrow_width, sign_top + 4), (left + arrow_width, sign_top + 14)],
                     fill=ACCENT)
        draw.text((left + arrow_width + gap, sign_top + 2), UI["exit"], font=FONT_TEXT, fill=INK_STRONG)


_exit_doors = {}


def exit_door_sprite():
    """La stessa porta delle cartelle, con le luci verdi e azzurre ridipinte d'arancione."""
    if THEME_NAME not in _exit_doors:
        door = SCENERY.doors["folder"]
        hsv = np.array(door.convert("RGB").convert("HSV"))
        lit = hsv[..., 1] > 40
        hsv[..., 0] = np.where(lit, 14, hsv[..., 0])
        hsv[..., 1] = np.where(lit, np.maximum(hsv[..., 1], 190), hsv[..., 1])
        hsv[..., 2] = np.where(lit, np.minimum(hsv[..., 2].astype(int) + 40, 255), hsv[..., 2])
        painted = Image.fromarray(hsv, "HSV").convert("RGB").convert("RGBA")
        painted.putalpha(door.getchannel("A"))
        _exit_doors[THEME_NAME] = painted
    return _exit_doors[THEME_NAME]


def draw_scaffold(draw, x, top):
    color = (255, 170, 40)
    for offset in range(0, 70, 14):
        draw.line([x, top + offset, x + 14, top + offset + 14], fill=color, width=2)
        draw.line([x + 14, top + offset, x, top + offset + 14], fill=color, width=1)
    draw.line([x, top, x, top + 84], fill=color, width=2)
    draw.line([x + 14, top, x + 14, top + 84], fill=color, width=2)


streets = {}


def street_at(path):
    if path not in streets:
        streets[path] = Street(path)
    return streets[path]


ROOM_SLOT = 132
ROOM_FIRST_X = 214
STAND_BESIDE = 66
PENDING_EFFECT_SECONDS = 120
REPEATED_CHANGE_SECONDS = 15
MAX_CHANGES_PER_MESSAGE = 8
ROOM_HOME_X = 130
ROOM_THEMES = {
    "light": {"wall": (238, 234, 224), "wainscot": (220, 210, 192), "trim": (176, 160, 136), "floor": (196, 160, 118),
              "plank": (176, 140, 100), "window_sky": (206, 226, 238), "window_city": (170, 186, 204), "lamp_cord": (90, 88, 82)},
    "dark": {"wall": (34, 30, 54), "wainscot": (26, 22, 42), "trim": (60, 54, 90), "floor": (54, 40, 34),
             "plank": (42, 30, 26), "window_sky": (24, 30, 70), "window_city": (40, 50, 96), "lamp_cord": (90, 90, 120)},
}
ROOM_THEME = ROOM_THEMES["light" if THEME["daylight"] else "dark"]
OBJECT_COLORS = [ACCENT, MASCOT, NEON_CYAN, WARNING, NEON_MAGENTA, (150, 90, 220), (20, 150, 190)]


class FurnitureMaker:
    def __init__(self):
        self._cache = {}

    def get(self, category, name):
        variant = zlib.crc32(name.encode()) % 3
        key = (category, variant)
        if key not in self._cache:
            image = Image.new("RGBA", (44, 56))
            draw = ImageDraw.Draw(image)
            painter = getattr(self, "_" + category, self._other)
            painter(draw, random.Random(f"{category}{variant}"))
            self._cache[key] = scaled(image)
        return self._cache[key]

    @staticmethod
    def _code(draw, rng):
        draw.rectangle([2, 34, 41, 37], fill=(140, 96, 60))
        draw.rectangle([4, 38, 6, 55], fill=(110, 74, 46))
        draw.rectangle([37, 38, 39, 55], fill=(110, 74, 46))
        draw.rectangle([10, 12, 33, 30], fill=(30, 30, 40))
        draw.rectangle([12, 14, 31, 28], fill=(16, 22, 34))
        for row in range(5):
            width = rng.randint(5, 16)
            indent = rng.choice([0, 2, 4])
            draw.rectangle([13 + indent, 15 + row * 3, 13 + indent + width, 16 + row * 3], fill=rng.choice(OBJECT_COLORS))
        draw.rectangle([20, 30, 23, 33], fill=(30, 30, 40))
        draw.rectangle([15, 33, 28, 34], fill=(30, 30, 40))

    @staticmethod
    def _doc(draw, rng):
        draw.rectangle([4, 2, 39, 55], fill=(120, 84, 52), outline=(84, 56, 32))
        for shelf_top in (6, 22, 38):
            x = 7
            while x < 36:
                width = rng.randint(2, 4)
                height = rng.randint(10, 13)
                draw.rectangle([x, shelf_top + 14 - height, x + width, shelf_top + 13], fill=rng.choice(OBJECT_COLORS))
                x += width + 1
            draw.rectangle([5, shelf_top + 14, 38, shelf_top + 15], fill=(84, 56, 32))

    @staticmethod
    def _image(draw, rng):
        draw.line([10, 55, 22, 6], fill=(120, 84, 52), width=2)
        draw.line([34, 55, 22, 6], fill=(120, 84, 52), width=2)
        draw.rectangle([6, 10, 37, 36], fill=(250, 248, 240), outline=(120, 84, 52))
        draw.rectangle([9, 13, 34, 33], fill=rng.choice([(206, 226, 238), (255, 241, 230), (210, 250, 230)]))
        draw.ellipse([22, 15, 30, 23], fill=WARNING)
        draw.polygon([(9, 33), (18, 20), (26, 33)], fill=rng.choice([MASCOT, (150, 90, 220), ACCENT]))
        draw.rectangle([4, 36, 39, 38], fill=(120, 84, 52))

    @staticmethod
    def _audio(draw, rng):
        for left in (4, 25):
            draw.rectangle([left, 14, left + 15, 55], fill=(36, 34, 44), outline=(70, 68, 80))
            draw.ellipse([left + 3, 18, left + 12, 27], fill=(60, 58, 72), outline=NEON_CYAN)
            draw.ellipse([left + 2, 32, left + 13, 43], fill=(60, 58, 72), outline=NEON_MAGENTA)
            draw.ellipse([left + 6, 36, left + 9, 39], fill=(20, 20, 26))

    @staticmethod
    def _video(draw, rng):
        draw.rectangle([4, 40, 39, 55], fill=(120, 84, 52), outline=(84, 56, 32))
        draw.rectangle([2, 10, 41, 38], fill=(30, 30, 40))
        draw.rectangle([4, 12, 39, 36], fill=rng.choice([(40, 90, 140), (90, 40, 110), (30, 110, 90)]))
        draw.polygon([(18, 18), (18, 30), (28, 24)], fill=PAPER)

    @staticmethod
    def _archive(draw, rng):
        for left, top in ((4, 38), (22, 38), (12, 21)):
            draw.rectangle([left, top, left + 17, top + 16], fill=(176, 126, 70), outline=(120, 84, 44))
            draw.line([left, top + 5, left + 17, top + 5], fill=(120, 84, 44))
            draw.rectangle([left + 6, top + 8, left + 11, top + 11], fill=PAPER)

    @staticmethod
    def _studio(draw, rng):
        draw.rectangle([12, 34, 31, 55], fill=(220, 218, 210), outline=(150, 148, 140))
        draw.rectangle([10, 32, 33, 35], fill=(240, 238, 232))
        front = [(14, 14), (26, 14), (26, 26), (14, 26)]
        back = [(x + 5, y - 5) for x, y in front]
        for (x1, y1), (x2, y2) in zip(front, front[1:] + front[:1]):
            draw.line([x1, y1, x2, y2], fill=MASCOT_SHADE, width=1)
        for (x1, y1), (x2, y2) in zip(back, back[1:] + back[:1]):
            draw.line([x1, y1, x2, y2], fill=MASCOT, width=1)
        for (x1, y1), (x2, y2) in zip(front, back):
            draw.line([x1, y1, x2, y2], fill=MASCOT, width=1)

    @staticmethod
    def _data(draw, rng):
        draw.rectangle([8, 8, 35, 55], fill=(150, 156, 170), outline=(100, 104, 118))
        for drawer_top in (11, 26, 41):
            draw.rectangle([10, drawer_top, 33, drawer_top + 12], fill=(170, 176, 190), outline=(110, 114, 128))
            draw.rectangle([18, drawer_top + 3, 25, drawer_top + 5], fill=rng.choice(OBJECT_COLORS))
            draw.rectangle([19, drawer_top + 8, 24, drawer_top + 9], fill=(90, 94, 108))

    @staticmethod
    def _vault(draw, rng):
        draw.rectangle([6, 22, 37, 55], fill=(60, 64, 80), outline=(40, 42, 54))
        draw.ellipse([14, 30, 29, 45], fill=(150, 156, 170), outline=(40, 42, 54))
        draw.line([21, 32, 21, 43], fill=(40, 42, 54))
        draw.line([16, 37, 27, 37], fill=(40, 42, 54))
        draw.rectangle([30, 34, 33, 40], fill=WARNING)

    @staticmethod
    def _other(draw, rng):
        draw.rectangle([8, 30, 35, 55], fill=(196, 150, 96), outline=(140, 100, 56))
        draw.line([8, 36, 35, 36], fill=(140, 100, 56))
        draw.rectangle([18, 30, 25, 40], fill=(220, 190, 140))


FURNITURE = FurnitureMaker()


@dataclass
class RoomItem:
    name: str
    kind: str
    category: str = "other"
    building_type: str = None


class Room:
    """Ogni cartella è una stanza: le sottocartelle sono porte, i file sono oggetti.

    `items` è la fila dei posti: chi nasce va in fondo, chi brucia lascia il posto vuoto, nessuno si sposta.
    """

    wraps = False

    def __init__(self, path):
        self.path = path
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
        self._backdrop = None
        self.rebuild_from_map()

    @property
    def lots(self):
        return [item for item in self.items if item]

    def rebuild_from_map(self):
        node = WORLD_MAP.node(self.path)
        doors = [RoomItem(child["n"], "door", child.get("k", "folder"), child.get("t")) for child in WORLD_MAP.children(self.path)]
        if self.hook_files is not None:
            files, more = self.hook_files, 0
        else:
            files, more = (node.get("x", []) if node else []), (node.get("xn", 0) if node else 0)
        wanted = doors + [RoomItem(str(name)[:40], "file", str(category)[:12]) for name, category in files]
        if more:
            wanted.append(RoomItem(f"+{more} {UI['files']}", "more", "archive"))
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
        files = [(str(item[0])[:40], str(item[1])[:12]) for item in listing[:24] if isinstance(item, list) and len(item) == 2]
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
        """Qualcosa è nato qui: compare come ologramma e poi diventa vero."""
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
        """Qualcosa è stato cancellato: brucia e lascia un mucchio di cenere."""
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

    def backdrop(self, travel):
        key = int(travel)
        if key != self._backdrop_key:
            self._backdrop_key = key
            self._backdrop = self._compose(travel)
        return self._backdrop.copy()

    def _compose(self, camera_left_world):
        view = Image.new("RGBA", (WIDTH, HEIGHT), ROOM_THEME["wall"] + (255,))
        draw = ImageDraw.Draw(view)
        offset = int(camera_left_world)
        draw.rectangle([0, GROUND_Y - 70, WIDTH, GROUND_Y], fill=ROOM_THEME["wainscot"])
        draw.rectangle([0, GROUND_Y - 72, WIDTH, GROUND_Y - 70], fill=ROOM_THEME["trim"])
        window_spacing = 300
        first = -(offset % window_spacing) + 150
        for x in range(first - window_spacing, WIDTH + window_spacing, window_spacing):
            draw.rectangle([x - 46, 60, x + 46, 170], fill=ROOM_THEME["trim"])
            draw.rectangle([x - 42, 64, x + 42, 166], fill=ROOM_THEME["window_sky"])
            rng = random.Random((offset + x) // window_spacing)
            for building in range(5):
                left = x - 42 + building * 17
                draw.rectangle([left, 166 - rng.randint(30, 80), left + 14, 166], fill=ROOM_THEME["window_city"])
            draw.line([x, 64, x, 166], fill=ROOM_THEME["trim"], width=3)
            draw.line([x - 42, 115, x + 42, 115], fill=ROOM_THEME["trim"], width=3)
        lamp_spacing = 300
        for x in range(-(offset % lamp_spacing) - lamp_spacing, WIDTH + lamp_spacing, lamp_spacing):
            draw.line([x, HEADER_HEIGHT, x, 44], fill=ROOM_THEME["lamp_cord"], width=1)
            draw.polygon([(x - 12, 56), (x + 12, 56), (x + 6, 44), (x - 6, 44)], fill=ACCENT)
            draw.rectangle([x - 4, 56, x + 4, 59], fill=WARNING)
        draw.rectangle([0, GROUND_Y, WIDTH, HEIGHT], fill=ROOM_THEME["floor"])
        for y in range(GROUND_Y + 6, HEIGHT, 8):
            draw.line([0, y, WIDTH, y], fill=ROOM_THEME["plank"])
        for index, y in enumerate(range(GROUND_Y, HEIGHT, 8)):
            for x in range(-(offset % 64) + (index % 2) * 32, WIDTH, 64):
                draw.line([x, y, x, y + 7], fill=ROOM_THEME["plank"])
        draw.rectangle([0, GROUND_Y - 3, WIDTH, GROUND_Y], fill=ROOM_THEME["trim"])
        return view

    def _static_strip(self):
        key = (self.version, THEME_NAME)
        if getattr(self, "_strip_key", None) != key:
            strip = Image.new("RGBA", (self.length + WIDTH, HEIGHT))
            draw = ImageDraw.Draw(strip)
            Street._draw_exit(strip, draw, EXIT_X)
            for index, item in enumerate(self.items):
                if item and item.name not in self.born and item.name not in self.dying:
                    self._draw_item(strip, draw, item, ROOM_FIRST_X + index * ROOM_SLOT, False, 0)
            self._strip, self._strip_key = strip, key
        return self._strip

    def _draw_item(self, view, draw, item, center_x, highlighted, now):
        if item.kind == "door":
            Street._draw_door(view, draw, center_x, "folder", highlighted, item.name,
                              neon=item.category == "project", locked=item.category in ("hidden", "vault"),
                              label_width_limit=ROOM_SLOT - 14)
        else:
            self._draw_object(view, draw, item, center_x, highlighted, now)

    def _effect_sprite(self, item):
        if item.name not in self._effect_sprites:
            layer = Image.new("RGBA", (ROOM_SLOT, GROUND_Y + 8))
            self._draw_item(layer, ImageDraw.Draw(layer), item, ROOM_SLOT / 2, False, 0)
            top = layer.getbbox()[1]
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

    def draw_foreground(self, view, camera_left, target_name, now):
        if now - self.drawn_at > REPEATED_CHANGE_SECONDS * 2 and None in self.items:
            self._set_slots([item for item in self.items if item])
        self.drawn_at = now
        strip = self._static_strip()
        left = min(max(0, int(camera_left)), strip.width - WIDTH)
        view.alpha_composite(strip.crop((left, 0, left + WIDTH, HEIGHT)))
        if target_name in self.lot_index and target_name not in self.born and target_name not in self.dying:
            item = self.items[self.lot_index[target_name]]
            self._draw_item(view, ImageDraw.Draw(view), item, self.lot_x(item.name) - camera_left, True, now)
        self._draw_changes(view, camera_left, now)

    @staticmethod
    def _draw_object(view, draw, item, center_x, highlighted, now):
        sprite = FURNITURE.get(item.category, item.name)
        left, top = int(center_x - sprite.width / 2), GROUND_Y - sprite.height
        draw.ellipse([center_x - 40, GROUND_Y - 4, center_x + 40, GROUND_Y + 4], fill=THEME["shadow"])
        if highlighted:
            draw.rounded_rectangle([left - 6, top - 6, left + sprite.width + 6, GROUND_Y + 2], radius=6, outline=ACCENT, width=3)
            arrow_y = top - 34 + int(math.sin(now * 5) * 3)
            draw.polygon([(center_x - 8, arrow_y), (center_x + 8, arrow_y), (center_x, arrow_y + 10)], fill=ACCENT)
        view.alpha_composite(sprite, (left, top))
        Street._draw_plaque(draw, center_x, top - 20 if not highlighted else top - 22, item.name, highlighted,
                            width_limit=ROOM_SLOT - 14)


rooms = {}


def room_at(path):
    if path not in rooms:
        rooms[path] = Room(path)
    return rooms[path]


@dataclass
class Avatar:
    street: tuple = ()
    x: float = LOT_WIDTH // 2
    facing: int = 1
    moving: bool = False
    walk_phase: float = 0.0
    camera_center: float = None
    camera_travel: float = 0.0
    enter_left: float = -1.0

    @property
    def indoors(self):
        return bool(self.street)

    def place(self):
        return room_at(self.street) if self.street else street_at(())

    def start_transition(self, destination, x, now):
        self.street, self.x = destination, x
        self.camera_center = None
        self.moving = False
        self.enter_left = -1.0

    def distance_to(self, destination_x):
        street = self.place()
        delta = destination_x - self.x
        if street.wraps:
            delta = (delta + street.length / 2) % street.length - street.length / 2
        return delta

    def follow_with_camera(self):
        street = self.place()
        if self.camera_center is None:
            self.camera_center = self.x
        offset = self.x - self.camera_center
        if street.wraps:
            offset = (offset + street.length / 2) % street.length - street.length / 2
        move = 0.0
        if offset > CAMERA_DEADZONE:
            move = offset - CAMERA_DEADZONE
        elif offset < -CAMERA_DEADZONE:
            move = offset + CAMERA_DEADZONE
        target = self.camera_center + move
        if street.wraps:
            target %= street.length
        else:
            target = min(max(target, WIDTH / 2), street.length - WIDTH / 2)
        shift = target - self.camera_center
        if street.wraps:
            shift = (shift + street.length / 2) % street.length - street.length / 2
        self.camera_travel += shift
        self.camera_center = target

    def walk_toward(self, destination_x, dt):
        street = self.place()
        delta = self.distance_to(destination_x)
        speed = min(WALK_SPEED_MAX, WALK_SPEED_MIN + abs(delta) * WALK_ACCELERATION_PER_PIXEL)
        step = speed * dt
        if abs(delta) <= step:
            self.x = destination_x
            self.moving = False
            return True
        self.facing = 1 if delta > 0 else -1
        self.x += math.copysign(step, delta)
        if street.wraps:
            self.x %= street.length
        self.moving = True
        self.walk_phase += step * WALK_FRAMES_PER_PIXEL * (WALK_SPEED_MIN / speed) ** 0.5
        return False

    def pass_through(self, door_x, destination, landing_x, now, dt):
        """Cammina fino a una porta, si gira di spalle per un attimo ed entra nella stanza successiva."""
        if self.walk_toward(door_x, dt):
            if self.enter_left < 0:
                self.enter_left = ENTER_SECONDS
            self.enter_left -= dt
            if self.enter_left <= 0:
                self.start_transition(destination, landing_x, now)
        else:
            self.enter_left = -1.0

    def update(self, goal, now, dt, goal_is_file=False, at_door=False):
        if not goal:
            if self.street:
                self.start_transition((), street_at(()).lot_x(self.street[0]), now)
            self.moving = False
            return
        if goal_is_file or at_door:
            destination, target_name = tuple(goal[:-1]), goal[-1]
        else:
            destination, target_name = tuple(goal), None
        if self.street != destination:
            depth = len(self.street)
            if destination[:depth] == self.street and len(destination) == depth + 1:
                door_x = self.place().lot_x(destination[-1])
                if abs(self.distance_to(door_x)) <= TELEPORT_DISTANCE:
                    self.pass_through(door_x, destination, EXIT_X + 40, now, dt)
                    return
            elif self.street[:-1] == destination and self.street:
                if abs(self.distance_to(EXIT_X)) <= TELEPORT_DISTANCE:
                    exit_x = EXIT_X
                    parent_door_x = room_at(destination).lot_x(self.street[-1]) if destination else street_at(()).lot_x(self.street[-1])
                    self.pass_through(exit_x, destination, parent_door_x, now, dt)
                    return
            self.start_transition(destination, self.landing_x(destination, target_name), now)
            return
        self.enter_left = -1.0
        place = self.place()
        destination_x = place.lot_x(target_name) - STAND_BESIDE if target_name else ROOM_HOME_X
        if not destination:
            destination_x = place.lot_x(target_name) if target_name else self.x
        distance = self.distance_to(destination_x)
        if abs(distance) > TELEPORT_DISTANCE:
            self.start_transition(self.street, destination_x - math.copysign(TELEPORT_LANDING, distance), now)
            return
        self.walk_toward(destination_x, dt)

    @staticmethod
    def landing_x(street_path, target_name):
        place = room_at(street_path) if street_path else street_at(())
        if target_name is None:
            return ROOM_HOME_X if street_path else LOT_WIDTH // 2
        door_x = place.lot_x(target_name)
        if place.wraps:
            return (door_x - TELEPORT_LANDING) % place.length
        return max(EXIT_X + 40, door_x - TELEPORT_LANDING)


@dataclass
class Session:
    session_id: str
    goal: tuple = ()
    goal_is_file: bool = False
    project: str = ""
    activity: str = ""
    state: str = "idle"
    action: str = ""
    effects: list = field(default_factory=list)
    updated_at: float = 0.0
    avatar: Avatar = field(default_factory=Avatar)
    helpers: dict = field(default_factory=dict)
    born_at: float = 0.0


ACTIONS = ("think", "edit", "work")
SIGNAL_EFFECTS = {"commit": "commit", "push": "push", "tests_ok": "tests_ok", "tests_fail": "smoke"}
MAX_PENDING_EFFECTS = 6
HELPER_EVENTS = ("helper_start", "helper_activity", "helper_stop")
HELPER_KINDS = ("general-purpose", "Explore", "Plan", "other")
HELPER_TOOL_CLASSES = ("web", "files", "shell", "other")
MAX_HELPERS_PER_SESSION = 8


@dataclass
class Helper:
    helper_id: str
    kind: str = "other"
    tool_class: str = ""
    path: tuple = ()
    started_at: float = 0.0
    updated_at: float = 0.0
    finished: bool = False


sessions = {}
sessions_lock = threading.Lock()


def apply_helper_message(message, session_id):
    """Un aiutante (subagente) di Claude: se ne tiene solo lo stato, mai il testo del compito. Non muove il protagonista."""
    session = sessions.get(session_id)
    if session is None:
        return
    now = time.time()
    for helper_id in [key for key, helper in session.helpers.items() if now - helper.updated_at > SESSION_FORGET_SECONDS]:
        del session.helpers[helper_id]
    helper_id = str(message.get("helper", ""))[:12]
    if not helper_id or (helper_id not in session.helpers and len(session.helpers) >= MAX_HELPERS_PER_SESSION):
        return
    helper = session.helpers.setdefault(helper_id, Helper(helper_id, started_at=now))
    kind = message.get("kind")
    if kind is not None or helper.kind == "other":
        helper.kind = kind if kind in HELPER_KINDS else "other"
    tool_class = message.get("tool_class")
    if tool_class in HELPER_TOOL_CLASSES:
        helper.tool_class = tool_class
    path = message.get("path")
    if isinstance(path, list):
        helper.path = tuple(str(part)[:60] for part in path[:12])
    helper.finished = message["event"] == "helper_stop"
    helper.updated_at = now


def add_effects(session, names):
    now = time.time()
    session.effects = live_effects(session.effects, now)
    for name in names:
        kind = SIGNAL_EFFECTS.get(name)
        if kind and len(session.effects) < MAX_PENDING_EFFECTS and not any(existing == kind for existing, _ in session.effects):
            session.effects.append((kind, now))


def apply_changes(message):
    """File e cartelle nati o cancellati. Al livello della home (la strada) non c'è effetto."""
    now = time.time()
    session = sessions.get(str(message.get("sid", "default"))[:12])
    for entry in list(message.get("removed", []))[:MAX_CHANGES_PER_MESSAGE]:
        if isinstance(entry, list) and len(entry) > 1:
            parts = tuple(str(part)[:60] for part in entry)
            room_at(parts[:-1]).remove(parts[-1][:40], now)
            watch(session, parts)
    for entry in list(message.get("created", []))[:MAX_CHANGES_PER_MESSAGE]:
        if isinstance(entry, list) and len(entry) == 3 and isinstance(entry[0], list) and len(entry[0]) > 1:
            parts, kind, category = tuple(str(part)[:60] for part in entry[0]), str(entry[1]), str(entry[2])[:12]
            room_at(parts[:-1]).create(parts[-1][:40], kind, category, now)
            watch(session, parts)


def watch(session, parts):
    """Se succede nella stanza in cui si trova, il protagonista va a mettersi di fianco a guardare."""
    if session is not None and session.avatar.street == parts[:-1]:
        session.goal, session.goal_is_file = parts, True


def apply_message(message):
    session_id = str(message.get("sid", "default"))[:12]
    with sessions_lock:
        if message.get("event") in HELPER_EVENTS:
            apply_helper_message(message, session_id)
            return
        if message.get("event") == "change":
            apply_changes(message)
            return
        if message.get("event") == "signal":
            if session_id in sessions and isinstance(message.get("signals"), list):
                add_effects(sessions[session_id], [str(name) for name in message["signals"][:4]])
            return
        if message.get("state") == "end":
            sessions.pop(session_id, None)
            return
        session = sessions.get(session_id)
        if session is None:
            session = sessions[session_id] = Session(session_id, born_at=time.time())
        path = message.get("path")
        if isinstance(path, list):
            session.goal = tuple(str(part)[:60] for part in path[:12])
        session.goal_is_file = bool(message.get("file")) and bool(session.goal)
        if session.goal_is_file and isinstance(message.get("room"), list):
            room_at(session.goal[:-1]).set_files(message["room"])
        session.project = str(message.get("project", ""))[:40]
        session.activity = str(message.get("activity", ""))[:70]
        state = message.get("state")
        previous_state = session.state
        session.state = state if state in STATE_BADGES else "working"
        signals = [str(name) for name in message["signals"][:4]] if isinstance(message.get("signals"), list) else []
        if session.state == "error" and previous_state != "error":
            signals.append("tests_fail")
        add_effects(session, signals)
        action = message.get("action")
        if action in ACTIONS:
            session.action = action
        session.updated_at = time.time()


def listen_for_messages():
    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind(("0.0.0.0", UDP_PORT))
    while True:
        payload, (sender, _) = receiver.recvfrom(4096)
        if sender not in ALLOWED_SENDERS:
            continue
        try:
            apply_message(json.loads(payload.decode("utf-8")))
        except (ValueError, UnicodeDecodeError, AttributeError, TypeError):
            continue


def focused_session(active_sessions):
    waiting = [session for session in active_sessions if session.state == "waiting"]
    pool = waiting or active_sessions
    return max(pool, key=lambda session: session.updated_at) if pool else None


idle_session = Session("idle", state="idle", project=PROFILE["idle"]["project"], activity=PROFILE["idle"]["activity"])


def update_idle_goal(now):
    lots = street_at(()).lots
    if lots:
        idle_session.goal = (lots[int(now // IDLE_WANDER_SECONDS) % len(lots)].name,)


def screen_x(street, world_x, camera_left):
    offset = world_x - camera_left
    if street.wraps:
        offset %= street.length
        if offset > street.length - LOT_WIDTH:
            offset -= street.length
    return offset


def camera_for(street, avatar):
    avatar.follow_with_camera()
    return int(avatar.camera_center - WIDTH / 2)


def pose_sprite(session, avatar, now):
    side = "right" if avatar.facing > 0 else "left"
    if session.state == "error" and not avatar.moving:
        return SPRITES["fallen"], 0
    if avatar.moving:
        frames = SPRITES[f"walk_{side}"]
        return frames[int(avatar.walk_phase) % len(frames)], 0
    bob = int(math.sin(now * 2.5) * 1)
    pose = None
    if avatar.enter_left >= 0:
        pose, bob = "back", 0
    elif session.state == "waiting":
        pose = "scratch"
    elif session.state == "done" and now - session.updated_at < CHEER_SECONDS:
        pose = "cheer"
    elif session.state == "working" and session.action == "edit":
        pose, bob = "type", 0
    frames = SPRITES.get(f"{pose}_{side}") if pose else None
    if frames:
        return frames[int(now * POSE_FRAMES_PER_SECOND[pose]) % len(frames)], bob
    return SPRITES[f"stand_{side}"], bob


def draw_avatar(view, draw, session, avatar_screen_x, now):
    avatar = session.avatar
    sprite, bob = pose_sprite(session, avatar, now)
    if now - session.born_at < HOLOGRAM_SECONDS:
        sprite = hologram(sprite, now - session.born_at)
    left = int(avatar_screen_x - sprite.width / 2)
    top = GROUND_Y + 6 - sprite.height + bob
    if session.state != "error" or avatar.moving:
        draw.ellipse([avatar_screen_x - 22, GROUND_Y + 1, avatar_screen_x + 22, GROUND_Y + 9], fill=THEME["shadow"])
    view.alpha_composite(sprite, (left, top))
    head_x = int(avatar_screen_x)
    resting = not avatar.moving
    if session.state == "waiting" and resting:
        draw_bubble(draw, head_x, top - 10, "!", WARNING, INK_STRONG, now)
    elif session.state == "done" and resting:
        draw_bubble(draw, head_x, top - 10, "✓", MASCOT, INK_STRONG, now)
    elif session.state == "error" and resting:
        draw_dizzy_stars(draw, head_x - 10, top + 2, now)
    elif session.state == "working" and session.action == "think" and resting:
        draw_thought(draw, head_x, top, now)


def draw_thought(draw, center_x, top, now):
    draw.ellipse([center_x + 14, top + 6, center_x + 18, top + 10], fill=PAPER, outline=INK_STRONG)
    draw.ellipse([center_x + 20, top - 4, center_x + 28, top + 4], fill=PAPER, outline=INK_STRONG)
    draw.rounded_rectangle([center_x + 22, top - 28, center_x + 62, top - 6], radius=10, fill=PAPER, outline=INK_STRONG)
    lit = int(now * 3) % 3
    for index in range(3):
        size = 3 if index == lit else 2
        dot_x = center_x + 32 + index * 8
        draw.ellipse([dot_x - size / 2, top - 17 - size / 2, dot_x + size / 2, top - 17 + size / 2], fill=INK_STRONG)


def draw_bubble(draw, center_x, bottom, symbol, background, foreground, now):
    lift = int(math.sin(now * 4) * 2)
    top = bottom - 28 + lift
    draw.rounded_rectangle([center_x - 13, top, center_x + 13, top + 24], radius=6, fill=background)
    draw.polygon([(center_x - 4, top + 24), (center_x + 4, top + 24), (center_x - 2, top + 30)], fill=background)
    symbol_width = draw.textlength(symbol, font=FONT_BUBBLE)
    draw.text((center_x - symbol_width / 2, top + 1), symbol, font=FONT_BUBBLE, fill=foreground)


def draw_dizzy_stars(draw, center_x, center_y, now):
    for index, color in enumerate((ACCENT, (247, 147, 26), MASCOT)):
        angle = now * 3 + index * 2.1
        x, y = int(center_x + math.cos(angle) * 18), int(center_y + math.sin(angle) * 5)
        draw.rectangle([x, y - 2, x + 1, y + 3], fill=color)
        draw.rectangle([x - 2, y, x + 3, y + 1], fill=color)


_layer_cache = {}


def cached_layer(key, size, background, painter):
    """Testo e badge cambiano di rado: li disegno una volta e poi li incollo."""
    if key not in _layer_cache:
        if len(_layer_cache) > 64:
            _layer_cache.clear()
        layer = Image.new("RGBA", size, background)
        painter(ImageDraw.Draw(layer))
        _layer_cache[key] = layer
    return _layer_cache[key]


def paint_header(draw, session, others, blink):
    draw.rectangle([0, 0, WIDTH, HEADER_HEIGHT], fill=THEME["header_bg"])
    label, background, foreground = STATE_BADGES[session.state]
    if blink:
        background, foreground = foreground, background
    badge_width = draw.textlength(label, font=FONT_TEXT) + 12
    draw.rounded_rectangle([WIDTH - 8 - badge_width, 4, WIDTH - 8, 20], radius=4, fill=background)
    draw.text((WIDTH - 2 - badge_width, 6), label, font=FONT_TEXT, fill=foreground)
    title = fit_text(draw, session.project, FONT_TITLE, 150)
    draw.text((8, 4), title, font=FONT_TITLE, fill=THEME["header_text"])
    activity_left = 14 + draw.textlength(title, font=FONT_TITLE)
    draw.text((activity_left, 6), fit_text(draw, "· " + session.activity, FONT_TEXT, WIDTH - badge_width - activity_left - 20),
              font=FONT_TEXT, fill=THEME["header_muted"])
    chip_x = 8
    for other in others:
        color = STATE_BADGES[other.state][1]
        text = fit_text(draw, other.project, FONT_PLAQUE, 90)
        chip_width = draw.textlength(text, font=FONT_PLAQUE) + 18
        draw.rounded_rectangle([chip_x, HEADER_HEIGHT + 4, chip_x + chip_width, HEADER_HEIGHT + 18], radius=7, fill=THEME["chip_bg"])
        draw.ellipse([chip_x + 4, HEADER_HEIGHT + 7, chip_x + 11, HEADER_HEIGHT + 14], fill=color)
        draw.text((chip_x + 14, HEADER_HEIGHT + 5), text, font=FONT_PLAQUE, fill=THEME["chip_text"])
        chip_x += chip_width + 6


def draw_header(view, session, others, now):
    blink = session.state == "waiting" and bool(int(now * 2) % 2)
    key = ("header", session.state, blink, session.project, session.activity, tuple((other.project, other.state) for other in others))
    layer = cached_layer(key, (WIDTH, HEADER_HEIGHT + 20), (0, 0, 0, 0),
                         lambda draw: paint_header(draw, session, others, blink))
    view.alpha_composite(layer, (0, 0))


def draw_breadcrumb(view, avatar):
    crumbs = " › ".join((ROOT_LABEL,) + avatar.street) + (f"  · {UI['inside']}" if avatar.indoors else "")
    layer = cached_layer(("crumb", crumbs), (WIDTH, 16), THEME["crumb"] + (0,),
                         lambda draw: draw.text((8, 0), fit_text(draw, crumbs, FONT_PLAQUE, WIDTH - 16), font=FONT_PLAQUE, fill=THEME["crumb"]))
    view.alpha_composite(layer, (0, GROUND_Y + 8))


def type_colors(light):
    return {
        "project": (214, 51, 132) if light else NEON_MAGENTA,
        "gallery": (150, 90, 220) if light else (190, 120, 255),
        "library": (120, 116, 136) if light else (176, 172, 196),
        "music": (20, 150, 190) if light else NEON_CYAN,
        "cinema": (230, 170, 0) if light else WARNING,
        "market": ACCENT,
        "studio": MASCOT_SHADE if light else MASCOT,
        "vault": (200, 150, 0) if light else (255, 214, 60),
        "warehouse": (150, 156, 180) if light else (74, 84, 124),
        "hidden": (170, 168, 160) if light else (96, 94, 88),
        "folder": (90, 130, 180) if light else (64, 116, 168),
    }


TYPE_COLORS = type_colors(THEME["daylight"])
LEGEND = [("progetto", "project"), ("galleria", "gallery"), ("biblioteca", "library"), ("musica", "music"),
          ("cinema", "cinema"), ("mercato", "market"), ("3D", "studio"), ("cassaforte", "vault")]
IDLE_AFTER_SECONDS = 90
IDLE_CYCLE_SECONDS = 60
IDLE_MAP_SECONDS = 40


def lot_color_key(lot_or_node):
    if isinstance(lot_or_node, dict):
        kind, building_type = lot_or_node.get("k", "folder"), lot_or_node.get("t")
    else:
        kind, building_type = lot_or_node.kind, lot_or_node.building_type
    if kind in ("project", "vault", "warehouse", "hidden"):
        return kind
    return building_type or "folder"


def shade(color, factor):
    return tuple(int(channel * factor) for channel in color)


def city_style(theme, colors):
    light = theme["daylight"]
    return CityStyle(
        daylight=light, bg=theme["map_bg"], road=theme["map_road"],
        plot_new=(226, 224, 214) if light else (28, 30, 62), plot_old=(218, 216, 208) if light else (20, 22, 46),
        block_new=(250, 250, 247) if light else (18, 20, 46), block_old=(240, 239, 234) if light else (16, 17, 40),
        filler_new=(222, 220, 212) if light else (38, 42, 80), filler_old=(224, 222, 214) if light else (32, 35, 68),
        water=(150, 196, 224) if light else (18, 46, 92), water_edge=(110, 160, 196) if light else (40, 90, 150),
        text=theme["map_text"], muted=theme["map_muted"], label_bg=theme["map_label_bg"], label_text=theme["map_label_text"],
        accent=ACCENT, paper=PAPER, protagonist_name=PROTAGONIST_NAME, type_colors=colors, legend=LEGEND,
        font_label=FONT_PLAQUE, font_title=FONT_TITLE, fit_text=fit_text)


CITY_VIEW = CityMapView(city_style(THEME, TYPE_COLORS), WORLD_MAP)
SKY = Sky(LOCATION_PATH)
WEATHER = Weather(LOCATION_PATH)
WEATHER_FX = WeatherFx()


def draw_map_header(draw, now, title="MAPPA DELLA HOME", subtitle="· vecchia ◂ fiume ▸ nuova"):
    draw.rectangle([0, 0, WIDTH, HEADER_HEIGHT], fill=THEME["header_bg"])
    draw.text((8, 4), title, font=FONT_TITLE, fill=THEME["header_text"])
    if subtitle:
        draw.text((14 + draw.textlength(title, font=FONT_TITLE), 6), subtitle, font=FONT_TEXT, fill=THEME["header_muted"])
    label, background, foreground = STATE_BADGES["idle"]
    badge_width = draw.textlength(label, font=FONT_TEXT) + 12
    draw.rounded_rectangle([WIDTH - 8 - badge_width, 4, WIDTH - 8, 20], radius=4, fill=background)
    draw.text((WIDTH - 2 - badge_width, 6), label, font=FONT_TEXT, fill=foreground)


def idle_view(now):
    return "map" if now % IDLE_CYCLE_SECONDS < IDLE_MAP_SECONDS else "street"


def everyone_resting(active_sessions, now):
    return all(session.state in ("idle", "done") and now - session.updated_at > IDLE_AFTER_SECONDS for session in active_sessions)


def refresh_map(now):
    if WORLD_MAP.refresh(now):
        for street in streets.values():
            street.rebuild_from_map()
        for room in rooms.values():
            room.rebuild_from_map()


def render_scene(now, dt):
    refresh_map(now)
    with sessions_lock:
        for session_id in [key for key, value in sessions.items() if now - value.updated_at > SESSION_FORGET_SECONDS]:
            del sessions[session_id]
        active = list(sessions.values())
        for session in active:
            session.avatar.update(session.goal, now, dt, session.goal_is_file)
        session = focused_session(active)
        others = [other for other in active if other is not session]
        helper_snapshot = list(session.helpers.values()) if session else []
        effect_snapshot = live_effects(session.effects, now) if session else []
    resting = session is None or everyone_resting(active, now)
    if resting:
        update_idle_goal(now)
        idle_session.avatar.update(idle_session.goal, now, dt, at_door=True)
        if idle_view(now) == "map":
            view = CITY_VIEW.render_flat(idle_session.avatar.street, now)
            draw_map_header(ImageDraw.Draw(view), now)
            return view.convert("RGB")
        session = idle_session

    avatar = session.avatar
    place = avatar.place()
    camera_left = camera_for(place, avatar)
    view = place.backdrop(camera_left) if avatar.indoors else SCENERY.backdrop(avatar.street, avatar.camera_travel)
    depth = len(avatar.street)
    target_name = session.goal[depth] if session.goal[:depth] == avatar.street and len(session.goal) > depth else None
    place.draw_foreground(view, camera_left, target_name, now)
    draw = ImageDraw.Draw(view)
    if CAST is not None and session is not idle_session:
        CAST.update(session.session_id, helper_snapshot, avatar, place, now, dt)
        crowd = CAST.entries(avatar, place) + PASSERS.entries(others, avatar, now)
        CROWD.draw(view, draw, crowd, avatar, SPRITES["stand_right"].width, place, camera_left, screen_x, THEME["shadow"], dt)
    avatar_x = screen_x(place, avatar.x, camera_left)
    draw_avatar(view, draw, session, avatar_x, now)
    draw_effects(draw, effect_snapshot, avatar_x, GROUND_Y + 6 - SPRITES["stand_right"].height, GROUND_Y + 6, now)
    if not avatar.indoors:
        SCENERY.foreground(draw, avatar.camera_travel)
        view = WEATHER_FX.draw(view, WEATHER.condition, THEME["daylight"], now)
        draw = ImageDraw.Draw(view)
    draw_header(view, session, others, now)
    draw_breadcrumb(view, avatar)

    return view.convert("RGB")


THEME_BUNDLES = {}


def build_theme_bundle(name):
    """Prepara scenografia, facciate e colori di un tema. Va chiamata solo all'avvio, prima del ciclo di disegno."""
    global THEME, THEME_NAME
    kept = THEME, THEME_NAME
    THEME_NAME, THEME = name, THEMES[name]
    try:
        colors = type_colors(THEME["daylight"])
        return {"theme": THEME, "scenery": Scenery(BASE_DIR / "scenery" / "warped"), "facades": Facades(),
                "room": ROOM_THEMES[name], "colors": colors, "style": city_style(THEME, colors)}
    finally:
        THEME, THEME_NAME = kept


def activate_theme(name):
    global THEME, THEME_NAME, SCENERY, FACADES, ROOM_THEME, TYPE_COLORS
    bundle = THEME_BUNDLES[name]
    THEME, THEME_NAME = bundle["theme"], name
    SCENERY, FACADES, ROOM_THEME, TYPE_COLORS = bundle["scenery"], bundle["facades"], bundle["room"], bundle["colors"]
    _dimmed_cache.clear()
    _layer_cache.clear()
    for room in rooms.values():
        room._backdrop_key = None
    CITY_VIEW.set_style(bundle["style"])


THEME_BUNDLES[THEME_NAME] = {"theme": THEME, "scenery": SCENERY, "facades": FACADES, "room": ROOM_THEME,
                             "colors": TYPE_COLORS, "style": CITY_VIEW.style}
if not THEME_FIXED:
    other_theme = "dark" if THEME_NAME == "light" else "light"
    THEME_BUNDLES[other_theme] = build_theme_bundle(other_theme)

TWILIGHT_KEYFRAMES = [(0.0, (1.0, 1.0, 1.0)), (0.3, (1.0, 0.78, 0.62)), (0.6, (0.72, 0.58, 0.72)), (1.0, (0.38, 0.40, 0.66))]
_tint_images = {}


def twilight_tint(step):
    """Immagine-filtro per un gradino di crepuscolo: dal bianco all'arancione del tramonto fino all'indaco."""
    if step not in _tint_images:
        progress = step / TWILIGHT_STEPS
        for (start, start_color), (end, end_color) in zip(TWILIGHT_KEYFRAMES, TWILIGHT_KEYFRAMES[1:]):
            if progress <= end:
                amount = (progress - start) / (end - start)
                color = tuple(int(255 * (a + (b - a) * amount)) for a, b in zip(start_color, end_color))
                break
        _tint_images[step] = Image.new("RGB", (WIDTH, HEIGHT), color)
    return _tint_images[step]


def render(now, dt):
    step = 0
    if not THEME_FIXED:
        period, step = SKY.state(now)
        wanted = "light" if period == "day" else "dark"
        if wanted != THEME_NAME:
            activate_theme(wanted)
    frame = render_scene(now, dt)
    return ImageChops.multiply(frame, twilight_tint(step)) if step else frame


class FramebufferWriter:
    def __init__(self, path):
        self.descriptor = os.open(path, os.O_RDWR)
        self.bits_per_pixel = int(Path(f"/sys/class/graphics/{Path(path).name}/bits_per_pixel").read_text())
        self.previous = None

    def encode(self, image):
        pixels = np.asarray(image, dtype=np.uint8)
        if self.bits_per_pixel == 16:
            red, green, blue = (pixels[..., channel].astype(np.uint16) for channel in range(3))
            return ((red >> 3) << 11) | ((green >> 2) << 5) | (blue >> 3)
        return np.asarray(image.convert("RGBA").tobytes("raw", "BGRA"), dtype=np.uint8).reshape(HEIGHT, WIDTH * 4)

    def show(self, image):
        frame = self.encode(image)
        row_bytes = frame[0].nbytes
        if self.previous is None:
            os.pwrite(self.descriptor, frame.tobytes(), 0)
        else:
            changed = np.flatnonzero(np.any(frame != self.previous, axis=1))
            if changed.size:
                breaks = np.flatnonzero(np.diff(changed) > 1)
                starts = np.concatenate(([changed[0]], changed[breaks + 1]))
                ends = np.concatenate((changed[breaks], [changed[-1]])) + 1
                for start, end in zip(starts, ends):
                    os.pwrite(self.descriptor, frame[start:end].tobytes(), int(start) * row_bytes)
        self.previous = frame


def main():
    WEATHER.start()
    threading.Thread(target=listen_for_messages, daemon=True).start()
    frame_seconds = 1 / FRAMES_PER_SECOND
    writer = FramebufferWriter(FRAMEBUFFER)
    previous = time.time()
    while True:
        now = time.time()
        writer.show(render(now, min(now - previous, 0.2)))
        previous = now
        time.sleep(max(0.0, frame_seconds - (time.time() - now)))


if __name__ == "__main__":
    main()
