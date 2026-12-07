#!/usr/bin/env python3
"""Ricava dai registri veri di Claude Code chi ha lavorato nel video: modello, ruolo e ordine di ogni sub agent.

Uso: teaser_agents.py <registro sessione .jsonl> <uscita .agents.json>
L'ordine mostrato è la descrizione breve che il main agent stesso ha dato al sub agent.
"""
import json
import re
import sys
from pathlib import Path

MODEL_NAMES = {"claude-opus-5-5": "Opus 5.5", "claude-sonnet-5-5": "Sonnet 5.5", "claude-haiku-5-5": "Haiku 5.5",
               "claude-fable-5-2": "Fable 5.2"}
ROLES = {"Explore": "Explorer", "Plan": "Planner"}
WEB_TOOLS = {"WebSearch", "WebFetch"}
LEAD_GOAL = "Build the agent_world project: files, tests, commit and push"


def models_and_tools(path):
    models, tools = [], set()
    for line in open(path):
        record = json.loads(line)
        if record.get("type") != "assistant":
            continue
        message = record["message"]
        if message.get("model") in MODEL_NAMES and message["model"] not in models:
            models.append(message["model"])
        tools |= {part["name"] for part in message.get("content", []) if part.get("type") == "tool_use"}
    return models, tools


SERVICE_PHRASES = [r"work in [^.]*\.", r"working directory: \S*\.", r"reply in english[^.]*\.", r"write in english[^.]*\.",
                   r"do not use any skill[^.]*\.", r"touch nothing[^.]*\.", r"do not touch anything[^.]*\.",
                   r"use absolute paths[^.]*\.", r"do these in order[^.]*\.", r"\(absolute path [^)]*\)"]
BOILERPLATE = re.compile("|".join(SERVICE_PHRASES), re.IGNORECASE)


def orders_given(session_path):
    """Il testo degli ordini del main agent, senza le frasi di servizio uguali per tutti."""
    orders = {}
    for line in open(session_path):
        record = json.loads(line)
        if record.get("type") != "assistant":
            continue
        for part in record["message"].get("content", []):
            if part.get("type") == "tool_use" and part["name"] in ("Agent", "Task"):
                brief = BOILERPLATE.sub("", part["input"].get("prompt", ""))
                brief = re.sub(r"Run: python3 -c '[^']*'\s*Then", "Wait, then", brief)
                brief = brief.replace("agent_world/", "")
                orders[part["input"].get("description", "")] = re.sub(r"\s+", " ", brief).strip()
    return orders


def role_for(meta, tools, description):
    if meta["agentType"] in ROLES:
        return ROLES[meta["agentType"]]
    if tools & WEB_TOOLS:
        return "Researcher"
    return "Coder" if "script" in description.lower() or ".py" in description else "Builder"


def main(session_path, output_path):
    session_path = Path(session_path)
    lead_models, _ = models_and_tools(session_path)
    orders = orders_given(session_path)
    agents = {"lead": {"name": "edi.md", "model": "Claude " + MODEL_NAMES[lead_models[0]], "goal": LEAD_GOAL}}
    for transcript in sorted((session_path.with_suffix("") / "subagents").glob("agent-*.jsonl")):
        meta = json.loads(transcript.with_suffix(".meta.json").read_text())
        models, tools = models_and_tools(transcript)
        helper_id = transcript.stem.removeprefix("agent-")[:12]
        agents[helper_id] = {"role": role_for(meta, tools, meta["description"]), "model": MODEL_NAMES[models[0]],
                             "order": meta["description"], "brief": orders.get(meta["description"], "")}
    Path(output_path).write_text(json.dumps(agents, indent=2) + "\n")
    for key, agent in agents.items():
        print(key, agent)


if __name__ == "__main__":
    main(*sys.argv[1:3])
