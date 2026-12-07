#!/usr/bin/env python3
"""Attiva o disattiva rapidamente tutti gli hook di agent_world (on / off / toggle / status)."""
import argparse
import os
import sys
from pathlib import Path

DISABLE_FILE = Path(
    os.environ.get("AGENT_WORLD_DISABLE_FILE")
    or (Path.home() / ".config" / "agent-world" / "hooks.disabled")
)


def is_enabled():
    if os.environ.get("AGENT_WORLD_DISABLED", "").strip().lower() in ("1", "true", "yes", "off"):
        return False
    return not DISABLE_FILE.exists()


def set_enabled(enabled):
    if enabled:
        try:
            DISABLE_FILE.unlink()
        except FileNotFoundError:
            pass
    else:
        DISABLE_FILE.parent.mkdir(parents=True, exist_ok=True)
        DISABLE_FILE.write_text("disabled\n", encoding="utf-8")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="aw-hook",
        description="Attiva o disattiva gli hook di agent_world verso il Raspberry Pi.",
    )
    parser.add_argument(
        "action",
        nargs="?",
        default="status",
        choices=("on", "off", "toggle", "status"),
        help="on | off | toggle | status (default: status)",
    )
    args = parser.parse_args(argv)

    if args.action == "on":
        set_enabled(True)
    elif args.action == "off":
        set_enabled(False)
    elif args.action == "toggle":
        set_enabled(not is_enabled())

    state = "ON" if is_enabled() else "OFF"
    print(f"agent-world hooks: {state}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
