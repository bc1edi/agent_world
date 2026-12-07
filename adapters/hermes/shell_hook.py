#!/usr/bin/env python3
"""Hermes Agent shell hook adapter for agent_world.

Reads Hermes config.yaml shell hook JSON from stdin and publishes Protocol v2
events with "agent": "hermes" via hooks/world_common.py and pc/privacy.py.
Never blocks, never raises, and never forwards prompt or message content.
"""
import argparse
import json
import os
import sys
from pathlib import Path

HOOKS_DIR = Path(__file__).resolve().parent.parent.parent / "hooks"
sys.path.insert(0, str(HOOKS_DIR))
from world_common import (  # noqa: E402
    Privacy,
    command_signals,
    describe_generic_tool,
    helpers_enabled,
    load_profile,
    path_changes,
    publish,
    sanitize_model,
)

AGENT_NAME = "hermes"
PROFILE_NAME = os.environ.get("AGENT_WORLD_PROFILE") or None

TEXTS = {
    "it": {
        "started": "sessione avviata",
        "thinking": "sta pensando…",
        "done": "fatto, tocca a te",
        "stopped": "si è fermato per un errore",
        "failed_step": "un passaggio non è riuscito",
    },
    "en": {
        "started": "session started",
        "thinking": "thinking…",
        "done": "done, your turn",
        "stopped": "stopped by an error",
        "failed_step": "a step failed",
    },
}

_DELEGATE_TOOLS = {"delegate_task", "subagent", "agent", "task"}
_SHELL_TOOLS = {"terminal", "bash", "shell", "exec", "execute_code"}
_CREATE_TOOLS = {"write_file", "write", "create_file", "patch"}
_HELPER_KIND_MAP = {
    "explore": "Explore",
    "research": "Explore",
    "plan": "Plan",
    "planner": "Plan",
    "general": "general-purpose",
    "general-purpose": "general-purpose",
}


def _profile_language(profile):
    lang = profile.get("language", "en")
    return lang if lang in TEXTS else "en"


def _text(key, language):
    return TEXTS.get(language, TEXTS["en"]).get(key, key)


def _normalize_tool_input(raw):
    if not isinstance(raw, dict):
        return {}
    cleaned = {}
    for key in ("file_path", "notebook_path", "path", "target_file", "filename", "file", "command", "cmd", "kind", "role"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            cleaned[key] = val.strip()
    if "file_path" not in cleaned:
        for alt in ("filePath", "target"):
            val = raw.get(alt)
            if isinstance(val, str) and val.strip():
                cleaned["file_path"] = val.strip()
                break
    return cleaned


def _extract_model(payload, privacy):
    raw = payload.get("model")
    if isinstance(raw, dict):
        raw = raw.get("id") or raw.get("name") or raw.get("model") or ""
    return sanitize_model(raw, privacy) if isinstance(raw, str) and raw else ""


def _map_helper_kind(raw_kind):
    if not isinstance(raw_kind, str):
        return "general-purpose"
    return _HELPER_KIND_MAP.get(raw_kind.strip().lower(), "other")


def handle_payload(payload, event_override=None, profile_name=PROFILE_NAME):
    """Translate one Hermes shell hook payload into Protocol v2 and publish."""
    if not isinstance(payload, dict):
        payload = {}
    profile = load_profile(profile_name)
    privacy = Privacy()
    lang = _profile_language(profile)

    event_name = str(
        event_override
        or payload.get("event")
        or payload.get("hook")
        or payload.get("hook_event_name")
        or ""
    ).strip()
    sid = str(payload.get("session_id") or payload.get("sessionId") or "default")
    cwd = payload.get("cwd") or payload.get("workspace") or os.getcwd()
    model = _extract_model(payload, privacy)

    base = {"session_id": sid, "agent": AGENT_NAME, "cwd": cwd}
    if model:
        base["model"] = model

    if event_name == "session_start":
        publish({
            **base,
            "state": "idle",
            "activity": _text("started", lang),
            "target": "",
            "interaction": "wait",
        }, profile_name)
        return

    if event_name == "session_end":
        publish({
            **base,
            "state": "end",
            "activity": "",
            "target": "",
            "interaction": "done",
        }, profile_name)
        return

    if event_name == "pre_llm_call":
        publish({
            **base,
            "state": "working",
            "activity": _text("thinking", lang),
            "target": "",
            "interaction": "think",
            "action": "think",
        }, profile_name)
        return

    if event_name == "error":
        publish({
            **base,
            "state": "error",
            "activity": _text("stopped", lang),
            "target": "",
            "interaction": "error",
        }, profile_name)
        return

    if event_name == "pre_tool_call":
        tool = str(payload.get("tool_name") or payload.get("tool") or "")
        tool_input = _normalize_tool_input(
            payload.get("tool_input") or payload.get("arguments") or payload.get("args")
        )
        low_tool = tool.strip().lower()

        if low_tool in _CREATE_TOOLS:
            target_path = tool_input.get("file_path") or tool_input.get("path") or ""
            if target_path and not os.path.exists(target_path):
                publish({**base, "created": [target_path], "removed": []}, profile_name)

        activity, target, interaction = describe_generic_tool(tool, tool_input, privacy, language=lang)
        publish({
            **base,
            "state": "working",
            "activity": activity,
            "target": target,
            "interaction": interaction,
            "action": "edit" if interaction == "edit" else "work",
        }, profile_name)

        if low_tool in _DELEGATE_TOOLS and helpers_enabled(profile):
            helper_id = str(
                payload.get("task_id")
                or payload.get("subagent_id")
                or payload.get("agent_id")
                or payload.get("call_id")
                or "hermes-task"
            )[:12]
            kind = _map_helper_kind(tool_input.get("kind") or tool_input.get("role") or payload.get("agent_type"))
            publish({
                **base,
                "helper": {"id": helper_id, "kind": kind, "event": "helper_start"},
            }, profile_name)
        return

    if event_name == "post_tool_call":
        tool = str(payload.get("tool_name") or payload.get("tool") or "")
        tool_input = _normalize_tool_input(
            payload.get("tool_input") or payload.get("arguments") or payload.get("args")
        )
        low_tool = tool.strip().lower()
        exit_code = payload.get("exit_code")
        failed = bool(payload.get("error")) or (exit_code is not None and exit_code != 0) or (payload.get("success") is False)

        if low_tool in _DELEGATE_TOOLS and helpers_enabled(profile):
            helper_id = str(
                payload.get("task_id")
                or payload.get("subagent_id")
                or payload.get("agent_id")
                or payload.get("call_id")
                or "hermes-task"
            )[:12]
            kind = _map_helper_kind(tool_input.get("kind") or tool_input.get("role") or payload.get("agent_type"))
            publish({
                **base,
                "helper": {"id": helper_id, "kind": kind, "event": "helper_stop"},
            }, profile_name)

        if low_tool in _SHELL_TOOLS:
            cmd = tool_input.get("command") or tool_input.get("cmd") or ""
            created, removed = path_changes(cmd, cwd)
            if created or removed:
                publish({**base, "created": created, "removed": removed}, profile_name)
            sigs = command_signals(cmd)
            if failed:
                ev = {
                    **base,
                    "state": "error",
                    "activity": _text("failed_step", lang),
                    "target": "",
                    "interaction": "error",
                }
                if "tests" in sigs:
                    ev["signals"] = ["tests_fail"]
                publish(ev, profile_name)
                return
            if sigs:
                mapped = [{"commit": "commit", "push": "push", "tests": "tests_ok"}[s] for s in sigs]
                publish({**base, "signals": mapped}, profile_name)
            return

        if failed:
            publish({
                **base,
                "state": "error",
                "activity": _text("failed_step", lang),
                "target": "",
                "interaction": "error",
            }, profile_name)


def main():
    try:
        parser = argparse.ArgumentParser(add_help=False)
        parser.add_argument("--event", default=None)
        args, _ = parser.parse_known_args()
        raw = sys.stdin.read() if not sys.stdin.isatty() else ""
        payload = json.loads(raw) if raw.strip() else {}
        handle_payload(payload, event_override=args.event)
    except Exception:
        pass


if __name__ == "__main__":
    main()
