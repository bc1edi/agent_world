#!/usr/bin/env python3
"""Optional OpenClaw Gateway WebSocket bridge for agent_world.

Subscribes to OpenClaw Gateway (default ws://127.0.0.1:18789) using Python stdlib
RFC 6455 sockets, reconnects with exponential backoff, and translates tool/turn
lifecycle events into Protocol v2 via adapters/openclaw/bridge.py without ever
reading or forwarding message content.
"""
import argparse
import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import sys
import time
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from bridge import handle_payload  # noqa: E402

DEFAULT_GATEWAY_URL = os.environ.get("OPENCLAW_GATEWAY_URL", "ws://127.0.0.1:18789")
PROFILE_NAME = os.environ.get("AGENT_WORLD_PROFILE") or None
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

MAX_FRAME_BYTES = 1024 * 1024
BACKOFF_INITIAL = 1.0
BACKOFF_MAX = 60.0


class _StdlibWebSocket:
    """Minimal RFC 6455 client over Python stdlib sockets (text/ping/close frames)."""

    def __init__(self, url, timeout=15.0):
        parsed = urlparse(url)
        if parsed.scheme not in ("ws", "wss"):
            raise ValueError(f"Unsupported WebSocket scheme: {parsed.scheme}")
        self.host = parsed.hostname or "127.0.0.1"
        self.port = parsed.port or (443 if parsed.scheme == "wss" else 80)
        self.path = parsed.path or "/"
        if parsed.query:
            self.path = f"{self.path}?{parsed.query}"
        self.use_tls = parsed.scheme == "wss"
        self.timeout = timeout
        self.sock = None
        self._buf = bytearray()

    def connect(self):
        raw = socket.create_connection((self.host, self.port), timeout=self.timeout)
        if self.use_tls:
            ctx = ssl.create_default_context()
            raw = ctx.wrap_socket(raw, server_hostname=self.host)
        raw.settimeout(self.timeout)
        self.sock = raw

        key = base64.b64encode(os.urandom(16)).decode("ascii")
        host_header = f"{self.host}:{self.port}"
        request = (
            f"GET {self.path} HTTP/1.1\r\n"
            f"Host: {host_header}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        ).encode("ascii")
        self.sock.sendall(request)

        header_bytes = self._read_until(b"\r\n\r\n", limit=16384)
        header_text = header_bytes.decode("latin-1")
        lines = header_text.split("\r\n")
        if not lines or "101" not in lines[0]:
            raise ConnectionError(f"WebSocket handshake failed: {lines[0] if lines else 'empty'}")
        expected_accept = base64.b64encode(hashlib.sha1((key + WS_GUID).encode("ascii")).digest()).decode("ascii")
        headers = {}
        for line in lines[1:]:
            if ":" in line:
                k, v = line.split(":", 1)
                headers[k.strip().lower()] = v.strip()
        if headers.get("sec-websocket-accept") != expected_accept:
            raise ConnectionError("Invalid Sec-WebSocket-Accept header")

    def _read_until(self, marker, limit=65536):
        while marker not in self._buf:
            if len(self._buf) > limit:
                raise ConnectionError("WebSocket header too large")
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("WebSocket closed during handshake")
            self._buf.extend(chunk)
        idx = self._buf.index(marker) + len(marker)
        out = bytes(self._buf[:idx])
        del self._buf[:idx]
        return out

    def _read_exact(self, n):
        while len(self._buf) < n:
            chunk = self.sock.recv(max(4096, n - len(self._buf)))
            if not chunk:
                raise ConnectionError("WebSocket connection closed")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _send_frame(self, opcode, payload_bytes):
        first_byte = 0x80 | (opcode & 0x0F)
        length = len(payload_bytes)
        mask_key = os.urandom(4)
        header = bytearray([first_byte])
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask_key)
        masked = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload_bytes))
        self.sock.sendall(bytes(header) + masked)

    def send_text(self, text):
        self._send_frame(0x1, text.encode("utf-8"))

    def recv_text(self):
        chunks = []
        while True:
            b1, b2 = self._read_exact(2)
            fin = bool(b1 & 0x80)
            opcode = b1 & 0x0F
            masked = bool(b2 & 0x80)
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack("!H", self._read_exact(2))[0]
            elif length == 127:
                length = struct.unpack("!Q", self._read_exact(8))[0]
            if length > MAX_FRAME_BYTES:
                raise ConnectionError("WebSocket frame exceeds limit")
            mask_key = self._read_exact(4) if masked else None
            data = self._read_exact(length) if length else b""
            if mask_key:
                data = bytes(b ^ mask_key[i % 4] for i, b in enumerate(data))

            if opcode == 0x8:  # Close
                try:
                    self._send_frame(0x8, b"")
                except OSError:
                    pass
                return None
            if opcode == 0x9:  # Ping
                self._send_frame(0xA, data)
                continue
            if opcode == 0xA:  # Pong
                continue
            if opcode in (0x1, 0x0):
                chunks.append(data)
                if fin:
                    return b"".join(chunks).decode("utf-8", errors="replace")

    def close(self):
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None


def _safe_tool_args(raw_args):
    if not isinstance(raw_args, dict):
        return {}
    safe = {}
    for key in ("file_path", "filePath", "path", "command", "cmd", "kind"):
        val = raw_args.get(key)
        if isinstance(val, str) and val.strip():
            safe[key] = val.strip()
    return safe


def translate_gateway_frame(frame, default_cwd=None):
    """Extract metadata-only bridge payloads from one OpenClaw Gateway JSON frame.

    Never reads assistant message text, chat text, or tool output text.
    """
    if not isinstance(frame, dict):
        return None
    if frame.get("type") != "event":
        return None

    ev_name = frame.get("event")
    payload = frame.get("payload")
    if not isinstance(payload, dict):
        return None

    cwd = payload.get("workspaceDir") or payload.get("cwd") or default_cwd or os.getcwd()
    sid = str(payload.get("sessionKey") or payload.get("sessionId") or payload.get("runId") or "default")
    model = payload.get("model") if isinstance(payload.get("model"), str) else ""

    if ev_name == "agent":
        stream = payload.get("stream")
        data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
        phase = str(data.get("phase") or "").strip().lower()

        if stream == "lifecycle":
            mapped = {"start": "turn:start", "end": "turn:end", "error": "turn:error"}.get(phase)
            if mapped:
                return {"event": mapped, "session_id": sid, "cwd": cwd, "model": model}
            return None

        if stream == "compaction":
            mapped = {"start": "session:compact:before", "end": "session:compact:after"}.get(phase)
            if mapped:
                return {"event": mapped, "session_id": sid, "cwd": cwd, "model": model}
            return None

        if stream == "tool":
            tool_name = str(data.get("name") or data.get("tool") or "")
            if not tool_name:
                return None
            safe_args = _safe_tool_args(data.get("args") or data.get("input"))
            call_id = str(data.get("toolCallId") or data.get("callId") or "")
            if phase == "start":
                return {
                    "event": "tool:before",
                    "session_id": sid,
                    "cwd": cwd,
                    "model": model,
                    "tool": tool_name,
                    "args": safe_args,
                    "call_id": call_id,
                }
            if phase in ("result", "end", "error"):
                return {
                    "event": "tool:after",
                    "session_id": sid,
                    "cwd": cwd,
                    "model": model,
                    "tool": tool_name,
                    "args": safe_args,
                    "call_id": call_id,
                    "error": bool(data.get("isError")) or phase == "error",
                }
        return None

    if ev_name == "chat":
        state = str(payload.get("state") or "").strip().lower()
        mapped = {"final": "turn:end", "aborted": "command:stop", "error": "turn:error"}.get(state)
        if mapped:
            return {"event": mapped, "session_id": sid, "cwd": cwd, "model": model}
        return None

    if ev_name in (
        "message:received",
        "message:sent",
        "command:new",
        "command:reset",
        "command:stop",
        "session:compact:before",
        "session:compact:after",
        "agent:bootstrap",
        "tool:before",
        "tool:after",
    ):
        return {
            "event": ev_name,
            "session_id": sid,
            "cwd": cwd,
            "model": model,
            "tool": str(payload.get("tool") or payload.get("name") or ""),
            "args": _safe_tool_args(payload.get("args")),
            "error": bool(payload.get("error")),
        }

    return None


def _connect_request(req_id="aw-connect"):
    params = {
        "minProtocol": 3,
        "maxProtocol": 3,
        "client": {
            "id": "agent-world",
            "version": "0.1.0",
            "platform": sys.platform,
            "mode": "backend",
        },
        "role": "operator",
        "scopes": ["operator.read"],
    }
    token = os.environ.get("OPENCLAW_GATEWAY_TOKEN")
    if token:
        params["auth"] = {"token": token}
    return {"type": "req", "id": req_id, "method": "connect", "params": params}


def run_loop(url, profile_name=PROFILE_NAME, verbose=False):
    backoff = BACKOFF_INITIAL
    while True:
        ws = _StdlibWebSocket(url)
        connected_at = None
        try:
            ws.connect()
            connected_at = time.monotonic()
            backoff = BACKOFF_INITIAL
            if verbose:
                print(f"[openclaw-gateway] connected to {url}", file=sys.stderr)
            sent_connect = False
            while True:
                raw = ws.recv_text()
                if raw is None:
                    break
                try:
                    frame = json.loads(raw)
                except ValueError:
                    continue
                if frame.get("type") == "event" and frame.get("event") == "connect.challenge" and not sent_connect:
                    ws.send_text(json.dumps(_connect_request()))
                    sent_connect = True
                    continue
                bridge_payload = translate_gateway_frame(frame)
                if bridge_payload:
                    handle_payload(bridge_payload, profile_name=profile_name)
        except KeyboardInterrupt:
            ws.close()
            return
        except Exception as exc:
            if verbose:
                print(f"[openclaw-gateway] disconnected ({exc}); retrying in {backoff:.1f}s", file=sys.stderr)
        finally:
            ws.close()

        if connected_at and (time.monotonic() - connected_at) > 30.0:
            backoff = BACKOFF_INITIAL
        try:
            time.sleep(backoff)
        except KeyboardInterrupt:
            return
        backoff = min(backoff * 2.0, BACKOFF_MAX)


def main():
    parser = argparse.ArgumentParser(description="OpenClaw Gateway WebSocket bridge for agent_world")
    parser.add_argument("--url", default=DEFAULT_GATEWAY_URL, help=f"Gateway WebSocket URL (default: {DEFAULT_GATEWAY_URL})")
    parser.add_argument("--verbose", action="store_true", help="Log connection status to stderr")
    args = parser.parse_args()
    run_loop(args.url, profile_name=PROFILE_NAME, verbose=args.verbose)


if __name__ == "__main__":
    main()
