#!/usr/bin/env python3
"""Native hook and notify adapter for Codex CLI using agent_world Protocol v2.

Supports both:
1. Modern lifecycle hooks (~/.codex/hooks.json) reading JSON from stdin.
2. Legacy `notify = ["python3", ".../codex.py"]` reading JSON from sys.argv[-1].
"""
import json
import os
import re
import shlex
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
SHELL_TOOLS = {"shell", "exec_command", "bash", "local_shell", "container.exec", "run_shell_command"}
WRITE_TOOLS = {"write_file", "write", "create_file"}
_PATCH_ADD_RE = re.compile(r"^\*\*\*\s+Add File:\s+(.+?)\s*$", re.MULTILINE)
_PATCH_UPDATE_RE = re.compile(r"^\*\*\*\s+Update File:\s+(.+?)\s*$", re.MULTILINE)
_PATCH_DELETE_RE = re.compile(r"^\*\*\*\s+Delete File:\s+(.+?)\s*$", re.MULTILINE)

TEXTS = {
    "it": {
        "started": "sessione avviata",
        "thinking": "sta pensando…",
        "failed_step": "un passaggio non è riuscito",
        "next_message": "aspetta il tuo prossimo messaggio",
        "needs_you": "ha bisogno di te",
        "compacting": "riordina la memoria",
        "done": "fatto, tocca a te",
    },
    "en": {
        "started": "session started",
        "thinking": "thinking…",
        "failed_step": "a step failed",
        "next_message": "waiting for your next message",
        "needs_you": "needs you",
        "compacting": "tidying up memory",
        "done": "done, your turn",
    },
}


def _profile_language():
    try:
        return load_profile(PROFILE_NAME).get("language", "en")
    except Exception:
        return "en"


def text(key):
    table = TEXTS.get(_profile_language(), TEXTS["en"])
    return table.get(key, key)


def _resolve_target(target, cwd):
    if not isinstance(target, str) or not target.strip():
        return ""
    path = os.path.expanduser(target.strip())
    if not os.path.isabs(path) and cwd:
        path = os.path.normpath(os.path.join(cwd, path))
    return path


def _extract_session_id(event):
    for key in ("session_id", "session-id", "thread_id", "thread-id"):
        value = event.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return "default"


def _extract_model(event):
    model = (
        event.get("model")
        or os.environ.get("CODEX_MODEL")
        or os.environ.get("OPENAI_MODEL")
        or ""
    )
    return model if isinstance(model, str) else ""


def _extract_tool_name(event):
    for key in ("tool_name", "tool", "name"):
        value = event.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _command_to_str(value):
    if isinstance(value, str):
        return value
    if isinstance(value, list) and value:
        parts = [str(item) for item in value if item is not None]
        if len(parts) >= 3 and os.path.basename(parts[0]) in ("bash", "sh", "zsh") and parts[1] in ("-c", "-lc"):
            return parts[2]
        return shlex.join(parts)
    return ""


def _patch_paths(patch_text, cwd):
    if not isinstance(patch_text, str) or not patch_text:
        return [], [], []
    added = [_resolve_target(m.group(1), cwd) for m in _PATCH_ADD_RE.finditer(patch_text)]
    updated = [_resolve_target(m.group(1), cwd) for m in _PATCH_UPDATE_RE.finditer(patch_text)]
    deleted = [_resolve_target(m.group(1), cwd) for m in _PATCH_DELETE_RE.finditer(patch_text)]
    return [p for p in added if p], [p for p in updated if p], [p for p in deleted if p]


def _extract_tool_input(event):
    raw = None
    for key in ("tool_input", "input", "arguments", "args", "parameters"):
        value = event.get(key)
        if value is not None:
            raw = value
            break
    if isinstance(raw, str):
        stripped = raw.strip()
        if stripped.startswith("{"):
            try:
                raw = json.loads(stripped)
            except ValueError:
                raw = {"patch": raw}
        else:
            raw = {"patch": raw}
    if not isinstance(raw, dict):
        return {}
    normalized = dict(raw)
    cwd = event.get("cwd")
    for cmd_key in ("command", "cmd"):
        if cmd_key in normalized and isinstance(normalized[cmd_key], list):
            normalized[cmd_key] = _command_to_str(normalized[cmd_key])
    for path_key in ("file_path", "path", "target_file", "filename", "file", "workdir"):
        val = normalized.get(path_key)
        if isinstance(val, str) and val.strip():
            normalized[path_key] = _resolve_target(val, cwd)
    patch_text = normalized.get("patch") or normalized.get("diff") or normalized.get("input") or ""
    if isinstance(patch_text, str) and "*** " in patch_text and not any(
        normalized.get(k) for k in ("file_path", "path", "target_file", "filename", "file")
    ):
        added, updated, deleted = _patch_paths(patch_text, cwd)
        first_target = next(iter(updated or added or deleted), "")
        if first_target:
            normalized["path"] = first_target
    return normalized


def _extract_command(tool_input):
    for key in ("command", "cmd", "script", "code"):
        cmd = _command_to_str(tool_input.get(key))
        if cmd.strip():
            return cmd
    return ""


def _is_shell_tool(tool_name):
    return (tool_name or "").strip().lower() in SHELL_TOOLS or classify_tool_interaction(tool_name) == "shell"


def _is_patch_tool(tool_name):
    return (tool_name or "").strip().lower() in ("apply_patch", "patch")


def file_changes(event, tool_name=None, tool_input=None):
    hook = event.get("hook_event_name") or event.get("event") or ""
    tool_name = tool_name if tool_name is not None else _extract_tool_name(event)
    tool_input = tool_input if tool_input is not None else _extract_tool_input(event)
    cwd = event.get("cwd") or tool_input.get("workdir")
    low = (tool_name or "").strip().lower()

    if _is_patch_tool(tool_name):
        patch_text = tool_input.get("patch") or tool_input.get("diff") or tool_input.get("input") or ""
        added, _, deleted = _patch_paths(patch_text, cwd)
        if hook == "PreToolUse":
            return ([p for p in dict.fromkeys(added) if not os.path.exists(p)], [])
        if hook == "PostToolUse":
            return (
                [p for p in dict.fromkeys(added) if os.path.exists(p)],
                [p for p in dict.fromkeys(deleted) if not os.path.exists(p)],
            )
        return [], []

    if hook == "PreToolUse" and low in WRITE_TOOLS:
        raw_target = tool_input.get("file_path") or tool_input.get("path") or ""
        target = _resolve_target(raw_target, cwd)
        return ([target], []) if target and not os.path.exists(target) else ([], [])

    if hook in ("PostToolUse", "PostToolUseFailure") and _is_shell_tool(tool_name):
        return path_changes(_extract_command(tool_input), cwd)

    return [], []


def describe(event, privacy):
    """Return (state, activity, target, interaction) for a Codex CLI event, or None."""
    hook = event.get("hook_event_name") or event.get("event") or ""
    legacy_type = event.get("type", "")

    if not hook and legacy_type == "agent-turn-complete":
        return "done", text("done"), "", "done"
    if hook == "SessionStart":
        return "idle", text("started"), "", "wait"
    if hook == "UserPromptSubmit":
        return "working", text("thinking"), "", "think"
    if hook == "PreToolUse":
        tool_name = _extract_tool_name(event)
        tool_input = _extract_tool_input(event)
        activity, target, interaction = describe_generic_tool(
            tool_name, tool_input, privacy, language=_profile_language()
        )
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
    if hook == "SessionEnd":
        return "end", "", "", "done"
    return None


def handle_event(event, profile_name=None):
    """Translate a Codex CLI hook or notify payload and publish Protocol v2 messages."""
    if not isinstance(event, dict):
        return
    profile = profile_name or _default_profile_name()
    privacy = Privacy()
    session_id = _extract_session_id(event)
    cwd = event.get("cwd")
    model = _extract_model(event)
    base = {"session_id": session_id, "cwd": cwd, "agent": "codex", "model": model}

    tool_name = _extract_tool_name(event)
    tool_input = _extract_tool_input(event)

    created, removed = file_changes(event, tool_name=tool_name, tool_input=tool_input)
    if created or removed:
        publish({**base, "created": created, "removed": removed}, profile)

    hook = event.get("hook_event_name") or event.get("event") or ""
    signals = command_signals(_extract_command(tool_input)) if _is_shell_tool(tool_name) else []
    if hook == "PostToolUse":
        success = [{"commit": "commit", "push": "push", "tests": "tests_ok"}[name] for name in signals]
        if success:
            publish({**base, "signals": success}, profile)
        return

    description = describe(event, privacy)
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
    if hook == "PostToolUseFailure" and "tests" in signals:
        message["signals"] = ["tests_fail"]
    publish(message, profile)


def read_payload(argv=None, stream=None):
    """Read Codex JSON payload from argv[-1] (legacy notify) or stdin (lifecycle hooks)."""
    argv = sys.argv if argv is None else argv
    stream = sys.stdin if stream is None else stream
    if len(argv) > 1 and isinstance(argv[-1], str) and argv[-1].strip():
        try:
            payload = json.loads(argv[-1])
            if isinstance(payload, dict):
                return payload
        except ValueError:
            pass
    raw = stream.read()
    if raw and raw.strip():
        payload = json.loads(raw)
        if isinstance(payload, dict):
            return payload
    return None


def main():
    try:
        if not hooks_active():
            return
        event = read_payload()
        if event is not None:
            handle_event(event, PROFILE_NAME)
    except Exception:
        pass


if __name__ == "__main__":
    main()
