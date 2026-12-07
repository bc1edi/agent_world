"""Prova offline di creature e passanti dentro una stanza. Da eseguire sul Pi in una cartella temporanea."""
import os
import sys
import time

os.environ.setdefault("AGENT_WORLD_THEME", "light")
sys.path.insert(0, os.getcwd())
os.environ.setdefault("AGENT_WORLD_MAP", os.path.join(os.getcwd(), "map.json"))
import world  # noqa: E402
from PIL import Image  # noqa: E402

DT = 0.05
clock = [time.time()]
world.refresh_map(clock[0])
for street in world.streets.values():
    street.rebuild_from_map()
ROOM = ["Scrivania", "raspy"]
shots = []


def run(seconds, capture=()):
    for index in range(int(seconds / DT)):
        clock[0] += DT
        for session in world.sessions.values():
            session.updated_at = clock[0] - (0.0 if session.session_id == "s1" else 1.0)
        frame = world.render(clock[0], DT)
        if any(abs(index * DT - moment) < DT / 2 for moment in capture):
            shots.append(frame.crop((0, 120, 480, 320)))


world.apply_message({"sid": "s1", "project": "p", "path": ROOM, "activity": "x", "state": "working", "action": "work"})
world.apply_message({"sid": "s2", "project": "p", "path": ROOM, "activity": "x", "state": "working", "action": "work"})
run(4)
world.apply_message({"sid": "s1", "event": "helper_start", "helper": "a", "kind": "Explore", "path": ROOM + ["tools"]})
world.apply_message({"sid": "s1", "event": "helper_start", "helper": "b", "kind": "Plan", "path": ROOM + ["hooks"]})
run(9, capture=(0.4, 1.5, 3, 5, 8))
for name in "ab":
    world.apply_message({"sid": "s1", "event": "helper_stop", "helper": name})
run(8, capture=(1, 3, 5))
sheet = Image.new("RGB", (480 * 2, 200 * ((len(shots) + 1) // 2)))
for index, tile in enumerate(shots):
    sheet.paste(tile, ((index % 2) * 480, (index // 2) * 200))
sheet.save(os.environ.get("FRAME_OUT", "room_life.png"))
print("stati creature:", sorted((c.species, c.mode) for c in world.CAST.creatures.values()))
