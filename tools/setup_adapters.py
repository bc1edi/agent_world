#!/usr/bin/env python3
"""Unified auto-detecting setup tool for all agent_world adapters.

Dry-run by default: inspects installed CLIs, config directories, and local
model servers (including Ollama on 127.0.0.1:11434) and prints a clear status
table plus exact install commands/paths. User config files are modified ONLY
when --apply is explicitly passed.
"""
import argparse
import json
from pathlib import Path
import shutil
import socket
import sys

REPO_ROOT = Path(__file__).resolve().parent.parent

AGENT_SPECS = [
    {
        "name": "claude",
        "label": "Claude Code",
        "bins": ["claude"],
        "dirs": [".claude"],
        "adapters": ["adapters/claude.py", "hooks/world_notify.py"],
        "template": "hooks/settings-hooks.json",
        "target": ".claude/settings.json",
        "mode": "json_hooks",
    },
    {
        "name": "gemini",
        "label": "Gemini CLI",
        "bins": ["gemini"],
        "dirs": [".gemini"],
        "adapters": ["adapters/gemini.py"],
        "template": "adapters/configs/settings-gemini.json",
        "target": ".gemini/settings.json",
        "mode": "json_hooks",
    },
    {
        "name": "codex",
        "label": "OpenAI Codex CLI",
        "bins": ["codex"],
        "dirs": [".codex"],
        "adapters": ["adapters/codex.py"],
        "template": "adapters/configs/codex-hooks.json",
        "target": ".codex/hooks.json",
        "mode": "json_hooks",
    },
    {
        "name": "opencode",
        "label": "OpenCode",
        "bins": ["opencode"],
        "dirs": [".config/opencode"],
        "adapters": ["adapters/opencode/agent-world.ts", "adapters/opencode/bridge.py"],
        "link_src": "adapters/opencode/agent-world.ts",
        "target": ".config/opencode/plugins/agent-world.ts",
        "mode": "symlink",
    },
    {
        "name": "openclaw",
        "label": "OpenClaw",
        "bins": ["openclaw"],
        "dirs": [".openclaw"],
        "adapters": ["adapters/openclaw/handler.ts", "adapters/openclaw/bridge.py"],
        "link_src": "adapters/openclaw",
        "target": ".openclaw/hooks/agent-world",
        "mode": "symlink",
    },
    {
        "name": "hermes",
        "label": "Hermes Agent",
        "bins": ["hermes"],
        "dirs": [".hermes"],
        "adapters": ["adapters/hermes/handler.py", "adapters/hermes/shell_hook.py"],
        "link_src": "adapters/hermes",
        "target": ".hermes/hooks/agent-world",
        "mode": "hermes",
    },
    {
        "name": "local",
        "label": "Local / Universal",
        "bins": ["ollama", "llama-server", "lms", "vllm", "aider", "goose"],
        "dirs": [".ollama"],
        "tcp_probe": ("127.0.0.1", 11434),
        "adapters": [
            "adapters/local_proxy.py",
            "adapters/ollama_watch.py",
            "adapters/wrap.py",
            "adapters/universal_bridge.py",
        ],
        "target": "(proxy / watcher / wrapper / bridge)",
        "mode": "local_tools",
    },
]

KNOWN_AGENT_NAMES = [spec["name"] for spec in AGENT_SPECS]


def _probe_tcp(host, port, timeout=0.25):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def detect_agent(spec, home=None):
    """Detect whether an agent/tool exists on the user's machine."""
    home = Path(home) if home else Path.home()
    reasons = []

    for binary in spec.get("bins", []):
        if shutil.which(binary):
            reasons.append(f"bin:{binary}")

    for rel_dir in spec.get("dirs", []):
        if (home / rel_dir).exists():
            reasons.append(f"~/{rel_dir}")

    probe = spec.get("tcp_probe")
    if probe and _probe_tcp(probe[0], probe[1]):
        reasons.append(f"tcp:{probe[0]}:{probe[1]}")

    present_adapters = [rel for rel in spec.get("adapters", []) if (REPO_ROOT / rel).exists()]
    return {
        "name": spec["name"],
        "label": spec["label"],
        "detected": bool(reasons),
        "reasons": reasons,
        "present_adapters": present_adapters,
        "expected_adapters": spec.get("adapters", []),
        "spec": spec,
        "target": spec["target"],
        "mode": spec["mode"],
    }


def parse_agent_filter(raw_agent):
    if not raw_agent or raw_agent.strip().lower() == "all":
        return list(KNOWN_AGENT_NAMES)
    selected = []
    for item in raw_agent.split(","):
        key = item.strip().lower()
        if not key:
            continue
        if key not in KNOWN_AGENT_NAMES:
            raise ValueError(f"Unknown agent '{key}'. Valid choices: {', '.join(KNOWN_AGENT_NAMES)}")
        if key not in selected:
            selected.append(key)
    return selected


def _build_hooks_patch(spec):
    template_rel = spec.get("template")
    adapter_rel = next((p for p in spec.get("adapters", []) if (REPO_ROOT / p).is_file()), None)
    if not template_rel or not adapter_rel:
        return None
    template_path = REPO_ROOT / template_rel
    if not template_path.is_file():
        return None

    data = json.loads(template_path.read_text(encoding="utf-8"))
    cmd = f"{sys.executable} {REPO_ROOT / adapter_rel}"
    for entries in data.get("hooks", {}).values():
        for entry in entries:
            for hook in entry.get("hooks", []):
                hook["command"] = cmd
    return data.get("hooks", {})


def _merge_hooks_dict(existing_hooks, patch_hooks):
    merged = dict(existing_hooks) if isinstance(existing_hooks, dict) else {}
    added = 0
    for event_name, patch_entries in patch_hooks.items():
        current = list(merged.get(event_name, [])) if isinstance(merged.get(event_name), list) else []
        existing_cmds = {
            h.get("command")
            for item in current
            if isinstance(item, dict)
            for h in item.get("hooks", [])
            if isinstance(h, dict) and h.get("command")
        }
        for entry in patch_entries:
            cmds = [h.get("command") for h in entry.get("hooks", []) if isinstance(h, dict)]
            if any(c in existing_cmds for c in cmds):
                continue
            current.append(entry)
            added += 1
        merged[event_name] = current
    return merged, added


def _apply_json_hooks(info, home):
    spec = info["spec"]
    patch_hooks = _build_hooks_patch(spec)
    if not patch_hooks:
        return f"skipped (missing adapter or template for {info['name']})"

    settings_path = home / spec["target"]
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    if settings_path.is_file():
        try:
            current = json.loads(settings_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return f"error reading {settings_path}: {exc}"
        if not isinstance(current, dict):
            return f"error: {settings_path} is not a JSON object"
    else:
        current = {}

    merged_hooks, added = _merge_hooks_dict(current.get("hooks"), patch_hooks)
    current["hooks"] = merged_hooks
    settings_path.write_text(json.dumps(current, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return f"updated {settings_path} ({added} hook groups added)"


def _apply_symlink(info, home):
    spec = info["spec"]
    src = REPO_ROOT / spec["link_src"]
    if not src.exists():
        return f"skipped (missing {src})"
    dst = home / spec["target"]
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.is_symlink():
        if dst.resolve() == src.resolve():
            return f"already linked {dst} -> {src}"
        dst.unlink()
    elif dst.exists():
        return f"skipped ({dst} already exists and is not a symlink)"
    dst.symlink_to(src)
    return f"linked {dst} -> {src}"


def _describe_actions(info, home):
    name = info["name"]
    py = sys.executable
    spec = info["spec"]
    if info["mode"] == "json_hooks":
        adapter_rel = info["present_adapters"][0] if info["present_adapters"] else info["expected_adapters"][0]
        lines = [
            f"Merge hooks from {spec['template']} into {home / info['target']}",
            f"Hook command: {py} {REPO_ROOT / adapter_rel}",
        ]
        if name == "codex":
            lines.append(f"Ensure [features] codex_hooks = true in {home / '.codex' / 'config.toml'}")
        return lines
    if info["mode"] == "symlink":
        return [
            f"Symlink: ln -s {REPO_ROOT / spec['link_src']} {home / info['target']}",
        ]
    if info["mode"] == "hermes":
        return [
            f"Symlink: ln -s {REPO_ROOT / spec['link_src']} {home / info['target']}",
            f"Or add hooks from {REPO_ROOT / 'adapters' / 'hermes' / 'config-snippet.yaml'} into {home / '.hermes' / 'config.yaml'}",
        ]
    if name == "local":
        return [
            f"Proxy (OpenAI/Ollama): {py} {REPO_ROOT / 'adapters' / 'local_proxy.py'} --listen 127.0.0.1:11435 --upstream http://127.0.0.1:11434",
            f"  then set: OPENAI_BASE_URL=http://127.0.0.1:11435/v1  or  OLLAMA_HOST=http://127.0.0.1:11435",
            f"Ollama poller:         {py} {REPO_ROOT / 'adapters' / 'ollama_watch.py'}",
            f"CLI wrapper (aw-run):  {py} {REPO_ROOT / 'adapters' / 'wrap.py'} --agent local --model qwen3 -- <command>",
            f"Universal bridge:      {py} {REPO_ROOT / 'adapters' / 'universal_bridge.py'} --host 127.0.0.1 --port 9998",
        ]
    return []


def print_status_table(results):
    headers = ("AGENT", "DETECTED", "EVIDENCE", "ADAPTER", "TARGET")
    rows = []
    for r in results:
        detected = "yes" if r["detected"] else "no"
        evidence = ", ".join(r["reasons"]) if r["reasons"] else "-"
        if r["present_adapters"]:
            adapter_status = f"ready ({len(r['present_adapters'])}/{len(r['expected_adapters'])})"
        else:
            adapter_status = "pending"
        rows.append((r["name"], detected, evidence, adapter_status, r["target"]))

    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))

    fmt = "  ".join(f"{{:<{w}}}" for w in widths)
    print(fmt.format(*headers))
    print(fmt.format(*("-" * w for w in widths)))
    for row in rows:
        print(fmt.format(*row))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Auto-detect coding agents & local LLM servers and configure agent_world adapters."
    )
    parser.add_argument("--list", action="store_true", help="List supported agents and detection status, then exit")
    parser.add_argument("--dry-run", action="store_true", help="Show planned actions without modifying files (default)")
    parser.add_argument("--apply", action="store_true", help="Apply configuration changes to detected/selected agents")
    parser.add_argument(
        "--agent",
        default="all",
        help=f"Comma-separated agents to target (default: all). Choices: {','.join(KNOWN_AGENT_NAMES)}",
    )
    args = parser.parse_args(argv)

    try:
        selected = parse_agent_filter(args.agent)
    except ValueError as exc:
        print(f"setup_adapters: {exc}", file=sys.stderr)
        return 2

    home = Path.home()
    specs = [s for s in AGENT_SPECS if s["name"] in selected]
    results = [detect_agent(spec, home=home) for spec in specs]

    print_status_table(results)
    if args.list:
        return 0

    dry_run = not args.apply
    targets = [r for r in results if r["detected"] or args.agent != "all"]
    if not targets:
        targets = results

    print()
    if dry_run:
        print("Planned actions (dry-run — no files modified):")
        for info in targets:
            tag = "detected" if info["detected"] else "not detected"
            print(f"\n[{info['name']}] ({info['label']}, {tag})")
            for line in _describe_actions(info, home):
                print(f"  {line}")
        print("\nRe-run with --apply to write config files for detected agents.")
        return 0

    print("Applying adapter setup:")
    for info in targets:
        if not info["detected"] and args.agent == "all":
            continue
        name = info["name"]
        if info["mode"] == "json_hooks":
            status = _apply_json_hooks(info, home)
        elif info["mode"] in ("symlink", "hermes"):
            status = _apply_symlink(info, home)
        elif name == "local":
            status = "ready (no user config files modified); run commands below:"
        else:
            status = "skipped"
        print(f"  [{name}] {status}")
        if name == "local":
            for line in _describe_actions(info, home):
                print(f"    {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
