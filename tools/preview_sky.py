"""Prova offline di giorno, crepuscolo e notte con altezze del sole finte. Da eseguire sul Pi in una cartella temporanea."""
import os
import random
import sys

sys.path.insert(0, os.getcwd())
os.environ.setdefault("AGENT_WORLD_MAP", os.path.join(os.getcwd(), "map.json"))
import world  # noqa: E402
from PIL import Image  # noqa: E402

ELEVATIONS = [30, 2, -1, -4, -7, -12]
random.seed(5)
base = 1800000000.0
world.render(base + 41, 0.05)
for label, offset in (("street", 41), ("map", 5)):
    sheet = Image.new("RGB", (480 * 3, 320 * 2))
    for index, elevation in enumerate(ELEVATIONS):
        world.SKY.forced_elevation = elevation
        world.SKY._checked_at = 0
        frame = world.render(base + offset + index * 60, 0.05)
        sheet.paste(frame, ((index % 3) * 480, (index // 3) * 320))
        print(label, elevation, world.THEME_NAME, world.SKY.state(base))
    sheet.save(f"sky-{label}.png")
