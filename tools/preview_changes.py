#!/usr/bin/env python3
"""Filmato di prova: nascite a ologramma, roghi e aiutanti che compaiono e bruciano. Uso: preview_changes.py uscita.mp4"""
import os
import subprocess
import sys
from pathlib import Path

BASE = Path(os.environ.get("WORLD_DIR", Path(__file__).resolve().parent.parent / "pi"))
os.environ.update({"AGENT_WORLD_THEME": "light", "AGENT_WORLD_MAP": "/nonexistent/map.json",
                   "AGENT_WORLD_LOCATION": "/nonexistent/location.json"})
sys.path.insert(0, str(BASE))

import time  # noqa: E402

SIM = [1_800_000_000.0]
REAL_CLOCK = time.perf_counter
time.time = lambda: SIM[0]

import world  # noqa: E402
from PIL import Image  # noqa: E402

FPS = 20
ROOM = ["Scrivania", "prova"]
world.WORLD_MAP.root = [{"n": "Scrivania", "k": "folder", "c": [
    {"n": "prova", "k": "folder", "c": [{"n": "vecchia", "k": "folder"}], "x": [["note.md", "doc"]]}]}]
world.WORLD_MAP.loaded_mtime = 1


def say(**message):
    world.apply_message({"sid": "lead", "project": "prova", "state": "working", "activity": "", "path": ROOM, **message})


def helper(event, name, kind):
    world.apply_message({"sid": "lead", "event": event, "helper": name, "kind": kind, "path": ROOM + ["vecchia"]})


def change(created=(), removed=()):
    world.apply_message({"sid": "lead", "event": "change",
                         "created": [[ROOM + [name], kind, category] for name, kind, category in created],
                         "removed": [ROOM + [name] for name in removed]})


SCRIPT = [
    (0.0, lambda: say(activity="lavora nella stanza")),
    (2.5, lambda: change(created=[("app.py", "file", "code")])),
    (5.0, lambda: change(created=[("nuova", "folder", "folder")])),
    (7.5, lambda: helper("helper_start", "a", "Explore")),
    (8.0, lambda: helper("helper_start", "b", "Plan")),
    (13.0, lambda: change(removed=["vecchia"])),
    (13.4, lambda: change(removed=["note.md"])),
    (18.5, lambda: helper("helper_stop", "a", "Explore")),
    (18.8, lambda: helper("helper_stop", "b", "Plan")),
]
END_SECONDS = 26.0


def main(output):
    encoder = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "960x640",
                                "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", output], stdin=subprocess.PIPE)
    pending, costs = list(SCRIPT), []
    for index in range(int(END_SECONDS * FPS)):
        while pending and pending[0][0] <= index / FPS:
            pending.pop(0)[1]()
        if "lead" in world.sessions:
            world.sessions["lead"].updated_at = SIM[0]
        started = REAL_CLOCK()
        frame = world.render(SIM[0], 1 / FPS)
        costs.append(REAL_CLOCK() - started)
        encoder.stdin.write(frame.resize((960, 640), Image.NEAREST).tobytes())
        SIM[0] += 1 / FPS
    encoder.stdin.close()
    encoder.wait()
    costs.sort()
    print(f"{output}: fotogramma mediano {costs[len(costs) // 2] * 1000:.1f} ms, 95% {costs[int(len(costs) * 0.95)] * 1000:.1f} ms")


if __name__ == "__main__":
    main(sys.argv[1])
