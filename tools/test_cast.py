"""Prova offline delle creature: da eseguire sul Pi in una cartella temporanea. Salva un montaggio in FRAME_OUT."""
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
world.street_at(()).rebuild_from_map()
lots = [lot.name for lot in world.street_at(()).lots if lot.kind not in ("hidden", "unknown")]


def run(seconds, capture_at=()):
    shots = []
    steps = int(seconds / DT)
    for index in range(steps):
        clock[0] += DT
        world.sessions["s1"].updated_at = clock[0]
        frame = world.render(clock[0], DT)
        if any(abs(index * DT - moment) < DT / 2 for moment in capture_at):
            shots.append(frame.crop((0, 140, 480, 320)))
    return shots


world.apply_message({"sid": "s1", "project": "prova", "path": [lots[1]], "activity": "lavora", "state": "working"})
shots = run(6)


def helper(identifier, kind, target, tool_class=""):
    message = {"sid": "s1", "event": "helper_start", "helper": identifier, "kind": kind, "path": [lots[target]]}
    if tool_class:
        message["tool_class"] = tool_class
    world.apply_message(message)


helper("a", "Explore", 1)
helper("b", "Plan", 2)
helper("c", "general-purpose", 3, "web")
helper("d", "general-purpose", 4)
helper("e", "other", 0)
helper("f", "general-purpose", 3)
world.sessions["s1"].helpers["f"].started_at -= 200
world.sessions["s1"].helpers["f"].updated_at = time.time()
shots += run(4.2, capture_at=(0.2, 1.0, 2.0, 3.2))
shots += run(6)[:0]
for name in "abcdef":
    world.apply_message({"sid": "s1", "event": "helper_stop", "helper": name})
shots += run(7, capture_at=(0.3, 1.5, 3.0, 4.5, 6.5))
print("creature rimaste:", sum(1 for c in world.CAST.creatures.values() if c.mode != "gone"))
print("stati:", sorted((c.species, c.mode) for c in world.CAST.creatures.values()))
sheet = Image.new("RGB", (480 * 3, 180 * ((len(shots) + 2) // 3)))
for index, shot in enumerate(shots):
    sheet.paste(shot, ((index % 3) * 480, (index // 3) * 180))
sheet.save(os.environ.get("FRAME_OUT", "cast_test.png"))
print("scatti:", len(shots))
