"""Prova offline delle sei condizioni meteo, di giorno e di notte. Da eseguire sul Pi in una cartella temporanea."""
import os
import random
import sys
import time

sys.path.insert(0, os.getcwd())
os.environ.setdefault("AGENT_WORLD_MAP", os.path.join(os.getcwd(), "map.json"))
import world  # noqa: E402
from PIL import Image  # noqa: E402

random.seed(5)
base = 1800000000.0
world.render(base + 41, 0.05)
for label, elevation in (("day", 30), ("night", -30)):
    sheet = Image.new("RGB", (480 * 3, 320 * 2))
    for index, condition in enumerate(("clear", "clouds", "rain", "snow", "fog", "thunder")):
        world.WEATHER.condition = condition
        world.SKY.forced_elevation = elevation
        world.SKY._checked_at = 0
        moment = base + 41 + index * 60
        if condition == "thunder":
            while not world.WEATHER_FX.flash_strength(moment):
                moment += 0.05
        sheet.paste(world.render(moment, 0.05), ((index % 3) * 480, (index // 3) * 320))
    sheet.save(f"weather-{label}.png")
frames = 300
world.WEATHER.condition = "thunder"
started = time.time()
for index in range(frames):
    world.render(base + 41 + index * 0.05, 0.05)
print("thunder ms/frame", round((time.time() - started) / frames * 1000, 1))
world.WEATHER.condition = "clear"
started = time.time()
for index in range(frames):
    world.render(base + 41 + index * 0.05, 0.05)
print("clear ms/frame", round((time.time() - started) / frames * 1000, 1))
