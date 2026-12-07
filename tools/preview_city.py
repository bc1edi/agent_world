"""Prova offline della mappa a graticolato: da eseguire sul Pi in una cartella temporanea."""
import os
import sys
import time

sys.path.insert(0, os.getcwd())
os.environ.setdefault("AGENT_WORLD_MAP", os.path.join(os.getcwd(), "map.json"))
import world  # noqa: E402

theme = world.THEME_NAME
path = tuple(sys.argv[1:]) or ("Scrivania",)
now = time.time()
world.WORLD_MAP.refresh(now + 10)
view = world.CITY_VIEW
started = time.time()
flat = view.render_flat(path, now)
print("flat build", round(time.time() - started, 2), "s")
world.draw_map_header(world.ImageDraw.Draw(flat), now)
flat.convert("RGB").save(f"flat-{theme}.png")
started = time.time()
for index in range(40):
    view.render_flat(path, now + index / 20)
print("flat frame ms", round((time.time() - started) / 40 * 1000, 1))
