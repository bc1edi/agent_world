#!/usr/bin/env python3
"""Native hook adapter for Gemini CLI using agent_world Protocol v2.

Gemini CLI requires hooks to output ONLY valid JSON on stdout. `main()` always
writes `{}` once in a `finally` block and never writes anything else to stdout.
"""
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


def _extract_tool_name(event):
    for key in ("tool_name", "tool"):
        value = event.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""


def _extract_tool_input(event):
    raw = None
    for key in ("tool_input", "args", "parameters", "input"):
        value = event.get(key)
        if value is not None:
            raw = value
            break
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    if not isinstance(raw, dict):
        return {}
    normalized = dict(raw)
    cwd = event.get("cwd")
    if "dir_path" in normalized and "path" not in normalized and isinstance(normalized["dir_path"], str):
        normalized["path"] = normalized["dir_path"]
    for key in ("file_path", "path", "target_file", "filename", "file", "dir_path"):
        val = normalized.get(key)
        if isinstance(val, str) and val.strip():
            normalized[key] = _resolve_target(val, cwd)
    return normalized


def _extract_command(tool_input):
    for key in ("command", "cmd", "script", "code"):
        value = tool_input.get(key)
        if isinstance(value, str) and value.strip():
            return value
    return ""


def _is_shell_tool(tool_name):
    return tool_name == "run_shell_command" or classify_tool_interaction(tool_name) == "shell"


def _is_tool_failure(event):
    if event.get("error") or event.get("is_error"):
        return True
    response = event.get("tool_response") or event.get("response")
    if isinstance(response, dict):
        if response.get("error") or response.get("isError"):
            return True
        for code_key in ("returnCode", "exitCode", "exit_code"):
            code = response.get(code_key)
            if isinstance(code, int) and code != 0:
                return True
    return False


def _extract_model(event):
    model = event.get("model") or os.environ.get("GEMINI_MODEL", "")
    return model if isinstance(model, str) else ""


def file_changes(event, tool_name=None, tool_input=None):
    hook = event.get("hook_event_name", "")
    tool_name = tool_name if tool_name is not None else _extract_tool_name(event)
    tool_input = tool_input if tool_input is not None else _extract_tool_input(event)
    cwd = event.get("cwd")
    if hook == "BeforeTool" and tool_name == "write_file":
        raw_target = tool_input.get("file_path") or tool_input.get("path") or ""
        target = _resolve_target(raw_target, cwd)
        return ([target], []) if target and not os.path.exists(target) else ([], [])
    if hook == "AfterTool" and _is_shell_tool(tool_name):
        return path_changes(_extract_command(tool_input), cwd)
    return [], []


def describe(event, privacy):
    """Return (state, activity, target, interaction) for a Gemini CLI hook event, or None."""
    hook = event.get("hook_event_name", "")
    if hook == "SessionStart":
        return "idle", text("started"), "", "wait"
    if hook == "BeforeAgent":
        return "working", text("thinking"), "", "think"
    if hook == "BeforeTool":
        tool_name = _extract_tool_name(event)
        tool_input = _extract_tool_input(event)
        activity, target, interaction = describe_generic_tool(
            tool_name, tool_input, privacy, language=_profile_language()
        )
        return "working", activity, target, interaction
    if hook == "AfterAgent":
        return "done", text("done"), "", "done"
    if hook == "Notification":
        if event.get("notification_type") == "idle_prompt":
            return "done", text("next_message"), "", "done"
        return "waiting", text("needs_you"), "", "wait"
    if hook == "PreCompress":
        return "working", text("compacting"), "", "think"
    if hook == "SessionEnd":
        return "end", "", "", "done"
    return None


def handle_event(event, profile_name=None):
    """Translate a Gemini CLI hook payload and publish Protocol v2 messages."""
    if not isinstance(event, dict):
        return
    profile = profile_name or _default_profile_name()
    privacy = Privacy()
    session_id = event.get("session_id") or "default"
    cwd = event.get("cwd")
    model = _extract_model(event)
    base = {"session_id": session_id, "cwd": cwd, "agent": "gemini", "model": model}

    tool_name = _extract_tool_name(event)
    tool_input = _extract_tool_input(event)

    created, removed = file_changes(event, tool_name=tool_name, tool_input=tool_input)
    if created or removed:
        publish({**base, "created": created, "removed": removed}, profile)

    hook = event.get("hook_event_name", "")
    if hook == "AfterTool":
        signals = command_signals(_extract_command(tool_input)) if _is_shell_tool(tool_name) else []
        if _is_tool_failure(event):
            message = {
                **base,
                "state": "error",
                "activity": text("failed_step"),
                "target": "",
                "interaction": "error",
            }
            if "tests" in signals:
                message["signals"] = ["tests_fail"]
            publish(message, profile)
            return
        success = [{"commit": "commit", "push": "push", "tests": "tests_ok"}[name] for name in signals]
        if success:
            publish({**base, "signals": success}, profile)
        return

    description = describe(event, privacy)
    if description is None:
        return
    state, activity, target, interaction = description
    publish(
        {
            **base,
            "state": state,
            "activity": activity,
            "target": target,
            "interaction": interaction,
        },
        profile,
    )


def main():
    try:
        if not hooks_active():
            return
        raw = sys.stdin.read()
        if raw.strip():
            event = json.loads(raw)
            handle_event(event, PROFILE_NAME)
    except Exception:
        pass
    finally:
        try:
            sys.stdout.write("{}\n")
            sys.stdout.flush()
        except Exception:
            pass


if __name__ == "__main__":
    main()
