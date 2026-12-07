"""Prova offline delle pose di Edi: da eseguire sul Pi in una cartella temporanea. Salva un montaggio in FRAME_OUT."""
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
world.street_at(()).rebuild_from_map()
lots = [lot.name for lot in world.street_at(()).lots if lot.kind == "folder" and world.WORLD_MAP.children((lot.name,))]
session = None


def send(**fields):
    world.apply_message({"sid": "s1", "project": "prova", "path": [lots[0]], "activity": "x", **fields})


def run(seconds):
    frame = None
    for _ in range(int(seconds / DT)):
        clock[0] += DT
        world.sessions["s1"].updated_at = max(world.sessions["s1"].updated_at, clock[0] - 0.0)
        frame = world.render(clock[0], DT)
    return frame


shots = []
send(state="working", action="work")
run(5)
for label, fields in (("cammina/lavora", dict(state="working", action="work")),
                      ("scrive", dict(state="working", action="edit")),
                      ("pensa", dict(state="working", action="think")),
                      ("aspetta", dict(state="waiting")),
                      ("fatto", dict(state="done"))):
    send(**fields)
    for index in range(3):
        frame = run(0.15 if index else 0.4)
        shots.append((label, frame))

send(state="working", action="work", path=[lots[0], world.WORLD_MAP.children((lots[0],))[0]["n"]])
avatar = world.sessions["s1"].avatar
entering = 0
for _ in range(80):
    clock[0] += DT
    frame = world.render(clock[0], DT)
    if avatar.enter_left >= 0:
        entering += 1
        if entering in (2, 6):
            shots.append(("porta", frame))
    if avatar.street != () :
        break
print("ingresso in porta: %.2f s di posa di spalle, strada dopo:" % (entering * DT), avatar.street != ())

crop = (120, 150, 360, 310)
sheet = Image.new("RGB", (240 * 4, 160 * ((len(shots) + 3) // 4)))
for index, (label, frame) in enumerate(shots):
    tile = frame.crop(crop)
    ImageDraw.Draw(tile).text((4, 2), label, fill=(255, 255, 255))
    sheet.paste(tile, ((index % 4) * 240, (index // 4) * 160))
sheet.save(os.environ.get("FRAME_OUT", "poses.png"))
