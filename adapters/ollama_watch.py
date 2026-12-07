#!/usr/bin/env python3
"""Ultra-light poller for Ollama /api/ps to show loaded local models in agent_world.

Silently tolerates Ollama being offline without crashing or spamming logs.
"""
import argparse
import json
import os
from pathlib import Path
import signal
import sys
import time
import urllib.error
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
from world_common import Privacy, publish, sanitize_agent, sanitize_model  # noqa: E402


def normalize_host_url(host):
    raw = (host or "http://127.0.0.1:11434").strip().rstrip("/")
    if not raw.startswith(("http://", "https://")):
        raw = f"http://{raw}"
    return raw


def fetch_running_models(base_url, timeout=1.5):
    """Query Ollama GET /api/ps and return list of model dicts, or None if offline."""
    url = f"{normalize_host_url(base_url)}/api/ps"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            payload = json.loads(resp.read().decode("utf-8", errors="ignore"))
    except (urllib.error.URLError, OSError, TimeoutError, ValueError):
        return None
    if not isinstance(payload, dict):
        return None
    models = payload.get("models")
    return models if isinstance(models, list) else []


class OllamaWatcher:
    """Tracks Ollama loaded-model transitions and publishes clean lifecycle events."""

    def __init__(
        self,
        host="http://127.0.0.1:11434",
        agent="local",
        profile=None,
        cwd=None,
        session_id="ollama",
        idle_timeout=60.0,
        end_grace=5.0,
    ):
        self.base_url = normalize_host_url(host)
        self.agent = sanitize_agent(agent)
        self.profile = profile
        self.cwd = cwd or os.getcwd()
        self.session_id = session_id
        self.idle_timeout = max(0.0, float(idle_timeout))
        self.end_grace = max(0.0, float(end_grace))
        self.privacy = Privacy()

        self.active = False
        self.last_model = ""
        self.last_expires = ""
        self.last_change_ts = 0.0
        self.done_ts = None

    def _emit(self, state, interaction="", activity="", model=""):
        event = {
            "session_id": self.session_id,
            "agent": self.agent,
            "model": model,
            "cwd": self.cwd,
            "state": state,
            "activity": activity,
        }
        if interaction:
            event["interaction"] = interaction
        publish(event, profile_name=self.profile)

    def step(self, models=None, now=None):
        """Process one poll cycle; accepts injected `models` for testing."""
        now = time.monotonic() if now is None else now
        if models is None:
            models = fetch_running_models(self.base_url)

        if models:
            primary = next((m for m in models if isinstance(m, dict) and m.get("name")), None)
            if primary:
                model_name = sanitize_model(primary.get("name", ""), self.privacy)
                expires_at = str(primary.get("expires_at") or "")

                if not self.active or model_name != self.last_model or expires_at != self.last_expires:
                    self.active = True
                    self.done_ts = None
                    self.last_model = model_name
                    self.last_expires = expires_at
                    self.last_change_ts = now
                    self._emit("working", "think", "local inference", model=model_name)
                    return "working"

                if self.idle_timeout > 0 and (now - self.last_change_ts) >= self.idle_timeout:
                    self.active = False
                    self.done_ts = now
                    self._emit("done", "done", "done", model=self.last_model)
                    return "done"

                return "working"

        # Either offline (None) or empty models list -> transition cleanly to done/end
        if self.active:
            self.active = False
            self.done_ts = now
            self._emit("done", "done", "done", model=self.last_model)
            return "done"

        if self.done_ts is not None and (now - self.done_ts) >= self.end_grace:
            self.done_ts = None
            self._emit("end", "", "", model=self.last_model)
            self.last_model = ""
            self.last_expires = ""
            return "end"

        return "idle"

    def close(self):
        if self.active or self.done_ts is not None:
            self._emit("end", "", "", model=self.last_model)
            self.active = False
            self.done_ts = None


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Lightweight Ollama /api/ps watcher for agent_world."
    )
    parser.add_argument("--host", default="http://127.0.0.1:11434", help="Ollama host URL (default: http://127.0.0.1:11434)")
    parser.add_argument("--interval", type=float, default=2.0, help="Polling interval in seconds (default: 2.0)")
    parser.add_argument("--idle-timeout", type=float, default=60.0, help="Seconds before unchanged loaded model marks done (0=never, default: 60)")
    parser.add_argument("--agent", default="local", help="Agent name (default: local)")
    parser.add_argument("--profile", default=None, help="agent_world profile name")
    parser.add_argument("--cwd", default=os.getcwd(), help="Working directory reported to agent_world")
    parser.add_argument("--session-id", default="ollama", help="Session ID (default: ollama)")
    parser.add_argument("--once", action="store_true", help="Poll once and exit")
    args = parser.parse_args(argv)

    watcher = OllamaWatcher(
        host=args.host,
        agent=args.agent,
        profile=args.profile,
        cwd=args.cwd,
        session_id=args.session_id,
        idle_timeout=args.idle_timeout,
    )

    running = True

    def _stop(signum, frame):
        nonlocal running
        running = False

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)

    if args.once:
        watcher.step()
        return 0

    interval = max(0.2, args.interval)
    try:
        while running:
            watcher.step()
            time.sleep(interval)
    finally:
        watcher.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
