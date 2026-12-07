#!/usr/bin/env python3
"""Native hook adapter for Claude Code using agent_world Protocol v2."""
import json
import os
import sys
from pathlib import Path

_ROOT = Path(__file__).resolve().parent.parent
_HOOKS_DIR = str(_ROOT / "hooks")
if _HOOKS_DIR not in sys.path:
    sys.path.insert(0, _HOOKS_DIR)

from world_common import (  # noqa: E402
    PROFILES_DIR,
    Privacy,
    classify_tool_interaction,
    command_signals,
    describe_generic_tool,
    helpers_enabled,
    hooks_active,
    load_profile,
    path_changes,
    publish,
)


def _default_profile_name():
    env_profile = os.environ.get("AGENT_WORLD_PROFILE")
    if env_profile:
        return env_profile
    return "multi" if (PROFILES_DIR / "multi.json").is_file() else "claude"


PROFILE_NAME = _default_profile_name()
KNOWN_HELPER_KINDS = {"general-purpose", "Explore", "Plan"}
IGNORED_HELPER_TOOLS = {"SubagentHandback"}
EDIT_TOOLS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}

TEXTS = {
    "it": {
        "REPL": "esegue uno script",
        "started": "sessione avviata",
        "thinking": "sta pensando…",
        "failed_step": "un passaggio non è riuscito",
        "next_message": "aspetta il tuo prossimo messaggio",
        "needs_you": "ha bisogno di te",
        "compacting": "riordina la memoria",
        "done": "fatto, tocca a te",
        "stopped": "si è fermato per un errore",
    },
    "en": {
        "REPL": "runs a script",
        "started": "session started",
        "thinking": "thinking…",
        "failed_step": "a step failed",
        "next_message": "waiting for your next message",
        "needs_you": "needs you",
        "compacting": "tidying up memory",
        "done": "done, your turn",
        "stopped": "stopped by an error",
    },
}


def _profile_language():
    try:
        return load_profile(PROFILE_NAME).get("language", "en")
    except Exception:
        return "en"


def text(key, fallback=None):
    table = TEXTS.get(_profile_language(), TEXTS["en"])
    if key in table:
        return table[key]
    if fallback and fallback in table:
        return table[fallback]
    return key


def _resolve_target(target, cwd):
    if not isinstance(target, str) or not target.strip():
        return ""
    path = os.path.expanduser(target.strip())
    if not os.path.isabs(path) and cwd:
        path = os.path.normpath(os.path.join(cwd, path))
    return path


def _normalize_tool_input(tool_input, cwd=None):
    if not isinstance(tool_input, dict):
        return {}
    normalized = dict(tool_input)
    for key in ("file_path", "notebook_path", "path"):
        val = normalized.get(key)
        if isinstance(val, str) and val.strip():
            normalized[key] = _resolve_target(val, cwd)
    return normalized


def describe_tool_v2(tool_name, tool_input, privacy, cwd=None):
    """Return (activity, target, interaction) for a Claude Code tool call."""
    language = _profile_language()
    normalized = _normalize_tool_input(tool_input, cwd)
    activity, target, interaction = describe_generic_tool(tool_name, normalized, privacy, language=language)
    if (tool_name or "").strip().upper() == "REPL":
        activity = text("REPL")
        interaction = "shell"
    return activity, target, interaction


def describe_tool(tool_name, tool_input, privacy):
    """Return (activity, target) for backwards compatibility with world_notify."""
    activity, target, _ = describe_tool_v2(tool_name, tool_input, privacy)
    return activity, target


def describe_v2(event, privacy):
    """Return (state, activity, target, interaction) for a Claude Code hook event, or None."""
    hook = event.get("hook_event_name", "")
    tool_name = event.get("tool_name", "")
    cwd = event.get("cwd")
    if hook == "SessionStart":
        return "idle", text("started"), "", "wait"
    if hook == "UserPromptSubmit":
        return "working", text("thinking"), "", "think"
    if hook == "PreToolUse":
        activity, target, interaction = describe_tool_v2(tool_name, event.get("tool_input") or {}, privacy, cwd=cwd)
        return "working", activity, target, interaction
    if hook == "PostToolUseFailure":
        return "error", text("failed_step"), "", "error"
    if hook in ("PermissionRequest", "Notification"):
        if event.get("notification_type") == "idle_prompt":
            return "done", text("next_message"), "", "done"
        return "waiting", text("needs_you"), "", "wait"
    if hook == "PreCompact":
        return "working", text("compacting"), "", "think"
    if hook == "Stop":
        return "done", text("done"), "", "done"
    if hook == "StopFailure":
        return "error", text("stopped"), "", "error"
    if hook == "SessionEnd":
        return "end", "", "", "done"
    return None


def describe(event, privacy):
    """Return (state, activity, target) for backwards compatibility with world_notify."""
    result = describe_v2(event, privacy)
    return result[:3] if result else None


def file_changes(event):
    hook = event.get("hook_event_name", "")
    tool_name = event.get("tool_name", "")
    tool_input = event.get("tool_input") or {}
    cwd = event.get("cwd")
    if hook == "PreToolUse" and tool_name in ("Write", "NotebookEdit"):
        raw_target = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
        target = _resolve_target(raw_target, cwd)
        return ([target], []) if target and not os.path.exists(target) else ([], [])
    if hook in ("PostToolUse", "PostToolUseFailure") and tool_name == "Bash":
        return path_changes(tool_input.get("command", ""), cwd)
    return [], []


def action_for(event):
    """Protagonist pose: think, edit, or work; empty when the event does not change work pose."""
    hook = event.get("hook_event_name", "")
    if hook in ("UserPromptSubmit", "PreCompact"):
        return "think"
    if hook == "PreToolUse":
        tool_name = event.get("tool_name", "")
        if tool_name in EDIT_TOOLS or classify_tool_interaction(tool_name) == "edit":
            return "edit"
        return "work"
    return ""


def helper_kind(event):
    """Helper creature type without exposing custom task text."""
    agent_type = event.get("agent_type")
    return agent_type if agent_type in KNOWN_HELPER_KINDS else "other"


def tool_class(tool_name):
    interaction = classify_tool_interaction(tool_name)
    if interaction == "web":
        return "web"
    if interaction in ("read", "edit", "search"):
        return "files"
    if interaction == "shell":
        return "shell"
    return "other"


def describe_helper(event, privacy):
    """Neutral event dict for a subagent helper, or None if it should not be emitted."""
    hook = event.get("hook_event_name", "")
    agent_id = event.get("agent_id")
    helper = {"id": str(agent_id or "helper"), "kind": helper_kind(event)}
    if hook == "SubagentStart":
        helper["event"] = "helper_start"
        return {"state": "working", "activity": "", "target": "", "helper": helper}
    if hook == "SubagentStop":
        helper["event"] = "helper_stop"
        return {"state": "done", "activity": "", "target": "", "helper": helper}
    if hook == "PreToolUse" and event.get("tool_name") not in IGNORED_HELPER_TOOLS:
        _, target, _ = describe_tool_v2(
            event.get("tool_name", ""),
            event.get("tool_input") or {},
            privacy,
            cwd=event.get("cwd"),
        )
        helper["event"] = "helper_activity"
        helper["tool_class"] = tool_class(event.get("tool_name", ""))
        return {"state": "working", "activity": "", "target": target, "helper": helper}
    return None


def _extract_model(event):
    model = event.get("model") or os.environ.get("ANTHROPIC_MODEL", "")
    return model if isinstance(model, str) else ""


def handle_event(event, profile_name=None):
    """Translate a Claude Code hook dict and publish Protocol v2 messages."""
    if not isinstance(event, dict):
        return
    profile = profile_name or _default_profile_name()
    privacy = Privacy()
    session_id = event.get("session_id") or "default"
    cwd = event.get("cwd")
    model = _extract_model(event)
    base = {"session_id": session_id, "cwd": cwd, "agent": "claude", "model": model}

    created, removed = file_changes(event)
    if created or removed:
        publish({**base, "created": created, "removed": removed}, profile)

    hook = event.get("hook_event_name", "")
    is_helper_event = bool(event.get("agent_id")) or hook.startswith("Subagent")
    if is_helper_event and helpers_enabled(load_profile(profile)):
        helper_event = describe_helper(event, privacy)
        if helper_event:
            publish({**base, **helper_event}, profile)
        return

    tool_input = event.get("tool_input") or {}
    signals = command_signals(tool_input.get("command", "")) if event.get("tool_name") == "Bash" else []
    if hook == "PostToolUse":
        success = [{"commit": "commit", "push": "push", "tests": "tests_ok"}[name] for name in signals]
        if success:
            publish({**base, "signals": success}, profile)
        return

    description = describe_v2(event, privacy)
    if description is None:
        return
    state, activity, target, interaction = description
    message = {
        **base,
        "state": state,
        "activity": activity,
        "target": target,
        "interaction": interaction,
    }
    action = action_for(event)
    if action:
        message["action"] = action
    if hook == "PostToolUseFailure" and "tests" in signals:
        message["signals"] = ["tests_fail"]
    publish(message, profile)


def main():
    try:
        if not hooks_active():
            return
        event = json.load(sys.stdin)
        handle_event(event, PROFILE_NAME)
    except Exception:
        pass


if __name__ == "__main__":
    main()
