"""Prova offline: chi sta fermo non si sovrappone, solo chi cammina incrocia. Da eseguire sul Pi in una cartella temporanea."""
import itertools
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
shots, worst, previous, frames_checked = [], [], {}, [0]


def run(seconds, label=None, every=0.5):
    for index in range(int(seconds / DT)):
        clock[0] += DT
        for session in world.sessions.values():
            session.updated_at = clock[0] - (0.0 if session.session_id == "s1" else 1.0)
        frame = world.render(clock[0], DT)
        session = world.sessions["s1"]
        entries = world.CAST.entries(session.avatar, session.avatar.place()) + world.PASSERS.entries(
            [s for s in world.sessions.values() if s is not session], session.avatar)
        still = [(session.avatar.x, world.SPRITES["stand_right"].width, session.avatar.moving)]
        for entry in entries:
            shift = world.CROWD.shift.get(entry.key, 0.0)
            settled = abs(shift - previous.get(entry.key, shift)) < 1e-6
            previous[entry.key] = shift
            still.append((entry.x + shift, entry.width, entry.moving or not settled))
        if index * DT > 3 and not session.avatar.moving:
            fixed = [(x, w) for x, w, moving in still if not moving]
            for (xa, wa), (xb, wb) in itertools.combinations(fixed, 2):
                frames_checked[0] += 1
                if abs(xa - xb) < (wa + wb) / 2 * 0.5:
                    worst.append(abs(xa - xb) - (wa + wb) / 2 * 0.5)
        if label and index % int(every / DT) == 0:
            shots.append(frame.crop((60, 150, 420, 310)))


world.apply_message({"sid": "s1", "project": "p", "path": [lots[1]], "activity": "x", "state": "working", "action": "work"})
world.apply_message({"sid": "s2", "project": "p", "path": [lots[1]], "activity": "x", "state": "working", "action": "work"})
world.apply_message({"sid": "s3", "project": "p", "path": [lots[1]], "activity": "x", "state": "working", "action": "work"})
run(4)
for name, kind in (("a", "Explore"), ("b", "Plan"), ("c", "general-purpose")):
    world.apply_message({"sid": "s1", "event": "helper_start", "helper": name, "kind": kind, "path": [lots[1]]})
world.sessions["s1"].helpers["c"].started_at -= 200
shots_start = len(shots)
run(9, label=True, every=0.75)
print("coppie ferme controllate:", frames_checked[0], "sovrapposte:", len(worst), "peggiore:", round(min(worst), 1) if worst else "nessuna")
sheet = Image.new("RGB", (360 * 4, 160 * ((len(shots) + 3) // 4)))
for index, tile in enumerate(shots):
    sheet.paste(tile, ((index % 4) * 360, (index // 4) * 160))
sheet.save(os.environ.get("FRAME_OUT", "crowd.png"))
