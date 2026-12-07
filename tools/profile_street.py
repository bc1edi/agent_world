"""Profila la vista di strada: da eseguire sul Pi in una cartella temporanea."""
import cProfile
import os
import pstats
import sys
import time

sys.path.insert(0, os.getcwd())
os.environ.setdefault("AGENT_WORLD_MAP", os.path.join(os.getcwd(), "map.json"))
import world  # noqa: E402

import random  # noqa: E402

random.seed(5)
base = 1800000000.0 + 41
world.render(base, 0.05)
frames = 400


def run():
    for index in range(frames):
        world.render(base + index * 0.05, 0.05)


started = time.time()
cProfile.run("run()", "street.prof")
print("ms per frame (con profilo):", round((time.time() - started) / frames * 1000, 1))
stats = pstats.Stats("street.prof")
stats.sort_stats("cumulative").print_stats(18)

world.render(base + 3.0, 0.05).save(os.environ.get("FRAME_OUT", "street-frame.png"))
