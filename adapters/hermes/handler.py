#!/usr/bin/env python3
"""Hermes Gateway hook handler (~/.hermes/hooks/agent-world/handler.py).

Supports both in-process Hermes Gateway Python hook calls (`handle(event_type, context)`)
and stdin JSON invocation. Never reads or forwards message content or prompts.
"""
import json
import os
import sys
from pathlib import Path

_REPO_ENV = os.environ.get("AGENT_WORLD_REPO")
_HOOKS_DIR = (
    Path(_REPO_ENV) / "hooks"
    if _REPO_ENV
    else Path(__file__).resolve().parent.parent.parent / "hooks"
)
if str(_HOOKS_DIR) not in sys.path:
    sys.path.insert(0, str(_HOOKS_DIR))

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
        "failed_step": "un passaggio non è riuscito",
    },
    "en": {
        "started": "session started",
        "thinking": "thinking…",
        "done": "done, your turn",
        "failed_step": "a step failed",
    },
}

_DELEGATE_TOOLS = {"delegate_task", "subagent", "agent", "task"}
_SHELL_TOOLS = {"terminal", "bash", "shell", "exec", "execute_code"}
_CREATE_TOOLS = {"write_file", "write", "create_file", "patch"}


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
    if "file_path" not in cleaned:
        for alt in ("filePath", "target"):
            val = raw.get(alt)
            if isinstance(val, str) and val.strip():
                cleaned["file_path"] = val.strip()
                break
    return cleaned


def _extract_model(ctx, privacy):
    raw = ctx.get("model")
    if isinstance(raw, dict):
        raw = raw.get("id") or raw.get("name") or ""
    return sanitize_model(raw, privacy) if isinstance(raw, str) and raw else ""


def handle_gateway_event(event_type, context=None, profile_name=PROFILE_NAME):
    """Translate one Hermes Gateway hook event into Protocol v2 without forwarding message text."""
    try:
        ctx = context if isinstance(context, dict) else {}
        ev_name = str(event_type or ctx.get("event") or "").strip()
        if not ev_name:
            return

        profile = load_profile(profile_name)
        privacy = Privacy()
        lang = _profile_language(profile)

        sid = str(ctx.get("session_id") or ctx.get("sessionId") or ctx.get("chat_id") or "gateway")
        cwd = ctx.get("cwd") or ctx.get("workspace") or os.getcwd()
        model = _extract_model(ctx, privacy)
        base = {"session_id": sid, "agent": AGENT_NAME, "cwd": cwd}
        if model:
            base["model"] = model

        if ev_name in ("gateway:startup", "session:start", "command:new"):
            publish({
                **base,
                "state": "idle",
                "activity": _text("started", lang),
                "target": "",
                "interaction": "wait",
            }, profile_name)
            return

        if ev_name == "message:received":
            # Never inspect message text/body/prompt; only signal thinking state.
            publish({
                **base,
                "state": "working",
                "activity": _text("thinking", lang),
                "target": "",
                "interaction": "think",
                "action": "think",
            }, profile_name)
            return

        if ev_name == "tool:before":
            tool = str(ctx.get("tool") or ctx.get("tool_name") or "")
            tool_input = _normalize_tool_input(ctx.get("tool_input") or ctx.get("args") or ctx.get("arguments"))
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
                helper_id = str(ctx.get("task_id") or ctx.get("call_id") or "hermes-task")[:12]
                publish({
                    **base,
                    "helper": {"id": helper_id, "kind": "general-purpose", "event": "helper_start"},
                }, profile_name)
            return

        if ev_name == "tool:after":
            tool = str(ctx.get("tool") or ctx.get("tool_name") or "")
            tool_input = _normalize_tool_input(ctx.get("tool_input") or ctx.get("args") or ctx.get("arguments"))
            low_tool = tool.strip().lower()
            exit_code = ctx.get("exit_code")
            failed = bool(ctx.get("error")) or (exit_code is not None and exit_code != 0) or (ctx.get("success") is False)

            if low_tool in _DELEGATE_TOOLS and helpers_enabled(profile):
                helper_id = str(ctx.get("task_id") or ctx.get("call_id") or "hermes-task")[:12]
                publish({
                    **base,
                    "helper": {"id": helper_id, "kind": "general-purpose", "event": "helper_stop"},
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
    except Exception:
        pass


async def handle(event_type, context=None):
    """Async Hermes Gateway hook entry point."""
    handle_gateway_event(event_type, context)


on_event = handle


def main():
    try:
        raw = sys.stdin.read()
        if not raw.strip():
            return
        payload = json.loads(raw)
        if isinstance(payload, dict):
            ev_type = payload.get("event") or payload.get("type") or ""
            handle_gateway_event(ev_type, payload)
    except Exception:
        pass


if __name__ == "__main__":
    main()
