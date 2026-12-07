#!/usr/bin/env python3
"""Record and replay agent_world UDP events (Protocol v1 and v2)."""
import argparse
import json
import os
import socket
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "hooks"))
sys.path.insert(0, str(ROOT_DIR / "pc"))

from privacy import Privacy  # noqa: E402
from world_common import (  # noqa: E402
    AGENT_ALIASES,
    KNOWN_AGENTS,
    load_profile,
    sanitize_agent,
    sanitize_model,
)

DEFAULT_RECORD_HOST = "0.0.0.0"
DEFAULT_REPLAY_HOST = "127.0.0.1"
DEFAULT_PORT = 9999
RECV_BUFFER_SIZE = 65535
SOCKET_TIMEOUT_SECONDS = 0.2

PRESERVED_FIELDS = (
    "v",
    "agent",
    "model",
    "interaction",
    "sid",
    "project",
    "path",
    "activity",
    "state",
    "action",
    "signals",
    "event",
    "helper",
    "kind",
    "tool_class",
    "created",
    "removed",
    "file",
    "room",
)


def _load_runtime_profile(profile_name=None):
    try:
        return load_profile(profile_name)
    except FileNotFoundError:
        return {}


def _default_port(profile):
    raw_port = os.environ.get("AGENT_WORLD_PORT")
    if raw_port:
        try:
            return int(raw_port)
        except ValueError:
            pass
    try:
        return int(profile.get("port", DEFAULT_PORT))
    except (TypeError, ValueError):
        return DEFAULT_PORT


def _allowed_senders(profile):
    raw_allowed = os.environ.get("AGENT_WORLD_ALLOWED")
    if raw_allowed is not None:
        items = raw_allowed.split(",")
    else:
        items = profile.get("allowed_senders", [DEFAULT_REPLAY_HOST])
    return {str(ip).strip() for ip in items if str(ip).strip()}


def sanitize_message(raw_msg, privacy=None):
    """Preserve Protocol v1/v2 fields while ensuring safe, anonymized agent and model values."""
    if not isinstance(raw_msg, dict):
        return None
    privacy = privacy or Privacy()
    clean = {}
    for field in PRESERVED_FIELDS:
        if field in raw_msg and raw_msg[field] is not None:
            clean[field] = raw_msg[field]

    if "agent" in clean:
        raw_agent = clean["agent"]
        if isinstance(raw_agent, str) and raw_agent.strip():
            clean["agent"] = sanitize_agent(raw_agent)
        elif not isinstance(raw_agent, str):
            clean["agent"] = sanitize_agent(raw_agent)
        else:
            clean.pop("agent", None)

    if "model" in clean:
        safe_model = sanitize_model(clean["model"], privacy)
        if safe_model:
            clean["model"] = safe_model
        else:
            clean.pop("model", None)

    return clean


def _extract_agent(message):
    """Determine normalized agent identifier from a v2 or prefixed v1 message."""
    raw_agent = message.get("agent")
    if isinstance(raw_agent, str) and raw_agent.strip():
        return sanitize_agent(raw_agent)
    sid = message.get("sid")
    if isinstance(sid, str) and ":" in sid:
        prefix = sid.split(":", 1)[0].strip().lower()
        if prefix in KNOWN_AGENTS or prefix in AGENT_ALIASES:
            return sanitize_agent(prefix)
    return None


def _parse_filter_agents(raw_filter):
    if not raw_filter:
        return None
    agents = {sanitize_agent(item) for item in raw_filter.split(",") if item.strip()}
    return agents or None


def _parse_recorded_line(line):
    """Parse one JSONL line into (timestamp_or_none, msg_dict) or None if skipped."""
    text = line.strip()
    if not text:
        return None
    obj = json.loads(text)
    if not isinstance(obj, dict):
        return None
    if "msg" in obj:
        msg = obj["msg"]
        if not isinstance(msg, dict):
            return None
        raw_t = obj.get("t")
        timestamp = float(raw_t) if isinstance(raw_t, (int, float)) else None
        return timestamp, msg
    if "map" in obj:
        return None
    if any(key in obj for key in ("sid", "state", "event")):
        return None, obj
    return None


def load_recorded_events(input_path, filter_agents=None):
    """Load recorded v1/v2 events from a JSONL file, optionally filtering by agent."""
    events = []
    with open(input_path, "r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                parsed = _parse_recorded_line(line)
            except (ValueError, TypeError) as exc:
                print(f"warning: skipping invalid line {line_no}: {exc}", file=sys.stderr)
                continue
            if parsed is None:
                continue
            timestamp, msg = parsed
            if filter_agents is not None and _extract_agent(msg) not in filter_agents:
                continue
            events.append((timestamp, msg))
    return events


def record_events(output_path, host=DEFAULT_RECORD_HOST, port=DEFAULT_PORT,
                  allowed_senders=None, stop_path=None):
    """Listen on UDP and write compact timestamped JSONL records."""
    allowed = allowed_senders if allowed_senders is not None else {DEFAULT_REPLAY_HOST}
    privacy = Privacy()
    out_file = Path(output_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    stop_flag = Path(stop_path) if stop_path else None

    receiver = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    receiver.bind((host, port))
    receiver.settimeout(SOCKET_TIMEOUT_SECONDS)

    start_time = time.monotonic()
    try:
        with out_file.open("w", encoding="utf-8") as log:
            while not (stop_flag and stop_flag.exists()):
                try:
                    payload, (sender, _) = receiver.recvfrom(RECV_BUFFER_SIZE)
                except socket.timeout:
                    continue
                if sender not in allowed:
                    continue
                try:
                    raw_msg = json.loads(payload.decode("utf-8"))
                except (UnicodeDecodeError, ValueError):
                    continue
                clean_msg = sanitize_message(raw_msg, privacy)
                if clean_msg is None:
                    continue
                elapsed = round(time.monotonic() - start_time, 4)
                record = {"t": elapsed, "msg": clean_msg}
                log.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
                log.flush()
    except KeyboardInterrupt:
        pass
    finally:
        receiver.close()


def replay_events(input_path, host=DEFAULT_REPLAY_HOST, port=DEFAULT_PORT,
                  speed=1.0, loop=False, filter_agents=None):
    """Replay recorded v1 or v2 JSONL events over UDP at configurable speed."""
    events = load_recorded_events(input_path, filter_agents=filter_agents)
    if not events:
        print(f"warning: no matching events found in {input_path}", file=sys.stderr)
        return 0

    sender = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sent_count = 0
    try:
        while True:
            prev_t = None
            for timestamp, msg in events:
                if timestamp is not None:
                    if prev_t is not None:
                        delay = max(0.0, timestamp - prev_t) / speed
                        if delay > 0:
                            time.sleep(delay)
                    prev_t = timestamp
                payload = json.dumps(msg, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                sender.sendto(payload, (host, port))
                sent_count += 1
            if not loop:
                break
    except KeyboardInterrupt:
        pass
    finally:
        sender.close()
    return sent_count


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description="Record and replay agent_world UDP events (Protocol v1/v2)."
    )
    parser.add_argument(
        "output",
        nargs="?",
        help="Output JSONL path (backwards-compatible positional record mode)",
    )
    parser.add_argument(
        "stop_file",
        nargs="?",
        help="Optional stop-flag file path (backwards-compatible record mode)",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--record",
        metavar="FILE",
        help="Record UDP events to FILE (JSONL)",
    )
    mode.add_argument(
        "--replay",
        metavar="FILE",
        help="Replay recorded JSONL events over UDP",
    )
    parser.add_argument(
        "--host",
        default=None,
        help="Bind host in record mode (default: 0.0.0.0) or target host in replay mode (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help="UDP port (default: from active profile or 9999)",
    )
    parser.add_argument(
        "--speed",
        type=float,
        default=1.0,
        help="Replay speed multiplier (default: 1.0)",
    )
    parser.add_argument(
        "--loop",
        action="store_true",
        help="Loop replay continuously until interrupted",
    )
    parser.add_argument(
        "--filter-agent",
        default=None,
        help="Comma-separated agent filter for replay (e.g., claude,gemini)",
    )
    parser.add_argument(
        "--profile",
        default=None,
        help="Profile name for default port and allowed_senders",
    )

    args = parser.parse_args(argv)
    if args.speed <= 0:
        parser.error("--speed must be greater than 0")
    if (args.record or args.replay) and args.output is not None:
        parser.error("positional output cannot be combined with --record or --replay")
    if not args.record and not args.replay and not args.output:
        parser.error("specify an output file, --record FILE, or --replay FILE")
    return args


def main(argv=None):
    args = parse_args(argv)
    profile = _load_runtime_profile(args.profile)
    port = args.port if args.port is not None else _default_port(profile)

    if args.replay:
        host = args.host or DEFAULT_REPLAY_HOST
        filter_agents = _parse_filter_agents(args.filter_agent)
        replay_events(
            args.replay,
            host=host,
            port=port,
            speed=args.speed,
            loop=args.loop,
            filter_agents=filter_agents,
        )
        return

    output_path = args.record or args.output
    host = args.host or DEFAULT_RECORD_HOST
    allowed = _allowed_senders(profile)
    record_events(
        output_path,
        host=host,
        port=port,
        allowed_senders=allowed,
        stop_path=args.stop_file,
    )


if __name__ == "__main__":
    main()
