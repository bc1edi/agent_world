"""Prova offline delle stanze: ogni cartella è una stanza, i file sono oggetti. Da eseguire sul Pi in una cartella temporanea."""
import os
import sys
import time

os.environ.setdefault("AGENT_WORLD_THEME", "light")
sys.path.insert(0, os.getcwd())
os.environ.setdefault("AGENT_WORLD_MAP", os.path.join(os.getcwd(), "map.json"))
import world  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

DT = 0.05
clock = [time.time()]
world.refresh_map(clock[0])
for street in world.streets.values():
    street.rebuild_from_map()
shots = []


def move(label, path, file_target=False, seconds=12, capture=(), settle=None):
    world.apply_message({"sid": "s1", "project": "prova", "path": list(path), "activity": "x", "state": "working", "action": "work",
                         **({"file": True} if file_target else {})})
    avatar = world.sessions["s1"].avatar
    arrived = None
    for index in range(int(seconds / DT)):
        clock[0] += DT
        world.sessions["s1"].updated_at = clock[0]
        frame = world.render(clock[0], DT)
        t = index * DT
        if any(abs(t - moment) < DT / 2 for moment in capture):
            tile = frame.crop((0, 0, 480, 320))
            ImageDraw.Draw(tile).text((6, 28), label, fill=(255, 0, 80))
            shots.append(tile)
        destination = tuple(path[:-1]) if file_target else tuple(path)
        if arrived is None and avatar.street == destination and not avatar.moving and avatar.enter_left < 0:
            arrived = t
    print(f"{label}: stanza {avatar.street}, arrivato dopo {arrived if arrived is None else round(arrived, 1)} s")


move("1 strada ->Scrivania", ["Scrivania"], capture=(0.3, 1.2, 2.5, 5))
move("2 raspy", ["Scrivania", "raspy"], capture=(1, 3, 6))
move("3 file in pi", ["Scrivania", "raspy", "pi", "world.py"], file_target=True, capture=(1, 3, 6, 9))
move("4 indietro", ["Scrivania", "raspy"], capture=(1, 3, 6))
move("5 salto lontano", ["Documenti"], capture=(2,))
sheet = Image.new("RGB", (480 * 3, 320 * ((len(shots) + 2) // 3)))
for index, tile in enumerate(shots):
    sheet.paste(tile, ((index % 3) * 480, (index // 3) * 320))
sheet.save(os.environ.get("FRAME_OUT", "rooms.png"))
print("scatti", len(shots))
