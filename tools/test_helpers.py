"""Prova offline dei messaggi degli aiutanti: da eseguire sul Pi in una cartella temporanea."""
import os
import sys

sys.path.insert(0, os.getcwd())
os.environ.setdefault("AGENT_WORLD_MAP", os.path.join(os.getcwd(), "map.json"))
import world  # noqa: E402

world.apply_message({"sid": "s1", "project": "raspy", "path": ["Scrivania", "raspy"], "activity": "legge x", "state": "working"})
goal_before = world.sessions["s1"].goal
state_before = (world.sessions["s1"].state, world.sessions["s1"].activity)
world.apply_message({"sid": "nessuna", "event": "helper_start", "helper": "aaa", "kind": "Explore", "path": []})
print("sessione sconosciuta ignorata:", "nessuna" not in world.sessions)
world.apply_message({"sid": "s1", "event": "helper_start", "helper": "aaa", "kind": "Explore", "path": ["Scrivania"]})
world.apply_message({"sid": "s1", "event": "helper_activity", "helper": "aaa", "kind": "Explore", "tool_class": "web", "path": ["Scrivania", "raspy", "pi"]})
world.apply_message({"sid": "s1", "event": "helper_start", "helper": "bbb", "kind": "nome-strano", "path": []})
for index in range(12):
    world.apply_message({"sid": "s1", "event": "helper_start", "helper": f"x{index}", "kind": "Plan"})
helpers = world.sessions["s1"].helpers
print("aiutanti (max 8):", len(helpers))
print("aaa:", helpers["aaa"])
print("tipo sconosciuto diventa:", helpers["bbb"].kind)
world.apply_message({"sid": "s1", "event": "helper_stop", "helper": "aaa"})
print("aaa finito:", helpers["aaa"].finished)
print("Edi invariato:", world.sessions["s1"].goal == goal_before, (world.sessions["s1"].state, world.sessions["s1"].activity) == state_before)
