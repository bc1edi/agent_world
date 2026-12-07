#!/usr/bin/env python3
"""Backwards-compatible Claude Code hook wrapper delegating to adapters/claude.py."""
import os
import sys
from pathlib import Path

if __name__ == "__main__":
    _disable = os.environ.get("AGENT_WORLD_DISABLE_FILE") or os.path.expanduser("~/.config/agent-world/hooks.disabled")
    if os.environ.get("AGENT_WORLD_DISABLED", "").strip().lower() in ("1", "true", "yes", "off") or os.path.exists(_disable):
        sys.exit(0)

_ROOT = str(Path(__file__).resolve().parent.parent)
_HOOKS_DIR = str(Path(__file__).resolve().parent)
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
if _HOOKS_DIR not in sys.path:
    sys.path.insert(0, _HOOKS_DIR)

from adapters.claude import (  # noqa: E402
    EDIT_TOOLS,
    IGNORED_HELPER_TOOLS,
    KNOWN_HELPER_KINDS,
    PROFILE_NAME,
    TEXTS,
    action_for,
    command_signals,
    describe,
    describe_helper,
    describe_tool,
    describe_tool_v2,
    describe_v2,
    file_changes,
    handle_event,
    helper_kind,
    main,
    path_changes,
    text,
    tool_class,
)
from world_common import (  # noqa: E402, F401
    Privacy,
    describe_file_target,
    helpers_enabled,
    load_profile,
    publish,
)

__all__ = [
    "EDIT_TOOLS",
    "IGNORED_HELPER_TOOLS",
    "KNOWN_HELPER_KINDS",
    "PROFILE_NAME",
    "Privacy",
    "TEXTS",
    "action_for",
    "command_signals",
    "describe",
    "describe_file_target",
    "describe_helper",
    "describe_tool",
    "describe_tool_v2",
    "describe_v2",
    "file_changes",
    "handle_event",
    "helper_kind",
    "helpers_enabled",
    "load_profile",
    "main",
    "path_changes",
    "publish",
    "text",
    "tool_class",
]

if __name__ == "__main__":
    main()
