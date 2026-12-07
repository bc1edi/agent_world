#!/usr/bin/env python3
"""Universal HTTP + stdin JSON event bridge for agent_world.

Allows any agent, IDE plugin, n8n workflow, or shell script to emit events via:
  - HTTP: POST http://127.0.0.1:9998/event  (and GET /health)
  - Stdin: echo '{"agent":"custom","model":"my-llm","state":"working","activity":"..."}' | python3 adapters/universal_bridge.py --stdin
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
from world_common import (  # noqa: E402
    KNOWN_INTERACTIONS,
    Privacy,
    describe_generic_tool,
    publish,
    sanitize_agent,
    sanitize_model,
)

_VALID_STATES = frozenset({"idle", "working", "waiting", "done", "error", "end"})
_SAFE_TOOL_KEYS = (
    "file_path",
    "notebook_path",
    "path",
    "TargetFile",
    "AbsolutePath",
    "target_file",
    "filename",
    "file",
    "command",
    "cmd",
)
_MAX_BODY_BYTES = 1024 * 1024


def _clean_text(value, max_len=80, privacy=None):
    if not isinstance(value, str):
        return ""
    cleaned = " ".join(value.strip().splitlines())[:max_len]
    if not cleaned:
        return ""
    privacy = privacy or Privacy()
    if privacy.looks_like_token(cleaned):
        return "working"
    return cleaned


def _safe_tool_input_dict(raw_input):
    if not isinstance(raw_input, dict):
        return {}
    out = {}
    for key in _SAFE_TOOL_KEYS:
        val = raw_input.get(key)
        if isinstance(val, str) and val.strip():
            out[key] = val.strip()
    return out


def normalize_event(raw_event, privacy=None):
    """Sanitize and normalize an external JSON event into a world_common neutral event."""
    if not isinstance(raw_event, dict):
        raise ValueError("Event payload must be a JSON object")

    privacy = privacy or Privacy()
    agent = sanitize_agent(raw_event.get("agent") or "custom")
    model = sanitize_model(raw_event.get("model") or "", privacy)
    session_id = _clean_text(str(raw_event.get("session_id") or raw_event.get("sid") or "bridge"), max_len=32, privacy=privacy) or "bridge"
    cwd = str(raw_event.get("cwd") or os.getcwd())

    event = {
        "session_id": session_id,
        "agent": agent,
        "cwd": cwd,
    }
    if model:
        event["model"] = model

    # Directory change batch (created/removed)
    if "created" in raw_event or "removed" in raw_event:
        created = [str(p) for p in raw_event.get("created", []) if isinstance(p, str)]
        removed = [str(p) for p in raw_event.get("removed", []) if isinstance(p, str)]
        event["created"] = created
        event["removed"] = removed
        return event

    # Helper lifecycle event
    helper = raw_event.get("helper")
    if isinstance(helper, dict) and helper.get("event") and helper.get("id") and helper.get("kind"):
        event["helper"] = {
            "event": _clean_text(str(helper["event"]), max_len=24, privacy=privacy),
            "id": _clean_text(str(helper["id"]), max_len=16, privacy=privacy),
            "kind": _clean_text(str(helper["kind"]), max_len=24, privacy=privacy),
            "tool_class": _clean_text(str(helper.get("tool_class", "")), max_len=24, privacy=privacy),
        }
        return event

    # Signals
    raw_signals = raw_event.get("signals")
    if isinstance(raw_signals, list):
        signals = [
            _clean_text(s, max_len=16, privacy=privacy)
            for s in raw_signals
            if isinstance(s, str) and s.strip()
        ]
        if signals:
            event["signals"] = signals[:4]

    raw_state = raw_event.get("state")
    if raw_state is None and "signals" in event:
        return event

    state = str(raw_state).strip().lower() if isinstance(raw_state, str) else "working"
    if state not in _VALID_STATES:
        state = "working"
    event["state"] = state

    target = raw_event.get("target")
    target_str = target.strip() if isinstance(target, str) else ""

    interaction = raw_event.get("interaction")
    interaction_str = interaction.strip().lower() if isinstance(interaction, str) else ""
    if interaction_str not in KNOWN_INTERACTIONS:
        interaction_str = ""

    activity = _clean_text(raw_event.get("activity") or "", max_len=80, privacy=privacy)
    tool_name = raw_event.get("tool_name")
    if isinstance(tool_name, str) and tool_name.strip() and (not activity or not interaction_str):
        safe_input = _safe_tool_input_dict(raw_event.get("tool_input"))
        tool_activity, tool_target, tool_interaction = describe_generic_tool(
            tool_name.strip(), safe_input, privacy
        )
        if not activity:
            activity = tool_activity
        if not target_str and tool_target:
            target_str = tool_target
        if not interaction_str:
            interaction_str = tool_interaction

    if not activity:
        if state == "end":
            activity = ""
        elif state == "done":
            activity = "done"
        elif state == "error":
            activity = "error"
        elif state == "waiting":
            activity = "waiting"
        elif state == "idle":
            activity = "idle"
        else:
            activity = "working"

    event["activity"] = activity
    if target_str:
        event["target"] = target_str
    if interaction_str:
        event["interaction"] = interaction_str

    action = raw_event.get("action")
    if isinstance(action, str) and action.strip() in ("edit", "think", "work"):
        event["action"] = action.strip()

    return event


def process_event(raw_event, profile_name=None, privacy=None):
    """Normalize and publish one event via world_common.publish."""
    event = normalize_event(raw_event, privacy=privacy)
    publish(event, profile_name=profile_name)
    return event


class BridgeServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, RequestHandlerClass, profile=None, verbose=False):
        self.profile = profile
        self.verbose = verbose
        self.privacy = Privacy()
        super().__init__(server_address, RequestHandlerClass)


class BridgeHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        if getattr(self.server, "verbose", False):
            super().log_message(format, *args)

    def _send_json(self, status, payload):
        body = (json.dumps(payload, ensure_ascii=False) + "\n").encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(body)
        self.wfile.flush()
        self.close_connection = True

    def do_GET(self):
        path = self.path.split("?", 1)[0]
        if path == "/health":
            host, port = self.server.server_address
            self._send_json(200, {"ok": True, "service": "agent_world_bridge", "listen": f"{host}:{port}"})
            return
        self._send_json(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        path = self.path.split("?", 1)[0]
        if path != "/event":
            self._send_json(404, {"ok": False, "error": "not found"})
            return

        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            self._send_json(400, {"ok": False, "error": "invalid content-length"})
            return

        if length <= 0:
            self._send_json(400, {"ok": False, "error": "empty body"})
            return
        if length > _MAX_BODY_BYTES:
            self._send_json(413, {"ok": False, "error": "payload too large"})
            return

        raw_bytes = self.rfile.read(length)
        try:
            raw_event = json.loads(raw_bytes.decode("utf-8"))
            normalized = process_event(
                raw_event, profile_name=self.server.profile, privacy=self.server.privacy
            )
        except (UnicodeDecodeError, ValueError) as exc:
            self._send_json(400, {"ok": False, "error": str(exc)})
            return

        self._send_json(
            200,
            {
                "ok": True,
                "agent": normalized.get("agent", ""),
                "model": normalized.get("model", ""),
                "state": normalized.get("state", "signal"),
            },
        )


def run_stdin(profile_name=None):
    raw_text = sys.stdin.read().strip()
    if not raw_text:
        print("universal_bridge: empty stdin", file=sys.stderr)
        return 1

    privacy = Privacy()
    try:
        parsed = json.loads(raw_text)
    except ValueError:
        # Try NDJSON line by line
        count = 0
        for lineno, line in enumerate(raw_text.splitlines(), start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                obj = json.loads(stripped)
                process_event(obj, profile_name=profile_name, privacy=privacy)
                count += 1
            except ValueError as exc:
                print(f"universal_bridge: invalid JSON on line {lineno}: {exc}", file=sys.stderr)
                return 1
        return 0 if count > 0 else 1

    try:
        if isinstance(parsed, list):
            for item in parsed:
                process_event(item, profile_name=profile_name, privacy=privacy)
        else:
            process_event(parsed, profile_name=profile_name, privacy=privacy)
    except ValueError as exc:
        print(f"universal_bridge: {exc}", file=sys.stderr)
        return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Universal HTTP/stdin JSON event bridge for agent_world."
    )
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind host (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=9998, help="HTTP bind port (default: 9998)")
    parser.add_argument("--profile", default=None, help="agent_world profile name")
    parser.add_argument("--stdin", action="store_true", help="Read JSON event(s) from stdin and exit")
    parser.add_argument("--verbose", action="store_true", help="Enable HTTP access log on stderr")
    args = parser.parse_args(argv)

    if args.stdin:
        return run_stdin(profile_name=args.profile)

    server = BridgeServer(
        (args.host, args.port),
        BridgeHandler,
        profile=args.profile,
        verbose=args.verbose,
    )

    def _stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _stop)
    print(f"agent_world universal_bridge listening on http://{args.host}:{args.port} (POST /event, GET /health)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
