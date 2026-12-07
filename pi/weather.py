"""Meteo vero da Open-Meteo (gratuito, senza chiave) ed effetti disegnati con pochi elementi per non rallentare lo schermo."""
import json
import math
import os
import random
import threading
import time
import urllib.request
import zlib
from pathlib import Path

from PIL import Image, ImageDraw

WIDTH, HEIGHT = 480, 320
HEADER_HEIGHT = 24
GROUND_Y = 292
REFRESH_SECONDS = 15 * 60
REQUEST_TIMEOUT_SECONDS = 10
API_URL = "https://api.open-meteo.com/v1/forecast?latitude={lat}&longitude={lon}&current=weather_code"
CONDITIONS = ("clear", "clouds", "rain", "snow", "fog", "thunder")
RAIN_DROPS = 70
SNOW_FLAKES = 70
CLOUD_STRIP_WIDTH = 960
FLASH_PERIOD_SECONDS = 9
FLASH_SECONDS = 0.3
VEIL = {
    "clouds": {"day": ((120, 128, 140), 34), "night": ((10, 12, 30), 40)},
    "rain": {"day": ((86, 98, 120), 78), "night": ((8, 10, 26), 70)},
    "thunder": {"day": ((60, 68, 90), 104), "night": ((4, 5, 16), 90)},
    "fog": {"day": ((232, 236, 240), 160), "night": ((60, 66, 92), 150)},
    "snow": {"day": ((200, 208, 222), 56), "night": ((30, 36, 60), 50)},
}


def condition_for_code(code):
    """Traduce il codice meteo WMO di Open-Meteo in una delle sei condizioni."""
    if code in (45, 48):
        return "fog"
    if code in (95, 96, 99):
        return "thunder"
    if code in (71, 73, 75, 77, 85, 86):
        return "snow"
    if code in (51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82):
        return "rain"
    if code in (2, 3):
        return "clouds"
    return "clear"


class Weather:
    """Scarica il meteo in un thread. Senza rete resta l'ultimo valore, o sereno. Posizione e indirizzo non vengono mai scritti."""

    def __init__(self, location_path):
        self.condition = "clear"
        self.coordinates = None
        try:
            data = json.loads(Path(location_path).read_text())
            self.coordinates = (float(data["lat"]), float(data["lon"]))
        except (OSError, ValueError, KeyError):
            pass
        forced = os.environ.get("AGENT_WORLD_WEATHER")
        if forced in CONDITIONS:
            self.condition = forced
            self.coordinates = None

    def start(self):
        if self.coordinates is not None:
            threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            self._refresh()
            time.sleep(REFRESH_SECONDS)

    def _refresh(self):
        try:
            url = API_URL.format(lat=self.coordinates[0], lon=self.coordinates[1])
            with urllib.request.urlopen(url, timeout=REQUEST_TIMEOUT_SECONDS) as response:
                code = int(json.loads(response.read())["current"]["weather_code"])
            self.condition = condition_for_code(code)
        except Exception:
            print("meteo: rete o servizio non disponibili, tengo l'ultimo valore", flush=True)


class WeatherFx:
    def __init__(self):
        rng = random.Random(11)
        self.drops = [(rng.random() * WIDTH, rng.random() * HEIGHT, 260 + rng.random() * 140) for _ in range(RAIN_DROPS)]
        self.flakes = [(rng.random() * WIDTH, rng.random() * HEIGHT, 22 + rng.random() * 26, rng.random() * 6.28) for _ in range(SNOW_FLAKES)]
        self._veils = {}
        self._clouds = {}

    @staticmethod
    def _tone_table(color, amount):
        """Tabella per Image.point: avvicina ogni colore a `color` di una quantità tra 0 e 1. Più veloce di una sovrapposizione trasparente."""
        channels = [[int(level * (1 - amount) + target * amount) for level in range(256)] for target in color]
        return channels[0] + channels[1] + channels[2] + list(range(256))

    def _veil_table(self, condition, mode):
        key = (condition, mode)
        if key not in self._veils:
            color, alpha = VEIL[condition][mode]
            self._veils[key] = self._tone_table(color, alpha / 255)
        return self._veils[key]

    def _cloud_mask(self):
        if "mask" not in self._clouds:
            mask = Image.new("L", (CLOUD_STRIP_WIDTH + WIDTH, 120))
            draw = ImageDraw.Draw(mask)
            rng = random.Random(5)
            for _ in range(9):
                x, y, width = rng.randint(0, CLOUD_STRIP_WIDTH), rng.randint(20, 80), rng.randint(90, 170)
                for shift in (-CLOUD_STRIP_WIDTH, 0, CLOUD_STRIP_WIDTH):
                    draw.rounded_rectangle([x + shift, y, x + shift + width, y + 22], radius=11, fill=215)
                    draw.rounded_rectangle([x + shift + width // 5, y - 14, x + shift + width * 3 // 5, y + 8], radius=11, fill=215)
            self._clouds["mask"] = mask
        return self._clouds["mask"]

    @staticmethod
    def flash_strength(now):
        """Intensità del lampo (0 se non c'è): uno ogni circa 9 secondi, lungo 0,3 s."""
        bucket = int(now // FLASH_PERIOD_SECONDS)
        start = bucket * FLASH_PERIOD_SECONDS + (zlib.crc32(str(bucket).encode()) % 5000) / 1000
        age = now - start
        return max(0.0, 1 - age / FLASH_SECONDS) if 0 <= age < FLASH_SECONDS else 0.0

    def draw(self, view, condition, daylight, now):
        """Disegna il meteo e restituisce l'immagine (può essere una nuova)."""
        if condition == "clear":
            return view
        mode = "day" if daylight else "night"
        if condition != "fog":
            drift = int(now * 5) % CLOUD_STRIP_WIDTH
            cloud_color = (236, 238, 244) if daylight else (84, 90, 132)
            view.paste(cloud_color, (0, HEADER_HEIGHT), self._cloud_mask().crop((drift, 0, drift + WIDTH, 120)))
        view = view.point(self._veil_table(condition, mode))
        draw = ImageDraw.Draw(view, "RGBA")
        if condition in ("rain", "thunder"):
            self._rain(draw, daylight, now)
        elif condition == "snow":
            self._snow(draw, daylight, now)
        elif condition == "fog":
            self._fog_streaks(draw, mode, now)
        if condition == "thunder":
            view = self._lightning(view, draw, now)
        return view

    def _rain(self, draw, daylight, now):
        color = (96, 116, 160) if daylight else (150, 178, 230)
        for x, y, speed in self.drops:
            top = (y + now * speed) % (GROUND_Y - HEADER_HEIGHT) + HEADER_HEIGHT
            left = (x - now * speed * 0.18) % WIDTH
            draw.line([left, top, left - 3, top + 9], fill=color)
        for index in range(10):
            splash_x = (index * 53 + int(now * 7) * 31) % WIDTH
            draw.line([splash_x, GROUND_Y + 3 + index % 3 * 6, splash_x + 4, GROUND_Y + 3 + index % 3 * 6], fill=color)

    def _snow(self, draw, daylight, now):
        outline = (150, 168, 200) if daylight else None
        for x, y, speed, phase in self.flakes:
            top = (y + now * speed) % (HEIGHT - HEADER_HEIGHT) + HEADER_HEIGHT
            left = (x + math.sin(now * 0.8 + phase) * 12) % WIDTH
            draw.ellipse([left, top, left + 3, top + 3], fill=(255, 255, 255), outline=outline)

    def _fog_streaks(self, draw, mode, now):
        color = (250, 252, 255, 90) if mode == "day" else (150, 158, 190, 80)
        for index in range(7):
            y = 80 + index * 30
            x = (index * 97 + now * (6 + index)) % (WIDTH + 200) - 200
            draw.rounded_rectangle([x, y, x + 180, y + 4], radius=2, fill=color)

    def _lightning(self, view, draw, now):
        strength = self.flash_strength(now)
        if not strength:
            return view
        bucket = int(now // FLASH_PERIOD_SECONDS)
        rng = random.Random(bucket)
        x = rng.randint(60, WIDTH - 60)
        points = [(x, HEADER_HEIGHT)]
        for y in range(HEADER_HEIGHT + 30, GROUND_Y, 34):
            x += rng.randint(-18, 18)
            points.append((x, y))
        draw.line(points, fill=(255, 250, 200), width=3)
        return view.point(self._tone_table((255, 255, 255), 0.45 * strength))
