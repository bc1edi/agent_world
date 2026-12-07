"""Prova offline di effetti e passanti reali: da eseguire sul Pi in una cartella temporanea. Salva un montaggio in FRAME_OUT."""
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
lots = [lot.name for lot in world.street_at(()).lots if lot.kind not in ("hidden", "unknown")]


def run(seconds, capture_at=()):
    shots = []
    for index in range(int(seconds / DT)):
        clock[0] += DT
        for session in world.sessions.values():
            session.updated_at = clock[0] - (0.0 if session.session_id == "s1" else 1.0)
        frame = world.render(clock[0], DT)
        if any(abs(index * DT - moment) < DT / 2 for moment in capture_at):
            shots.append(frame)
    return shots


world.apply_message({"sid": "s1", "project": "p", "path": [lots[1]], "activity": "lavora", "state": "working", "action": "work"})
world.apply_message({"sid": "s2", "project": "p", "path": [lots[2]], "activity": "lavora", "state": "working", "action": "work"})
world.apply_message({"sid": "s3", "project": "p", "path": [lots[0]], "activity": "lavora", "state": "working", "action": "work"})
world.apply_message({"sid": "s4", "project": "p", "path": [lots[0]], "activity": "x", "state": "done"})
run(7)
passers = run(0.2, capture_at=(0.1,))
labels = [("passanti reali", passers[0])]
for name, moments in (("commit", (0.5, 1.1, 1.8)), ("push", (0.5, 1.2, 1.9, 2.6)), ("tests_ok", (0.6, 1.4, 2.2)), ("tests_fail", (0.4, 1.0, 1.8))):
    world.sessions["s1"].effects = []
    world.apply_message({"sid": "s1", "event": "signal", "signals": [name]})
    world.sessions["s1"].effects = [(kind, clock[0]) for kind, _ in world.sessions["s1"].effects]
    for frame in run(3.4, capture_at=moments):
        labels.append((name, frame))
print("effetti ancora in coda:", len(world.live_effects(world.sessions["s1"].effects, clock[0])))
world.sessions["s1"].effects = []
world.apply_message({"sid": "s1", "state": "error", "activity": "x", "path": [lots[1]]})
world.sessions["s1"].effects = [(kind, clock[0]) for kind, _ in world.sessions["s1"].effects]
for frame in run(1.2, capture_at=(0.8,)):
    labels.append(("errore", frame))

crop = (60, 20, 420, 310)
tile_w, tile_h = 360, 290
columns = 4
sheet = Image.new("RGB", (tile_w * columns, tile_h * ((len(labels) + columns - 1) // columns)))
for index, (label, frame) in enumerate(labels):
    tile = frame.crop(crop)
    ImageDraw.Draw(tile).text((4, 28), label, fill=(255, 255, 255))
    sheet.paste(tile, ((index % columns) * tile_w, (index // columns) * tile_h))
sheet.save(os.environ.get("FRAME_OUT", "effects.png"))
print("scatti:", len(labels))
