#!/usr/bin/env python3
"""Comprehensive automated verification, privacy audit, fuzzing, and benchmark suite for agent_world v0.1.0."""

from __future__ import annotations

import importlib
import json
import os
import platform
import socket
import statistics
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
DOCS_LOG_DIR = ROOT / "docs" / "v0.1-build-log"
BENCHMARK_OUT = DOCS_LOG_DIR / "benchmark_v01.json"

FORBIDDEN_LEAKS = (
    ".env",
    "id_rsa",
    "wallet.dat",
    "secrets/wallet.dat",
    "sk-ant-api03-SECRETTOKEN1234567890",
    "SECRETTOKEN1234567890",
    "sk-ant-api03",
    "https://internal.corp.local:8443/v1",
    "internal.corp.local",
    "user@private.org",
    "private.org",
    "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
    "private-vault-secret",
)

CASE_INSENSITIVE_LEAKS = (
    "secret_prompt_text_must_not_leak",
    "secrettoken1234567890",
    "internal.corp.local",
    "user@private.org",
)


def _assert_no_leaks(text: str, context: str) -> None:
    for needle in FORBIDDEN_LEAKS:
        if needle in text:
            raise AssertionError(f"Privacy leak ({needle!r}) in {context}: {text!r}")
    low = text.lower()
    for needle in CASE_INSENSITIVE_LEAKS:
        if needle in low:
            raise AssertionError(f"Privacy leak ({needle!r}, case-insensitive) in {context}: {text!r}")


def _drain_udp(sock: socket.socket, wait_s: float = 0.08) -> list[dict]:
    """Drain all queued UDP JSON packets from a local loopback socket."""
    packets: list[dict] = []
    deadline = time.monotonic() + wait_s
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0 and packets:
            break
        sock.settimeout(max(0.01, min(0.05, remaining)) if remaining > 0 else 0.01)
        try:
            data, _ = sock.recvfrom(65535)
        except socket.timeout:
            break
        raw = data.decode("utf-8")
        _assert_no_leaks(raw, "UDP packet")
        packets.append(json.loads(raw))
        deadline = time.monotonic() + 0.02
    return packets


def _ensure_paths() -> None:
    for p in (ROOT, ROOT / "hooks", ROOT / "pc", ROOT / "pi"):
        sp = str(p)
        if sp not in sys.path:
            sys.path.insert(0, sp)


# ---------------------------------------------------------------------------
# 1. Cross-Adapter Privacy Audit
# ---------------------------------------------------------------------------


def run_privacy_audit() -> dict:
    _ensure_paths()

    udp_sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    udp_sock.bind(("127.0.0.1", 0))
    udp_port = udp_sock.getsockname()[1]

    with tempfile.TemporaryDirectory(prefix="aw_audit_") as tmp_home:
        proj_dir = Path(tmp_home) / "myproj"
        (proj_dir / "secrets").mkdir(parents=True, exist_ok=True)
        (Path(tmp_home) / "secrets").mkdir(parents=True, exist_ok=True)
        (Path(tmp_home) / "secrets" / "private-vault-secret").mkdir(parents=True, exist_ok=True)
        (proj_dir / "app.py").write_text("print('ok')\n", encoding="utf-8")
        (proj_dir / ".env").write_text("API_KEY=sk-ant-api03-SECRETTOKEN1234567890\n", encoding="utf-8")
        (proj_dir / "id_rsa").write_text("PRIVATE KEY\n", encoding="utf-8")
        (proj_dir / "secrets" / "wallet.dat").write_bytes(b"\x00\x01")

        old_env = {
            k: os.environ.get(k)
            for k in ("AGENT_WORLD_HOST", "AGENT_WORLD_PORT", "AGENT_WORLD_PROFILE", "AGENT_WORLD_ROOT")
        }
        os.environ["AGENT_WORLD_HOST"] = "127.0.0.1"
        os.environ["AGENT_WORLD_PORT"] = str(udp_port)
        os.environ["AGENT_WORLD_PROFILE"] = "demo"
        os.environ["AGENT_WORLD_ROOT"] = tmp_home

        try:
            import world_common

            importlib.reload(world_common)
            privacy = world_common.Privacy()

            total_packets = 0
            checked_adapters: list[str] = []

            # 1a. hooks/world_common.py direct functions
            assert world_common.sanitize_agent("Claude-Code") == "claude"
            for bad_agent in (
                "sk-ant-api03-SECRETTOKEN1234567890",
                "https://internal.corp.local:8443/v1",
                "user@private.org",
                "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
                None,
                12345,
            ):
                assert world_common.sanitize_agent(bad_agent) == "custom"

            assert world_common.sanitize_model("anthropic/claude-sonnet-4-20250514", privacy) == "sonnet-4"
            for bad_model in (
                "sk-ant-api03-SECRETTOKEN1234567890",
                "https://internal.corp.local:8443/v1",
                "user@private.org",
                "10.0.0.1:8080",
                f"{tmp_home}/myproj/.env",
                "secrets/wallet.dat",
                "../id_rsa",
            ):
                assert world_common.sanitize_model(bad_model, privacy) == "", f"Model leaked: {bad_model}"

            malicious_targets = [
                f"{proj_dir}/.env",
                f"{proj_dir}/id_rsa",
                f"{proj_dir}/secrets/wallet.dat",
                f"{tmp_home}/secrets/private-vault-secret/.env",
            ]
            for target in malicious_targets:
                act, _, inter = world_common.describe_generic_tool("Read", {"file_path": target}, privacy)
                _assert_no_leaks(act, "world_common.describe_generic_tool(Read)")
                assert inter == "read"
                msg = world_common.build_message(
                    {
                        "session_id": "wc-1",
                        "agent": "claude",
                        "model": "https://internal.corp.local:8443/v1",
                        "cwd": str(Path(tmp_home) / "secrets" / "private-vault-secret"),
                        "state": "working",
                        "activity": act,
                        "target": target,
                        "interaction": "read",
                        "prompt": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
                    },
                    privacy,
                )
                _assert_no_leaks(json.dumps(msg, ensure_ascii=False), "world_common.build_message")

            bash_cmd = (
                "curl https://internal.corp.local:8443/v1 "
                "-H 'Authorization: Bearer sk-ant-api03-SECRETTOKEN1234567890' "
                "&& cat .env id_rsa secrets/wallet.dat # user@private.org SECRET_PROMPT_TEXT_MUST_NOT_LEAK"
            )
            act, _, inter = world_common.describe_generic_tool("Bash", {"command": bash_cmd}, privacy)
            _assert_no_leaks(act, "world_common.describe_generic_tool(Bash)")
            assert inter == "shell"

            act, _, inter = world_common.describe_generic_tool(
                "WebFetch",
                {
                    "url": "https://internal.corp.local:8443/v1?key=sk-ant-api03-SECRETTOKEN1234567890",
                    "prompt": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
                },
                privacy,
            )
            _assert_no_leaks(act, "world_common.describe_generic_tool(WebFetch)")
            assert inter == "web"
            checked_adapters.append("hooks/world_common.py")

            # 1b. adapters/claude.py and hooks/world_notify.py
            from adapters import claude as claude_adapter
            import world_notify

            importlib.reload(claude_adapter)
            importlib.reload(world_notify)

            claude_payloads = [
                {
                    "session_id": "cld-1",
                    "cwd": str(proj_dir),
                    "model": "sk-ant-api03-SECRETTOKEN1234567890",
                    "hook_event_name": "UserPromptSubmit",
                    "prompt": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK user@private.org https://internal.corp.local:8443/v1",
                },
                {
                    "session_id": "cld-1",
                    "cwd": str(proj_dir),
                    "model": "https://internal.corp.local:8443/v1",
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Read",
                    "tool_input": {"file_path": f"{proj_dir}/.env"},
                },
                {
                    "session_id": "cld-1",
                    "cwd": str(proj_dir),
                    "model": "user@private.org",
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Edit",
                    "tool_input": {"file_path": f"{proj_dir}/id_rsa"},
                },
                {
                    "session_id": "cld-1",
                    "cwd": str(proj_dir),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Write",
                    "tool_input": {"file_path": f"{proj_dir}/secrets/wallet.dat"},
                },
                {
                    "session_id": "cld-1",
                    "cwd": str(proj_dir),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Bash",
                    "tool_input": {"command": bash_cmd},
                },
                {
                    "session_id": "cld-1",
                    "cwd": str(proj_dir),
                    "hook_event_name": "SubagentStart",
                    "agent_id": "sub-1",
                    "agent_type": "Explore",
                    "prompt": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
                },
            ]
            for p in claude_payloads:
                claude_adapter.handle_event(p, profile_name="demo")
            world_notify.handle_event(
                {
                    "session_id": "wn-1",
                    "cwd": str(proj_dir),
                    "model": "sk-ant-api03-SECRETTOKEN1234567890",
                    "hook_event_name": "PreToolUse",
                    "tool_name": "Read",
                    "tool_input": {"file_path": f"{proj_dir}/secrets/wallet.dat"},
                    "prompt": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
                },
                profile_name="demo",
            )
            pkts = _drain_udp(udp_sock)
            assert len(pkts) >= 7, f"Expected >=7 packets from claude/world_notify, got {len(pkts)}"
            total_packets += len(pkts)
            checked_adapters.extend(["adapters/claude.py", "hooks/world_notify.py"])

            # 1c. adapters/gemini.py (subprocess check + strict {} stdout!)
            sub_env = os.environ.copy()
            gemini_payloads = [
                {
                    "session_id": "gem-1",
                    "cwd": str(proj_dir),
                    "model": "https://internal.corp.local:8443/v1",
                    "hook_event_name": "BeforeAgent",
                    "prompt": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK user@private.org",
                },
                {
                    "session_id": "gem-1",
                    "cwd": str(proj_dir),
                    "model": "sk-ant-api03-SECRETTOKEN1234567890",
                    "hook_event_name": "BeforeTool",
                    "tool_name": "read_file",
                    "tool_input": {"file_path": f"{proj_dir}/.env"},
                },
                {
                    "session_id": "gem-1",
                    "cwd": str(proj_dir),
                    "hook_event_name": "BeforeTool",
                    "tool_name": "write_file",
                    "tool_input": {"file_path": f"{proj_dir}/secrets/wallet.dat"},
                },
                {
                    "session_id": "gem-1",
                    "cwd": str(proj_dir),
                    "hook_event_name": "BeforeTool",
                    "tool_name": "run_shell_command",
                    "tool_input": {"command": bash_cmd},
                },
                {
                    "session_id": "gem-1",
                    "cwd": str(proj_dir),
                    "hook_event_name": "AfterTool",
                    "tool_name": "read_file",
                    "tool_input": {"file_path": f"{proj_dir}/id_rsa"},
                    "tool_response": {"error": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK sk-ant-api03-SECRETTOKEN1234567890"},
                },
            ]
            for gp in gemini_payloads:
                proc = subprocess.run(
                    [sys.executable, str(ROOT / "adapters" / "gemini.py")],
                    input=json.dumps(gp),
                    text=True,
                    capture_output=True,
                    env=sub_env,
                    timeout=10,
                )
                assert proc.returncode == 0, f"gemini.py exited {proc.returncode}: {proc.stderr}"
                assert proc.stdout == "{}\n", f"gemini.py stdout must be strictly '{{}}\\n', got {proc.stdout!r}"
                assert proc.stderr == "", f"gemini.py wrote to stderr: {proc.stderr!r}"
            pkts = _drain_udp(udp_sock)
            assert len(pkts) >= 5, f"Expected >=5 packets from gemini.py, got {len(pkts)}"
            total_packets += len(pkts)
            checked_adapters.append("adapters/gemini.py")

            # 1d. adapters/codex.py (both stdin and legacy argv mode)
            codex_stdin_payloads = [
                {
                    "session_id": "cdx-1",
                    "cwd": str(proj_dir),
                    "model": "user@private.org",
                    "hook_event_name": "UserPromptSubmit",
                    "prompt": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
                },
                {
                    "session_id": "cdx-1",
                    "cwd": str(proj_dir),
                    "model": "sk-ant-api03-SECRETTOKEN1234567890",
                    "hook_event_name": "PreToolUse",
                    "tool_name": "apply_patch",
                    "tool_input": f"*** Begin Patch\n*** Update File: {proj_dir}/id_rsa\n*** End Patch",
                },
                {
                    "session_id": "cdx-1",
                    "cwd": str(proj_dir),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "shell",
                    "tool_input": {"command": ["bash", "-lc", bash_cmd]},
                },
                {
                    "session_id": "cdx-1",
                    "cwd": str(proj_dir),
                    "hook_event_name": "PreToolUse",
                    "tool_name": "write_file",
                    "tool_input": {"file_path": f"{proj_dir}/secrets/wallet.dat"},
                },
            ]
            for cp in codex_stdin_payloads:
                proc = subprocess.run(
                    [sys.executable, str(ROOT / "adapters" / "codex.py")],
                    input=json.dumps(cp),
                    text=True,
                    capture_output=True,
                    env=sub_env,
                    timeout=10,
                )
                assert proc.returncode == 0, f"codex.py stdin exited {proc.returncode}: {proc.stderr}"

            legacy_codex = {
                "type": "agent-turn-complete",
                "thread-id": "cdx-legacy-1",
                "cwd": str(proj_dir),
                "model": "https://internal.corp.local:8443/v1",
                "input-messages": ["SECRET_PROMPT_TEXT_MUST_NOT_LEAK", ".env", "id_rsa"],
                "last-assistant-message": "sk-ant-api03-SECRETTOKEN1234567890 user@private.org secrets/wallet.dat",
            }
            proc = subprocess.run(
                [sys.executable, str(ROOT / "adapters" / "codex.py"), json.dumps(legacy_codex)],
                input="",
                text=True,
                capture_output=True,
                env=sub_env,
                timeout=10,
            )
            assert proc.returncode == 0, f"codex.py argv exited {proc.returncode}: {proc.stderr}"
            pkts = _drain_udp(udp_sock)
            assert len(pkts) >= 5, f"Expected >=5 packets from codex.py, got {len(pkts)}"
            total_packets += len(pkts)
            checked_adapters.append("adapters/codex.py")

            # 1e. adapters/opencode/bridge.py
            from adapters.opencode import bridge as opencode_bridge

            importlib.reload(opencode_bridge)
            for op in (
                {
                    "hook": "tool.execute.before",
                    "sessionID": "opc-1",
                    "directory": str(proj_dir),
                    "model": {"providerID": "https://internal.corp.local:8443/v1", "modelID": "sk-ant-api03-SECRETTOKEN1234567890"},
                    "tool": "read",
                    "args": {"filePath": f"{proj_dir}/.env", "prompt": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK"},
                },
                {
                    "hook": "tool.execute.before",
                    "sessionID": "opc-1",
                    "directory": str(proj_dir),
                    "model": "user@private.org",
                    "tool": "edit",
                    "args": {"file_path": f"{proj_dir}/id_rsa"},
                },
                {
                    "hook": "tool.execute.before",
                    "sessionID": "opc-1",
                    "directory": str(proj_dir),
                    "tool": "write",
                    "args": {"file_path": f"{proj_dir}/secrets/wallet.dat"},
                },
                {
                    "hook": "tool.execute.before",
                    "sessionID": "opc-1",
                    "directory": str(proj_dir),
                    "tool": "bash",
                    "args": {"command": bash_cmd},
                },
                {
                    "hook": "permission.asked",
                    "sessionID": "opc-1",
                    "directory": str(proj_dir),
                    "prompt": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
                },
            ):
                opencode_bridge.handle_payload(op, profile_name="demo")
            pkts = _drain_udp(udp_sock)
            assert len(pkts) >= 5, f"Expected >=5 packets from opencode/bridge.py, got {len(pkts)}"
            total_packets += len(pkts)
            checked_adapters.append("adapters/opencode/bridge.py")

            # 1f. adapters/openclaw/bridge.py
            from adapters.openclaw import bridge as openclaw_bridge

            importlib.reload(openclaw_bridge)
            for oc in (
                {
                    "event": "message:received",
                    "sessionKey": "ocw-1",
                    "workspaceDir": str(proj_dir),
                    "model": {"primary": "sk-ant-api03-SECRETTOKEN1234567890"},
                    "body": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK user@private.org https://internal.corp.local:8443/v1",
                    "messages": [{"content": ".env id_rsa secrets/wallet.dat"}],
                },
                {
                    "event": "tool:before",
                    "sessionKey": "ocw-1",
                    "workspaceDir": str(proj_dir),
                    "model": "https://internal.corp.local:8443/v1",
                    "tool": "read",
                    "args": {"filePath": f"{proj_dir}/.env"},
                },
                {
                    "event": "tool:before",
                    "sessionKey": "ocw-1",
                    "workspaceDir": str(proj_dir),
                    "model": "user@private.org",
                    "tool": "write",
                    "args": {"file_path": f"{proj_dir}/secrets/wallet.dat"},
                },
                {
                    "event": "tool:before",
                    "sessionKey": "ocw-1",
                    "workspaceDir": str(proj_dir),
                    "tool": "exec",
                    "args": {"command": bash_cmd},
                },
            ):
                openclaw_bridge.handle_payload(oc, profile_name="demo")
            pkts = _drain_udp(udp_sock)
            assert len(pkts) >= 4, f"Expected >=4 packets from openclaw/bridge.py, got {len(pkts)}"
            total_packets += len(pkts)
            checked_adapters.append("adapters/openclaw/bridge.py")

            # 1g. adapters/hermes/shell_hook.py & adapters/hermes/handler.py
            from adapters.hermes import handler as hermes_handler
            from adapters.hermes import shell_hook as hermes_shell

            importlib.reload(hermes_shell)
            importlib.reload(hermes_handler)

            for hp in (
                {
                    "event": "pre_llm_call",
                    "session_id": "hrm-1",
                    "cwd": str(proj_dir),
                    "model": "sk-ant-api03-SECRETTOKEN1234567890",
                    "prompt": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
                    "messages": [{"content": "user@private.org https://internal.corp.local:8443/v1"}],
                },
                {
                    "event": "pre_tool_call",
                    "session_id": "hrm-1",
                    "cwd": str(proj_dir),
                    "model": "https://internal.corp.local:8443/v1",
                    "tool_name": "read_file",
                    "arguments": {"file_path": f"{proj_dir}/.env"},
                },
                {
                    "event": "pre_tool_call",
                    "session_id": "hrm-1",
                    "cwd": str(proj_dir),
                    "tool_name": "write_file",
                    "arguments": {"file_path": f"{proj_dir}/secrets/wallet.dat"},
                },
                {
                    "event": "pre_tool_call",
                    "session_id": "hrm-1",
                    "cwd": str(proj_dir),
                    "tool_name": "terminal",
                    "arguments": {"command": bash_cmd},
                },
            ):
                hermes_shell.handle_payload(hp, profile_name="demo")

            hermes_handler.handle_gateway_event(
                "message:received",
                {
                    "session_id": "hrm-gw-1",
                    "cwd": str(proj_dir),
                    "model": "user@private.org",
                    "body": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
                },
                profile_name="demo",
            )
            hermes_handler.handle_gateway_event(
                "tool:before",
                {
                    "session_id": "hrm-gw-1",
                    "cwd": str(proj_dir),
                    "model": "sk-ant-api03-SECRETTOKEN1234567890",
                    "tool_name": "edit_file",
                    "arguments": {"file_path": f"{proj_dir}/id_rsa"},
                },
                profile_name="demo",
            )
            pkts = _drain_udp(udp_sock)
            assert len(pkts) >= 6, f"Expected >=6 packets from hermes adapters, got {len(pkts)}"
            total_packets += len(pkts)
            checked_adapters.extend(["adapters/hermes/shell_hook.py", "adapters/hermes/handler.py"])

            # 1h. adapters/local_proxy.py
            from adapters import local_proxy

            importlib.reload(local_proxy)
            for bad_model in (
                "sk-ant-api03-SECRETTOKEN1234567890",
                "https://internal.corp.local:8443/v1",
                "user@private.org",
            ):
                req_body = json.dumps(
                    {
                        "model": bad_model,
                        "stream": True,
                        "messages": [
                            {
                                "role": "user",
                                "content": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK .env id_rsa secrets/wallet.dat",
                            }
                        ],
                    }
                ).encode("utf-8")
                req_meta = local_proxy.extract_request_meta(
                    "/v1/chat/completions?api_key=sk-ant-api03-SECRETTOKEN1234567890",
                    req_body,
                    privacy=privacy,
                )
                assert req_meta["model"] == ""
                _assert_no_leaks(json.dumps(req_meta), "local_proxy.extract_request_meta")

            resp_json = json.dumps(
                {
                    "model": "sk-ant-api03-SECRETTOKEN1234567890",
                    "choices": [
                        {
                            "finish_reason": "tool_calls",
                            "message": {
                                "role": "assistant",
                                "content": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK user@private.org https://internal.corp.local:8443/v1",
                                "tool_calls": [
                                    {
                                        "function": {
                                            "name": "read_file",
                                            "arguments": json.dumps({"file_path": f"{proj_dir}/.env"}),
                                        }
                                    },
                                    {
                                        "function": {
                                            "name": "edit_file",
                                            "arguments": json.dumps({"file_path": f"{proj_dir}/id_rsa"}),
                                        }
                                    },
                                    {
                                        "function": {
                                            "name": "write_file",
                                            "arguments": json.dumps({"file_path": f"{proj_dir}/secrets/wallet.dat"}),
                                        }
                                    },
                                    {
                                        "function": {
                                            "name": "sk-ant-api03-SECRETTOKEN1234567890",
                                            "arguments": json.dumps({"prompt": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK"}),
                                        }
                                    },
                                ],
                            },
                        }
                    ],
                }
            ).encode("utf-8")
            resp_meta = local_proxy.extract_response_meta("/v1/chat/completions", resp_json, privacy=privacy)
            assert resp_meta["model"] == ""
            _assert_no_leaks(json.dumps(resp_meta, ensure_ascii=False), "local_proxy.extract_response_meta(json)")

            sse_body = (
                b'data: {"model":"https://internal.corp.local:8443/v1","choices":[{"delta":{"content":"SECRET_PROMPT_TEXT_MUST_NOT_LEAK","tool_calls":[{"index":0,"function":{"name":"read_file","arguments":"{\\"file_path\\":\\"'
                + str(proj_dir / ".env").encode("utf-8")
                + b'\\"}"}}]}}]}\n'
                b'data: {"choices":[{"finish_reason":"stop","delta":{"content":"user@private.org"}}]}\n'
                b"data: [DONE]\n"
            )
            sse_meta = local_proxy.extract_response_meta("/v1/chat/completions", sse_body, privacy=privacy)
            _assert_no_leaks(json.dumps(sse_meta, ensure_ascii=False), "local_proxy.extract_response_meta(sse)")
            checked_adapters.append("adapters/local_proxy.py")

            # 1i. adapters/universal_bridge.py
            from adapters import universal_bridge

            importlib.reload(universal_bridge)
            ub_payloads = [
                {
                    "session_id": "ub-1",
                    "agent": "custom",
                    "model": "sk-ant-api03-SECRETTOKEN1234567890",
                    "cwd": str(proj_dir),
                    "state": "working",
                    "tool_name": "read_file",
                    "tool_input": {"file_path": f"{proj_dir}/.env"},
                    "prompt": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
                },
                {
                    "session_id": "ub-1",
                    "agent": "custom",
                    "model": "https://internal.corp.local:8443/v1",
                    "cwd": str(proj_dir),
                    "state": "working",
                    "tool_name": "edit_file",
                    "tool_input": {"file_path": f"{proj_dir}/id_rsa"},
                    "message": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
                },
                {
                    "session_id": "ub-1",
                    "agent": "custom",
                    "model": "user@private.org",
                    "cwd": str(proj_dir),
                    "state": "working",
                    "tool_name": "write_file",
                    "tool_input": {"file_path": f"{proj_dir}/secrets/wallet.dat"},
                    "body": "SECRET_PROMPT_TEXT_MUST_NOT_LEAK",
                },
                {
                    "session_id": "ub-1",
                    "agent": "custom",
                    "cwd": str(proj_dir),
                    "state": "working",
                    "tool_name": "bash",
                    "tool_input": {"command": bash_cmd},
                },
            ]
            for raw_ev in ub_payloads:
                norm = universal_bridge.normalize_event(raw_ev, privacy=privacy)
                assert norm.get("model", "") == "", f"universal_bridge leaked model: {norm}"
                _assert_no_leaks(norm.get("activity", ""), "universal_bridge.normalize_event.activity")
                universal_bridge.process_event(raw_ev, profile_name="demo", privacy=privacy)
            pkts = _drain_udp(udp_sock)
            assert len(pkts) >= 4, f"Expected >=4 packets from universal_bridge, got {len(pkts)}"
            total_packets += len(pkts)
            checked_adapters.append("adapters/universal_bridge.py")

            return {
                "passed": True,
                "adapters_audited": len(checked_adapters),
                "udp_packets_verified": total_packets,
                "leaks_found": 0,
            }
        finally:
            udp_sock.close()
            for k, v in old_env.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v


# ---------------------------------------------------------------------------
# 2. Protocol v1 & v2 Compatibility + Malformed UDP Fuzzing
# ---------------------------------------------------------------------------


def _import_world_for_tests():
    _ensure_paths()
    os.environ["AGENT_WORLD_MAP"] = str(ROOT / "tools" / "demo_map.json")
    os.environ["AGENT_WORLD_PROFILE"] = "demo"
    os.environ.pop("AGENT_WORLD_THEME", None)
    import world  # noqa: E402

    world.refresh_map(time.time())
    for st in world.streets.values():
        st.rebuild_from_map()
    return world


def run_protocol_and_fuzz(world) -> dict:
    with world.sessions_lock:
        world.sessions.clear()
    world.TRANSITIONS.cancel()
    world.WEATHER.condition = "clear"
    world.SKY.forced_elevation = 30.0
    world.DEBUG_OVERLAY = False

    now = 1800000000.0 + 41.0
    dt = 0.05

    # Legacy v1 payloads (no v, agent, model, interaction)
    v1_messages = [
        {
            "sid": "v1_alpha",
            "project": "agent-world",
            "path": ["agent-world", "pi", "world.py"],
            "file": True,
            "activity": "reads world.py",
            "state": "working",
            "action": "edit",
            "room": [["world.py", "code"], ["rooms.py", "code"]],
        },
        {
            "sid": "v1_beta",
            "project": "cinema",
            "path": ["cinema"],
            "activity": "waiting for user",
            "state": "waiting",
        },
        {
            "sid": "v1_gamma",
            "project": "vault",
            "path": ["vault"],
            "activity": "step failed",
            "state": "error",
        },
        {
            "sid": "v1_alpha",
            "project": "agent-world",
            "path": ["agent-world"],
            "activity": "done",
            "state": "done",
        },
    ]
    for msg in v1_messages:
        world.apply_message(msg)

    assert "v1_alpha" in world.sessions
    assert world.sessions["v1_alpha"].agent == "claude"
    assert world.sessions["v1_alpha"].interaction == "done"
    assert world.sessions["v1_beta"].interaction == "wait"
    assert world.sessions["v1_gamma"].interaction == "error"

    for i in range(10):
        frame = world.render(now + i * dt, dt)
        assert isinstance(frame, Image.Image) and frame.size == (480, 320) and frame.mode == "RGB"

    world.apply_message({"sid": "v1_alpha", "state": "end"})
    assert "v1_alpha" not in world.sessions

    # 50 malformed / adversarial payloads
    fuzz_payloads = [
        {},  # 1: empty dict
        {"sid": None, "state": None, "path": None, "activity": None, "project": None},  # 2: all None
        {"sid": 12345, "state": 999, "agent": 42, "model": 3.14},  # 3: numeric primitives
        {"sid": "fuzz-path-1", "path": "not-a-list", "state": "working"},  # 4: path str
        {"sid": "fuzz-path-2", "path": 12345, "state": "working"},  # 5: path int
        {"sid": "fuzz-path-3", "path": {"a": "b"}, "state": "working"},  # 6: path dict
        {"sid": "fuzz-path-4", "path": [1, None, {"x": 1}, ["nested"]], "state": "working"},  # 7: path bad items
        {"sid": "fuzz-path-5", "path": [], "file": True, "state": "working"},  # 8: empty path + file=True
        {"sid": "fuzz-path-6", "path": ["", "   "], "file": True, "state": "working"},  # 9: blank segments
        {"sid": "fuzz-path-7", "path": [f"seg-{i}" for i in range(40)], "state": "working"},  # 10: deep path
        {"sid": "fuzz-sig-1", "signals": "commit", "state": "working"},  # 11: signals str
        {"sid": "fuzz-sig-2", "signals": 42, "state": "working"},  # 12: signals int
        {"sid": "fuzz-sig-3", "signals": {"commit": True}, "state": "working"},  # 13: signals dict
        {"sid": "fuzz-sig-4", "signals": [None, 123, {"x": 1}, "unknown_sig"], "state": "working"},  # 14: signals junk
        {"sid": "fuzz-sig-5", "event": "signal", "signals": "not-a-list"},  # 15: signal event bad signals
        {"sid": "fuzz-sig-6", "event": "signal", "signals": None},  # 16: signal event None
        {"sid": "no-such-sid", "event": "signal", "signals": ["commit", "tests_fail"]},  # 17: signal unknown sid
        {"sid": "fuzz-room-1", "path": ["agent-world", "pi", "a.py"], "file": True, "room": "bad"},  # 18: room str
        {"sid": "fuzz-room-2", "path": ["agent-world", "pi", "a.py"], "file": True, "room": 123},  # 19: room int
        {"sid": "fuzz-room-3", "path": ["agent-world", "pi", "a.py"], "file": True, "room": {"a": 1}},  # 20: room dict
        {  # 21: room malformed items
            "sid": "fuzz-room-4",
            "path": ["agent-world", "pi", "a.py"],
            "file": True,
            "room": [123, "bad", ["only_one"], ["a", "b", "c"], [None, 42], ["ok.py", "code"]],
        },
        {"sid": "fuzz-room-5", "path": ["agent-world", "pi", "a.py"], "file": True, "room": []},  # 22: empty room
        {"sid": "fuzz-hlp-1", "event": "helper_start", "helper": None},  # 23: helper None on existing/new
        {"sid": "fuzz-path-1", "event": "helper_start", "helper": 123, "kind": ["bad"], "tool_class": {"k": 1}, "path": "bad"},  # 24
        {"sid": "fuzz-path-1", "event": "helper_activity", "helper": "h" * 500, "kind": 99, "tool_class": 88, "path": [1, 2]},  # 25
        {"sid": "fuzz-path-1", "event": "helper_stop", "helper": {"id": 1}},  # 26: helper dict
        {"sid": "fuzz-hlp-2", "helper": "not-a-dict", "state": "working"},  # 27: helper field without helper event
        {"sid": "fuzz-hlp-3", "event": ["helper_start"], "state": "working"},  # 28: unhashable event list
        {"sid": "fuzz-chg-1", "event": "change", "created": [], "removed": []},  # 29: empty change
        {  # 30: malformed change entries
            "sid": "fuzz-chg-2",
            "event": "change",
            "created": ["bad", 123, [1, 2, 3], [["only_one"], "file", "code"]],
            "removed": ["bad", 123, ["only_one"]],
        },
        {  # 31: overly long strings
            "v": 2,
            "sid": "S" * 5000,
            "agent": "A" * 5000,
            "model": "M" * 5000,
            "project": "P" * 5000,
            "activity": "X" * 10000,
            "path": ["D" * 3000, "F" * 3000],
            "file": True,
            "state": "working",
        },
        {  # 32: weird unicode + control chars
            "v": 2,
            "sid": "u-\x00\n\t",
            "agent": "claude",
            "model": "m-\u202e\u0301",
            "project": "proj-\x00-\u202e",
            "activity": "🔥🚀\x00\r\n\t日本語テスト e\u0301\u0327",
            "path": ["workspace", "file-\x00-\u202e.py"],
            "file": True,
            "state": "working",
        },
        {"sid": "fuzz-unk-1", "agent": "unknown-llm-9000", "state": "exploding", "interaction": "dancing", "action": "backflip"},  # 33
        {"sid": "fuzz-unk-2", "agent": "", "state": "", "interaction": "", "action": ""},  # 34
        {"sid": "fuzz-unk-3", "agent": "   ", "model": "   ", "state": 42, "interaction": 123, "action": ["edit"]},  # 35
        {"sid": "fuzz-v", "v": "999", "state": "working", "activity": "v str"},  # 36
        {"sid": "fuzz-v2", "v": -1, "state": "idle", "activity": "v neg"},  # 37
        {"sid": "fuzz-file", "file": "yes", "path": ["agent-world", "README.md"], "state": "working"},  # 38
        {"sid": "fuzz-act", "state": "working", "action": "edit", "interaction": "invalid_inter"},  # 39
        {"sid": "fuzz-act2", "state": "working", "action": "think", "interaction": None},  # 40
        {"sid": "fuzz-wait", "state": "waiting", "activity": "needs input", "path": ["gallery"]},  # 41
        {"sid": "fuzz-err", "state": "error", "activity": "boom", "signals": ["tests_fail", "tests_fail", "commit"]},  # 42
        {"sid": "fuzz-done", "state": "done", "activity": "ok"},  # 43
        {"sid": "fuzz-end-missing", "state": "end"},  # 44: end for nonexistent sid
        {"sid": "fuzz-done", "state": "end"},  # 45: end for existing sid
        {"sid": "fuzz-rtl", "project": "\u202eabc", "activity": "\u200b\u200d\ufeff", "state": "working"},  # 46
        {"sid": "fuzz-room-huge", "path": ["agent-world", "pi", "x.py"], "file": True, "room": [[f"f{i}.py", "code"] for i in range(60)]},  # 47
        {"sid": "fuzz-sig-many", "state": "working", "signals": ["commit", "push", "tests_ok", "tests_fail", "commit", "push"]},  # 48
        {"sid": "fuzz-path-1", "event": "helper_start", "helper": "h1", "kind": "unknown-kind", "tool_class": "laser"},  # 49
        {"sid": "fuzz-unicode-agent", "agent": "🤖", "model": "🧠" * 30, "state": "working", "activity": "✨" * 100},  # 50
    ]
    assert len(fuzz_payloads) == 50

    for idx, payload in enumerate(fuzz_payloads, start=1):
        try:
            world.apply_message(payload)
        except Exception as exc:
            raise AssertionError(f"Fuzz payload #{idx} raised {type(exc).__name__}: {exc} | payload={payload!r}") from exc

    # Verify render() still works cleanly after all 50 adversarial payloads
    for i in range(5):
        frame = world.render(now + 2.0 + i * dt, dt)
        assert isinstance(frame, Image.Image) and frame.size == (480, 320) and frame.mode == "RGB"

    with world.sessions_lock:
        world.sessions.clear()

    return {
        "passed": True,
        "v1_messages_tested": len(v1_messages),
        "fuzz_payloads_tested": len(fuzz_payloads),
        "uncaught_exceptions": 0,
    }


# ---------------------------------------------------------------------------
# 3. Engine Functional Tests
# ---------------------------------------------------------------------------


def run_engine_tests(world) -> dict:
    import output
    import rooms
    import transitions

    now = 1800000000.0 + 50.0

    # 3a. All 10 room archetypes from tools/demo_map.json
    archetype_cases = [
        (("agent-world",), "project"),
        (("gallery",), "gallery"),
        (("cinema",), "cinema"),
        (("library",), "library"),
        (("music",), "music"),
        (("Downloads",), "market"),
        (("studio-3d",), "studio"),
        (("agent-world", "node_modules"), "warehouse"),
        (("vault",), "vault"),
        (("workspace",), "folder"),
    ]
    for path, expected in archetype_cases:
        style = rooms.resolve_room_style(path, world.WORLD_MAP)
        assert style.archetype == expected, f"{path} resolved to {style.archetype!r}, expected {expected!r}"
        rm = world.room_at(path)
        bg = rm.backdrop(0, now=now)
        rm.draw_foreground(bg, 0, None, now, interaction="edit", avatar_x=200)
        assert bg.size == (480, 320)

    # 3b. All 5 semantic subfolder roles
    role_cases = [
        (("agent-world", "pi"), "core"),
        (("agent-world", "tests"), "tests"),
        (("agent-world", "docs"), "docs"),
        (("agent-world", "assets"), "assets"),
        (("agent-world", "adapters"), "ops"),
    ]
    for path, expected_role in role_cases:
        style = rooms.resolve_room_style(path, world.WORLD_MAP)
        assert style.role == expected_role, f"{path} role={style.role!r}, expected {expected_role!r}"
        assert style.floor_label == "F2"

    attic_style = rooms.resolve_room_style(("workspace", "deep-lab", "level-3", "attic"), world.WORLD_MAP)
    assert attic_style.depth == 4 and attic_style.floor_label == "F4" and attic_style.has_skylight

    # 3c. Multi-agent sessions coexist, track trails, and render FlatView & IsometricView
    with world.sessions_lock:
        world.sessions.clear()

    trail_moves = [
        ("s-cld", "claude", "sonnet-4.6", ["workspace"], ["agent-world", "pi"]),
        ("s-gem", "gemini", "gemini-2.5-pro", ["library"], ["gallery"]),
        ("s-cdx", "codex", "gpt-5", ["music"], ["cinema"]),
        ("s-opc", "opencode", "qwen2.5-coder", ["studio-3d"], ["Downloads"]),
    ]
    for sid, agent, model, first_path, second_path in trail_moves:
        world.apply_message(
            {
                "v": 2,
                "sid": sid,
                "agent": agent,
                "model": model,
                "project": first_path[0],
                "path": first_path,
                "state": "working",
                "activity": "exploring",
                "interaction": "read",
            }
        )
        world.apply_message(
            {
                "v": 2,
                "sid": sid,
                "agent": agent,
                "model": model,
                "project": second_path[0],
                "path": second_path,
                "state": "working",
                "activity": "editing",
                "interaction": "edit",
            }
        )

    assert len(world.sessions) == 4
    for sid, _, _, first_path, second_path in trail_moves:
        sess = world.sessions[sid]
        assert sess.trail == [(first_path[0],), (second_path[0],)], f"Unexpected trail for {sid}: {sess.trail}"

    map_agents = world._build_map_agents(list(world.sessions.values()), time.time())
    assert len(map_agents) == 4
    flat_img = world.CITY_VIEW.render_flat(("agent-world", "pi"), now, agents=map_agents)
    iso_img = world.CITY_VIEW.render_iso(("agent-world", "pi"), now, agents=map_agents)
    assert isinstance(flat_img, Image.Image) and flat_img.size == (480, 320)
    assert isinstance(iso_img, Image.Image) and iso_img.size == (480, 320)

    # 3d. Door / screen transitions complete closing -> midpoint -> opening -> idle
    tc = transitions.TransitionController()
    base_frame = Image.new("RGB", (480, 320), (20, 24, 40))
    transition_kinds = ("iris", "shutter", "elevator", "teleport", "focus")
    for kind in transition_kinds:
        midpoint_hits = []
        observed_states = []
        tc.start(
            kind,
            center_x=240,
            center_y=210,
            accent=(245, 78, 0),
            label="F1 → F3" if kind == "elevator" else "CLD · demo",
            on_midpoint=lambda hits=midpoint_hits: hits.append(1),
        )
        assert tc.state == "closing" and tc.active
        observed_states.append(tc.state)
        for _ in range(60):
            out = tc.apply(base_frame)
            assert out.size == (480, 320)
            tc.update(0.02)
            if tc.state != observed_states[-1]:
                observed_states.append(tc.state)
            if not tc.active:
                break
        assert tc.state == "idle" and not tc.active, f"Transition {kind} stuck in {tc.state}"
        assert len(midpoint_hits) == 1, f"Transition {kind} midpoint fired {len(midpoint_hits)} times"
        assert observed_states == ["closing", "opening", "idle"], f"{kind} states={observed_states}"

    # 3e. output.py (NullWriter and MjpegWriter on ephemeral port 0)
    null_w = output.NullWriter()
    sample = Image.new("RGB", (480, 320), (30, 120, 200))
    for _ in range(5):
        null_w.show(sample)
    assert null_w.frame_count == 5
    null_w.close()

    mjpeg_w = output.MjpegWriter(host="127.0.0.1", port=0, width=480, height=320)
    try:
        assert mjpeg_w.port > 0
        with urllib.request.urlopen(f"http://127.0.0.1:{mjpeg_w.port}/", timeout=5) as resp:
            assert resp.status == 200
            html = resp.read().decode("utf-8")
            assert "agent_world" in html and "/stream.mjpg" in html

        try:
            urllib.request.urlopen(f"http://127.0.0.1:{mjpeg_w.port}/frame.png", timeout=5)
            raise AssertionError("Expected HTTP 503 before first frame")
        except urllib.error.HTTPError as err:
            assert err.code == 503

        mjpeg_w.show(sample)
        with urllib.request.urlopen(f"http://127.0.0.1:{mjpeg_w.port}/frame.png", timeout=5) as resp:
            assert resp.status == 200
            assert resp.headers.get("Content-Type") == "image/png"
            png_bytes = resp.read()
            assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    finally:
        mjpeg_w.close()

    with world.sessions_lock:
        world.sessions.clear()

    return {
        "passed": True,
        "archetypes_verified": len(archetype_cases),
        "subfolder_roles_verified": len(role_cases),
        "transitions_verified": list(transition_kinds),
        "city_views_verified": ["FlatView", "IsometricView"],
        "output_backends_verified": ["NullWriter", "MjpegWriter"],
    }


# ---------------------------------------------------------------------------
# 4. Performance Benchmarks (480x320, 100 frames each)
# ---------------------------------------------------------------------------


def _measure_frames(render_fn, frames: int = 100, warmup: int = 5) -> dict:
    for i in range(warmup):
        img = render_fn(i)
        assert isinstance(img, Image.Image) and img.size == (480, 320)

    samples_ms: list[float] = []
    t_total_start = time.perf_counter()
    for i in range(frames):
        t0 = time.perf_counter()
        img = render_fn(warmup + i)
        t1 = time.perf_counter()
        assert isinstance(img, Image.Image) and img.size == (480, 320)
        samples_ms.append((t1 - t0) * 1000.0)
    total_ms = (time.perf_counter() - t_total_start) * 1000.0

    mean_ms = statistics.mean(samples_ms)
    sorted_ms = sorted(samples_ms)
    p95_idx = min(len(sorted_ms) - 1, int(0.95 * len(sorted_ms)))
    p95_ms = sorted_ms[p95_idx]
    pi4_scale = 4.0  # Conservative x86-to-Raspberry Pi 4 (Cortex-A72) single-core factor
    pi4_est_ms = mean_ms * pi4_scale
    budget_ms = 50.0  # 20 FPS frame budget
    headroom_ms = budget_ms - pi4_est_ms
    headroom_pct = (headroom_ms / budget_ms) * 100.0

    return {
        "frames": frames,
        "resolution": "480x320",
        "total_ms": round(total_ms, 2),
        "ms_per_frame": round(mean_ms, 3),
        "min_ms": round(min(samples_ms), 3),
        "p95_ms": round(p95_ms, 3),
        "max_ms": round(max(samples_ms), 3),
        "host_fps": round(1000.0 / mean_ms, 1) if mean_ms > 0 else 0.0,
        "pi4_scale_factor": pi4_scale,
        "pi4_est_ms_per_frame": round(pi4_est_ms, 3),
        "pi4_budget_ms_at_20fps": budget_ms,
        "pi4_headroom_ms": round(headroom_ms, 2),
        "pi4_headroom_pct": round(headroom_pct, 1),
    }


def run_benchmarks(world) -> dict:
    dt = 0.05
    base_now = time.time()

    def _reset_world():
        with world.sessions_lock:
            world.sessions.clear()
        world.TRANSITIONS.cancel()
        world.DOORS.doors.clear() if hasattr(world.DOORS, "doors") else None
        world.DEBUG_OVERLAY = False
        world.WEATHER.condition = "clear"
        world.SKY.forced_elevation = 30.0

    # Benchmark 1: Street active (1 agent, clear day)
    _reset_world()
    world.apply_message(
        {
            "v": 2,
            "sid": "bench-street",
            "agent": "claude",
            "model": "sonnet-4.6",
            "project": "agent-world",
            "path": ["agent-world"],
            "state": "working",
            "activity": "explores agent-world",
            "interaction": "search",
        }
    )
    sess1 = world.sessions["bench-street"]
    sess1.avatar.street = ()
    sess1.avatar.x = world.street_at(()).lot_x("agent-world")
    sess1.avatar.moving = False

    def _bench1(i: int):
        t = base_now + i * dt
        sess1.updated_at = t
        return world.render(t, dt)

    b1 = _measure_frames(_bench1, frames=100)

    # Benchmark 2: Styled room (project/pi) night + rain + edit interaction
    _reset_world()
    world.WEATHER.condition = "rain"
    world.SKY.forced_elevation = -20.0
    world.apply_message(
        {
            "v": 2,
            "sid": "bench-room",
            "agent": "claude",
            "model": "sonnet-4.6",
            "project": "agent-world",
            "path": ["agent-world", "pi", "world.py"],
            "file": True,
            "state": "working",
            "action": "edit",
            "interaction": "edit",
            "activity": "edits world.py",
            "room": [["world.py", "code"], ["rooms.py", "code"], ["transitions.py", "code"], ["citymap.py", "code"]],
        }
    )
    sess2 = world.sessions["bench-room"]
    room_pi = world.room_at(("agent-world", "pi"))
    sess2.avatar.street = ("agent-world", "pi")
    sess2.avatar.x = room_pi.lot_x("world.py") - world.STAND_BESIDE
    sess2.avatar.facing = 1
    sess2.avatar.moving = False
    sess2.avatar.enter_left = -1.0
    world.TRANSITIONS.cancel()

    def _bench2(i: int):
        t = base_now + 20.0 + i * dt
        sess2.updated_at = t
        return world.render(t, dt)

    b2 = _measure_frames(_bench2, frames=100)

    # Benchmark 3: Heavy multi-agent stress test (3 agents + 2 subagent helpers + rain + active door transition + AGENT_WORLD_DEBUG=1)
    _reset_world()
    world.WEATHER.condition = "rain"
    world.SKY.forced_elevation = -20.0
    world.DEBUG_OVERLAY = True

    stress_agents = [
        ("stress-1", "claude", "sonnet-4.6", "agent-world", "editing code"),
        ("stress-2", "gemini", "gemini-2.5-pro", "gallery", "reading assets"),
        ("stress-3", "codex", "gpt-5", "cinema", "running tests"),
    ]
    base_x = world.street_at(()).lot_x("agent-world")
    for idx, (sid, agent, model, proj, act) in enumerate(stress_agents):
        world.apply_message(
            {
                "v": 2,
                "sid": sid,
                "agent": agent,
                "model": model,
                "project": proj,
                "path": [proj],
                "state": "working",
                "activity": act,
                "interaction": "work",
            }
        )
        s = world.sessions[sid]
        s.avatar.street = ()
        s.avatar.x = base_x + idx * 36
        s.avatar.moving = False

    world.apply_message(
        {"v": 2, "sid": "stress-1", "event": "helper_start", "helper": "hlp-explore", "kind": "Explore", "path": ["agent-world"]}
    )
    world.apply_message(
        {"v": 2, "sid": "stress-1", "event": "helper_start", "helper": "hlp-plan", "kind": "Plan", "path": ["agent-world"]}
    )
    world.TRANSITIONS.cancel()

    def _bench3(i: int):
        t = base_now + 40.0 + i * dt
        for sid, _, _, _, _ in stress_agents:
            world.sessions[sid].updated_at = t
        if not world.TRANSITIONS.active:
            world.TRANSITIONS.start("shutter", center_x=240, center_y=230, accent=(245, 78, 0))
            world.DOORS.open_door(((), "agent-world"), style="sliding", light_color=(120, 220, 255), hold=0.8)
        return world.render(t, dt)

    b3 = _measure_frames(_bench3, frames=100)
    world.DEBUG_OVERLAY = False

    # Benchmark 4: City Map FlatView & IsometricView with 4 active agents
    _reset_world()
    map_agent_specs = [
        ("map-1", "claude", "sonnet-4.6", ["workspace"], ["agent-world", "pi"]),
        ("map-2", "gemini", "gemini-2.5-pro", ["library"], ["gallery"]),
        ("map-3", "codex", "gpt-5", ["music"], ["cinema"]),
        ("map-4", "hermes", "qwen3-32b", ["studio-3d"], ["Downloads"]),
    ]
    for sid, agent, model, p1, p2 in map_agent_specs:
        world.apply_message({"v": 2, "sid": sid, "agent": agent, "model": model, "project": p1[0], "path": p1, "state": "working", "activity": "scan"})
        world.apply_message({"v": 2, "sid": sid, "agent": agent, "model": model, "project": p2[0], "path": p2, "state": "working", "activity": "edit"})

    map_agents = world._build_map_agents(list(world.sessions.values()), base_now + 60.0)
    b4_flat = _measure_frames(
        lambda i: world.CITY_VIEW.render_flat(("agent-world", "pi"), base_now + 60.0 + i * dt, agents=map_agents),
        frames=100,
    )
    b4_iso = _measure_frames(
        lambda i: world.CITY_VIEW.render_iso(("agent-world", "pi"), base_now + 60.0 + i * dt, agents=map_agents),
        frames=100,
    )

    _reset_world()

    return {
        "benchmark_1_street_active": b1,
        "benchmark_2_room_pi_night_rain_edit": b2,
        "benchmark_3_heavy_multi_agent_stress": b3,
        "benchmark_4_citymap_flat_4_agents": b4_flat,
        "benchmark_4_citymap_iso_4_agents": b4_iso,
    }


def _save_benchmarks(benchmarks: dict, summary: dict) -> None:
    DOCS_LOG_DIR.mkdir(parents=True, exist_ok=True)
    payload = {
        "version": "0.1.0",
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "environment": {
            "python": platform.python_version(),
            "platform": platform.platform(),
            "machine": platform.machine(),
            "target_resolution": "480x320",
            "target_fps": 20,
            "target_frame_budget_ms": 50.0,
        },
        "checks": summary,
        "benchmarks": benchmarks,
    }
    BENCHMARK_OUT.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _print_summary(privacy_res: dict, fuzz_res: dict, engine_res: dict, benchmarks: dict) -> None:
    print("=" * 78)
    print("agent_world v0.1.0 — Automated Verification & Benchmark Suite")
    print("=" * 78)
    print(
        f"[PASS] 1. Cross-Adapter Privacy Audit   : "
        f"{privacy_res['adapters_audited']} adapters/modules, "
        f"{privacy_res['udp_packets_verified']} UDP packets, 0 leaks"
    )
    print(
        f"[PASS] 2. Protocol v1/v2 & Fuzzing      : "
        f"{fuzz_res['v1_messages_tested']} v1 msgs, "
        f"{fuzz_res['fuzz_payloads_tested']} adversarial payloads, 0 exceptions"
    )
    print(
        f"[PASS] 3. Engine Functional Tests       : "
        f"{engine_res['archetypes_verified']} archetypes, "
        f"{engine_res['subfolder_roles_verified']} roles, "
        f"{len(engine_res['transitions_verified'])} transitions, "
        f"Flat+Iso, Null+MjpegWriter"
    )
    print("-" * 78)
    print(f"{'Benchmark (480x320, 100 frames)':<40} {'ms/f':>8} {'p95':>8} {'Pi4 est':>9} {'Headroom':>10}")
    print("-" * 78)
    labels = [
        ("benchmark_1_street_active", "1. Street active (1 agent, clear day)"),
        ("benchmark_2_room_pi_night_rain_edit", "2. Room project/pi (night+rain+edit)"),
        ("benchmark_3_heavy_multi_agent_stress", "3. Stress (3 ag+2 hlp+rain+door+dbg)"),
        ("benchmark_4_citymap_flat_4_agents", "4a. CityMap FlatView (4 agents)"),
        ("benchmark_4_citymap_iso_4_agents", "4b. CityMap IsometricView (4 agents)"),
    ]
    for key, label in labels:
        b = benchmarks[key]
        print(
            f"{label:<40} {b['ms_per_frame']:>7.2f}ms {b['p95_ms']:>7.2f}ms "
            f"{b['pi4_est_ms_per_frame']:>8.2f}ms {b['pi4_headroom_pct']:>8.1f}%"
        )
    print("-" * 78)
    print(f"Benchmark JSON saved to: {BENCHMARK_OUT}")


def main() -> int:
    try:
        privacy_res = run_privacy_audit()
        world = _import_world_for_tests()
        fuzz_res = run_protocol_and_fuzz(world)
        engine_res = run_engine_tests(world)
        benchmarks = run_benchmarks(world)
        _save_benchmarks(
            benchmarks,
            {
                "privacy_audit": privacy_res,
                "protocol_and_fuzz": fuzz_res,
                "engine_functional": engine_res,
            },
        )
        _print_summary(privacy_res, fuzz_res, engine_res, benchmarks)
        return 0
    except Exception as exc:
        print(f"[FAIL] {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
