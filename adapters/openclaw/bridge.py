#!/usr/bin/env python3
"""OpenClaw adapter bridge: translates OpenClaw hook & gateway metadata into Protocol v2 events.

Never reads or forwards message bodies, prompts, or conversation text. All privacy
filtering and UDP publishing run through hooks/world_common.py and pc/privacy.py.
"""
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

AGENT_NAME = "openclaw"
PROFILE_NAME = os.environ.get("AGENT_WORLD_PROFILE") or None

TEXTS = {
    "it": {
        "started": "sessione avviata",
        "thinking": "sta pensando…",
        "compacting": "riordina la memoria",
        "compacted": "memoria riordinata",
        "done": "fatto, tocca a te",
        "stopped": "si è fermato per un errore",
        "failed_step": "un passaggio non è riuscito",
    },
    "en": {
        "started": "session started",
        "thinking": "thinking…",
        "compacting": "tidying up memory",
        "compacted": "memory tidied",
        "done": "done, your turn",
        "stopped": "stopped by an error",
        "failed_step": "a step failed",
    },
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
    for key in ("file_path", "notebook_path", "path", "target_file", "filename", "file", "command", "cmd", "kind"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            cleaned[key] = val.strip()
    if "file_path" not in cleaned and isinstance(raw.get("filePath"), str) and raw["filePath"].strip():
        cleaned["file_path"] = raw["filePath"].strip()
    return cleaned


def _extract_model(payload, privacy):
    raw_model = payload.get("model")
    if isinstance(raw_model, dict):
        raw_model = raw_model.get("primary") or raw_model.get("id") or ""
    return sanitize_model(raw_model, privacy) if isinstance(raw_model, str) and raw_model else ""


def _resolve_event_name(payload):
    event = payload.get("event")
    if isinstance(event, str) and event.strip():
        return event.strip()
    ev_type = str(payload.get("type") or "").strip()
    action = str(payload.get("action") or "").strip()
    if ev_type and action:
        return f"{ev_type}:{action}"
    return ev_type


def handle_payload(payload, profile_name=PROFILE_NAME):
    """Translate one OpenClaw metadata payload into Protocol v2 and publish."""
    if not isinstance(payload, dict):
        return
    profile = load_profile(profile_name)
    privacy = Privacy()
    lang = _profile_language(profile)

    event_name = _resolve_event_name(payload)
    sid = str(payload.get("session_id") or payload.get("sessionKey") or payload.get("sessionId") or "default")
    cwd = payload.get("cwd") or payload.get("workspaceDir") or os.getcwd()
    model = _extract_model(payload, privacy)
    base = {"session_id": sid, "agent": AGENT_NAME, "cwd": cwd}
    if model:
        base["model"] = model

    lifecycle_map = {
        "message:received": ("working", _text("thinking", lang), "think", "think"),
        "message:sent": ("done", _text("done", lang), "done", ""),
        "command:new": ("idle", _text("started", lang), "wait", ""),
        "command:reset": ("idle", _text("started", lang), "wait", ""),
        "command:stop": ("done", _text("done", lang), "done", ""),
        "session:compact:before": ("working", _text("compacting", lang), "think", "think"),
        "session:compact:after": ("idle", _text("compacted", lang), "done", ""),
        "agent:bootstrap": ("idle", _text("started", lang), "wait", ""),
        "turn:start": ("working", _text("thinking", lang), "think", "think"),
        "turn:end": ("done", _text("done", lang), "done", ""),
        "turn:error": ("error", _text("stopped", lang), "error", ""),
        "session:end": ("end", "", "done", ""),
    }
    if event_name in lifecycle_map:
        state, activity, interaction, action = lifecycle_map[event_name]
        ev = {
            **base,
            "state": state,
            "activity": activity,
            "target": "",
            "interaction": interaction,
        }
        if action:
            ev["action"] = action
        publish(ev, profile_name)
        return

    if event_name in ("tool:before", "tool:start"):
        tool = str(payload.get("tool") or payload.get("tool_name") or payload.get("name") or "")
        tool_input = _normalize_tool_input(payload.get("tool_input") or payload.get("args"))
        low_tool = tool.strip().lower()

        if low_tool in ("write", "edit", "write_file", "create_file"):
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

        if low_tool in ("subagent", "sessions_spawn", "delegate", "task", "agent") and helpers_enabled(profile):
            helper_id = str(payload.get("call_id") or payload.get("toolCallId") or "claw-sub")[:12]
            publish({
                **base,
                "helper": {"id": helper_id, "kind": "general-purpose", "event": "helper_start"},
            }, profile_name)
        return

    if event_name in ("tool:after", "tool:result"):
        tool = str(payload.get("tool") or payload.get("tool_name") or payload.get("name") or "")
        tool_input = _normalize_tool_input(payload.get("tool_input") or payload.get("args"))
        low_tool = tool.strip().lower()
        failed = bool(payload.get("error")) or (payload.get("success") is False)

        if low_tool in ("subagent", "sessions_spawn", "delegate", "task", "agent") and helpers_enabled(profile):
            helper_id = str(payload.get("call_id") or payload.get("toolCallId") or "claw-sub")[:12]
            publish({
                **base,
                "helper": {"id": helper_id, "kind": "general-purpose", "event": "helper_stop"},
            }, profile_name)

        if low_tool in ("exec", "bash", "shell", "process", "terminal"):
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
        raw = sys.stdin.read()
        if not raw.strip():
            return
        payload = json.loads(raw)
        handle_payload(payload)
    except Exception:
        pass


if __name__ == "__main__":
    main()
