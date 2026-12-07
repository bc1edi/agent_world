#!/usr/bin/env python3
"""OpenCode adapter bridge: translates OpenCode hook/event payloads into Protocol v2 events.

All privacy filtering, path sanitization, model sanitization, and UDP publishing
are delegated to hooks/world_common.py and pc/privacy.py.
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

AGENT_NAME = "opencode"
PROFILE_NAME = os.environ.get("AGENT_WORLD_PROFILE") or None

TEXTS = {
    "it": {
        "started": "sessione avviata",
        "thinking": "sta pensando…",
        "done": "fatto, tocca a te",
        "stopped": "si è fermato per un errore",
        "needs_you": "ha bisogno di te",
        "failed_step": "un passaggio non è riuscito",
    },
    "en": {
        "started": "session started",
        "thinking": "thinking…",
        "done": "done, your turn",
        "stopped": "stopped by an error",
        "needs_you": "needs you",
        "failed_step": "a step failed",
    },
}

_HELPER_KIND_MAP = {
    "explore": "Explore",
    "plan": "Plan",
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
    for key in ("file_path", "notebook_path", "path", "target_file", "filename", "file", "command", "cmd", "subagent_type", "kind"):
        val = raw.get(key)
        if isinstance(val, str) and val.strip():
            cleaned[key] = val.strip()
    if "file_path" not in cleaned and isinstance(raw.get("filePath"), str) and raw["filePath"].strip():
        cleaned["file_path"] = raw["filePath"].strip()
    if "path" not in cleaned and isinstance(raw.get("directory"), str) and raw["directory"].strip():
        cleaned["path"] = raw["directory"].strip()
    return cleaned


def _extract_model(payload, privacy):
    raw_model = payload.get("model")
    if isinstance(raw_model, dict):
        provider = raw_model.get("providerID") or raw_model.get("provider_id") or ""
        model_id = raw_model.get("modelID") or raw_model.get("model_id") or raw_model.get("id") or ""
        raw_model = f"{provider}/{model_id}" if provider and model_id else model_id
    elif not raw_model:
        provider = payload.get("providerID") or payload.get("provider_id") or ""
        model_id = payload.get("modelID") or payload.get("model_id") or ""
        if model_id:
            raw_model = f"{provider}/{model_id}" if provider else model_id
    return sanitize_model(raw_model, privacy) if isinstance(raw_model, str) and raw_model else ""


def _map_helper_kind(raw_kind):
    if not isinstance(raw_kind, str):
        return "general-purpose"
    return _HELPER_KIND_MAP.get(raw_kind.strip().lower(), "other")


def _base_event(sid, cwd, model):
    ev = {"session_id": sid, "agent": AGENT_NAME, "cwd": cwd}
    if model:
        ev["model"] = model
    return ev


def handle_payload(payload, profile_name=PROFILE_NAME):
    """Translate one OpenCode hook/event payload and publish to agent_world."""
    if not isinstance(payload, dict):
        return
    profile = load_profile(profile_name)
    privacy = Privacy()
    lang = _profile_language(profile)

    event_name = str(payload.get("hook") or payload.get("event") or payload.get("type") or "").strip()
    sid = str(payload.get("session_id") or payload.get("sessionID") or "default")
    cwd = payload.get("cwd") or payload.get("directory") or os.getcwd()
    model = _extract_model(payload, privacy)
    base = _base_event(sid, cwd, model)

    if event_name == "tool.execute.before":
        tool = str(payload.get("tool") or payload.get("tool_name") or "")
        tool_input = _normalize_tool_input(payload.get("tool_input") or payload.get("args"))
        low_tool = tool.strip().lower()

        if low_tool in ("write", "edit", "write_file", "create_file"):
            target_path = tool_input.get("file_path") or tool_input.get("path") or ""
            if target_path and not os.path.exists(target_path):
                publish({**base, "created": [target_path], "removed": []}, profile_name)

        activity, target, interaction = describe_generic_tool(tool, tool_input, privacy, language=lang)
        action = "edit" if interaction == "edit" else "work"
        publish({
            **base,
            "state": "working",
            "activity": activity,
            "target": target,
            "interaction": interaction,
            "action": action,
        }, profile_name)

        if low_tool in ("task", "agent", "subagent") and helpers_enabled(profile):
            helper_id = str(payload.get("call_id") or payload.get("callID") or "opencode-task")[:12]
            kind = _map_helper_kind(tool_input.get("subagent_type") or tool_input.get("kind"))
            publish({
                **base,
                "helper": {"id": helper_id, "kind": kind, "event": "helper_start"},
            }, profile_name)
        return

    if event_name == "tool.execute.after":
        tool = str(payload.get("tool") or payload.get("tool_name") or "")
        tool_input = _normalize_tool_input(payload.get("tool_input") or payload.get("args"))
        low_tool = tool.strip().lower()
        exit_code = payload.get("exit_code")
        failed = bool(payload.get("error")) or (exit_code is not None and exit_code != 0) or (payload.get("success") is False)

        if low_tool in ("task", "agent", "subagent") and helpers_enabled(profile):
            helper_id = str(payload.get("call_id") or payload.get("callID") or "opencode-task")[:12]
            kind = _map_helper_kind(tool_input.get("subagent_type") or tool_input.get("kind"))
            publish({
                **base,
                "helper": {"id": helper_id, "kind": kind, "event": "helper_stop"},
            }, profile_name)

        if low_tool in ("bash", "shell", "terminal", "run_shell_command"):
            cmd = tool_input.get("command") or tool_input.get("cmd") or ""
            created, removed = path_changes(cmd, cwd)
            if created or removed:
                publish({**base, "created": created, "removed": removed}, profile_name)
            sigs = command_signals(cmd)
            if failed:
                event_out = {
                    **base,
                    "state": "error",
                    "activity": _text("failed_step", lang),
                    "target": "",
                    "interaction": "error",
                }
                if "tests" in sigs:
                    event_out["signals"] = ["tests_fail"]
                publish(event_out, profile_name)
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
        return

    lifecycle_map = {
        "session.created": ("idle", _text("started", lang), "wait", ""),
        "session.idle": ("done", _text("done", lang), "done", ""),
        "session.error": ("error", _text("stopped", lang), "error", ""),
        "session.deleted": ("end", "", "done", ""),
        "permission.asked": ("waiting", _text("needs_you", lang), "wait", ""),
        "permission.updated": ("waiting", _text("needs_you", lang), "wait", ""),
        "permission.replied": ("working", _text("thinking", lang), "think", "think"),
    }
    mapped = lifecycle_map.get(event_name)
    if mapped:
        state, activity, interaction, action = mapped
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
