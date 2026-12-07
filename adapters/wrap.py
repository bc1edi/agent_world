#!/usr/bin/env python3
"""Universal CLI wrapper (`aw-run`) for any coding CLI (aider, goose, codex, etc.).

Emits SessionStart (working/think), lightly watches cwd mtimes in a background thread
to report file edits/creations/removals via Privacy, and emits done or error on exit.
"""
import argparse
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
from world_common import (  # noqa: E402
    Privacy,
    describe_file_target,
    publish,
    sanitize_agent,
    sanitize_model,
)


def scan_cwd_mtimes(root, privacy, max_files=3000, max_depth=6):
    """Return {file_path: mtime_ns} for non-hidden, non-warehouse files under `root`."""
    snapshot = {}
    root = os.path.abspath(root)

    def _walk(folder, depth):
        if len(snapshot) >= max_files or depth > max_depth:
            return
        try:
            with os.scandir(folder) as it:
                entries = list(it)
        except OSError:
            return

        subdirs = []
        for entry in entries:
            if len(snapshot) >= max_files:
                break
            name = entry.name
            if name.startswith("."):
                continue
            try:
                if entry.is_dir(follow_symlinks=False):
                    if privacy.classify_folder(name) not in ("skip", "warehouse", "vault", "hidden"):
                        subdirs.append(entry.path)
                elif entry.is_file(follow_symlinks=False):
                    st = entry.stat(follow_symlinks=False)
                    snapshot[entry.path] = st.st_mtime_ns
            except OSError:
                continue

        for sub in subdirs:
            if len(snapshot) >= max_files:
                break
            _walk(sub, depth + 1)

    _walk(root, 0)
    return snapshot


def diff_snapshots(prev, curr):
    """Compute (created, removed, modified) lists between two mtime dicts."""
    created = [p for p in curr if p not in prev]
    removed = [p for p in prev if p not in curr]
    modified = [p for p in curr if p in prev and curr[p] != prev[p]]
    return created, removed, modified


def _safe_prog_name(cmd_item, privacy):
    prog = os.path.basename(cmd_item or "")[:24]
    if not prog or privacy.looks_like_token(prog) or privacy.is_secret_name(prog):
        return "cli"
    return prog


class CwdWatcher:
    """Background mtime watcher publishing privacy-safe edit/created/removed events."""

    def __init__(self, cwd, session_id, agent, model, profile=None, interval=1.0):
        self.cwd = os.path.abspath(cwd)
        self.session_id = session_id
        self.agent = agent
        self.model = model
        self.profile = profile
        self.interval = max(0.2, float(interval))
        self.privacy = Privacy()
        self.stop_event = threading.Event()
        self.prev = scan_cwd_mtimes(self.cwd, self.privacy)
        self.thread = threading.Thread(target=self._run, name="aw-cwd-watch", daemon=True)

    def _base_event(self):
        ev = {
            "session_id": self.session_id,
            "agent": self.agent,
            "cwd": self.cwd,
        }
        if self.model:
            ev["model"] = self.model
        return ev

    def check_once(self):
        curr = scan_cwd_mtimes(self.cwd, self.privacy)
        created, removed, modified = diff_snapshots(self.prev, curr)
        self.prev = curr

        if created or removed:
            change_ev = self._base_event()
            change_ev["created"] = created[:8]
            change_ev["removed"] = removed[:8]
            publish(change_ev, profile_name=self.profile)

        if modified:
            target = max(modified, key=lambda p: curr.get(p, 0))
            shown = describe_file_target(target, self.privacy)
            ev = self._base_event()
            ev.update({
                "state": "working",
                "interaction": "edit",
                "activity": f"edits {shown}",
                "target": target,
            })
            publish(ev, profile_name=self.profile)
        elif created:
            target = created[0]
            shown = describe_file_target(target, self.privacy)
            ev = self._base_event()
            ev.update({
                "state": "working",
                "interaction": "edit",
                "activity": f"writes {shown}",
                "target": target,
            })
            publish(ev, profile_name=self.profile)
        elif removed:
            ev = self._base_event()
            ev.update({
                "state": "working",
                "interaction": "edit",
                "activity": "removes file",
            })
            publish(ev, profile_name=self.profile)

    def _run(self):
        while not self.stop_event.wait(self.interval):
            self.check_once()

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        self.thread.join(timeout=2.0)
        self.check_once()


def run_wrapped(cmd, agent="local", model="", cwd=None, session_id=None, profile=None, interval=1.0):
    privacy = Privacy()
    resolved_cwd = os.path.abspath(cwd or os.getcwd())
    clean_agent = sanitize_agent(agent)
    clean_model = sanitize_model(model, privacy) if model else ""
    sid = session_id or f"wrap-{os.getpid()}"
    prog = _safe_prog_name(cmd[0], privacy)

    def _emit(state, interaction, activity):
        ev = {
            "session_id": sid,
            "agent": clean_agent,
            "cwd": resolved_cwd,
            "state": state,
            "interaction": interaction,
            "activity": activity,
        }
        if clean_model:
            ev["model"] = clean_model
        publish(ev, profile_name=profile)

    _emit("working", "think", f"runs {prog}")
    watcher = CwdWatcher(
        cwd=resolved_cwd,
        session_id=sid,
        agent=clean_agent,
        model=clean_model,
        profile=profile,
        interval=interval,
    )
    watcher.start()

    proc = None
    rc = 1

    def _forward_sig(signum, frame):
        if proc is not None and proc.poll() is None:
            try:
                proc.send_signal(signum)
            except OSError:
                pass

    prev_sigint = signal.getsignal(signal.SIGINT)
    prev_sigterm = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGINT, _forward_sig)
    signal.signal(signal.SIGTERM, _forward_sig)

    try:
        proc = subprocess.Popen(cmd, cwd=resolved_cwd)
        rc = proc.wait()
    except FileNotFoundError:
        print(f"wrap.py: command not found: {cmd[0]}", file=sys.stderr)
        rc = 127
    except OSError as exc:
        print(f"wrap.py: failed to start {cmd[0]}: {exc}", file=sys.stderr)
        rc = 126
    finally:
        signal.signal(signal.SIGINT, prev_sigint)
        signal.signal(signal.SIGTERM, prev_sigterm)
        watcher.stop()

    if rc == 0:
        _emit("done", "done", "done")
    else:
        _emit("error", "error", f"exited ({rc})")
    return rc


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Universal CLI wrapper (aw-run) sending live file & lifecycle events to agent_world."
    )
    parser.add_argument("--agent", default="local", help="Agent name (default: local)")
    parser.add_argument("--model", default="", help="Model name displayed in agent_world badge")
    parser.add_argument("--cwd", default=os.getcwd(), help="Working directory to run & watch (default: cwd)")
    parser.add_argument("--session-id", default=f"wrap-{os.getpid()}", help="Session ID")
    parser.add_argument("--profile", default=None, help="agent_world profile name")
    parser.add_argument("--interval", type=float, default=1.0, help="cwd watch interval in seconds (default: 1.0)")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="Command to execute (prefix with --)")
    args = parser.parse_args(argv)

    cmd = list(args.command)
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    if not cmd:
        parser.print_usage(sys.stderr)
        print("wrap.py: error: missing command after --", file=sys.stderr)
        return 2

    return run_wrapped(
        cmd=cmd,
        agent=args.agent,
        model=args.model,
        cwd=args.cwd,
        session_id=args.session_id,
        profile=args.profile,
        interval=args.interval,
    )


if __name__ == "__main__":
    raise SystemExit(main())
