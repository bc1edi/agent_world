#!/usr/bin/env python3
"""Transparent HTTP reverse proxy for local LLM servers (Ollama, llama.cpp, LM Studio, vLLM).

Forwards HTTP requests/responses (JSON, SSE, and NDJSON streaming) while emitting
strictly privacy-filtered metadata to agent_world: model name, request start,
safe tool-call metadata, completion, and HTTP errors.
"""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import http.client
import json
import os
from pathlib import Path
import queue
import signal
import sys
import threading
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "hooks"))
from world_common import (  # noqa: E402
    Privacy,
    describe_file_target,
    describe_generic_tool,
    publish,
    sanitize_agent,
    sanitize_model,
)

_HOP_BY_HOP_HEADERS = frozenset({
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
})

_SAFE_PATH_KEYS = (
    "file_path",
    "notebook_path",
    "path",
    "TargetFile",
    "AbsolutePath",
    "target_file",
    "filename",
    "file",
)

_MAX_INSPECT_BYTES = 2 * 1024 * 1024


def _clean_endpoint(path):
    return (path or "/").split("?", 1)[0]


def _safe_tool_name(name, privacy):
    if not isinstance(name, str):
        return ""
    cleaned = "".join(ch for ch in name.strip() if ch.isprintable() and ch not in "\r\n\t")[:64]
    if not cleaned:
        return ""
    if privacy.looks_like_token(cleaned) or privacy.is_secret_name(cleaned):
        return "tool"
    return cleaned


def _safe_tool_input(raw_args):
    if isinstance(raw_args, dict):
        args_dict = raw_args
    elif isinstance(raw_args, str) and raw_args.strip():
        try:
            parsed = json.loads(raw_args)
        except ValueError:
            return {}
        if not isinstance(parsed, dict):
            return {}
        args_dict = parsed
    else:
        return {}

    for key in _SAFE_PATH_KEYS:
        val = args_dict.get(key)
        if isinstance(val, str) and val.strip():
            return {key: val.strip()}
    return {}


def _build_tool_meta(name, raw_args, privacy):
    safe_name = _safe_tool_name(name, privacy)
    if not safe_name:
        return None, ""
    safe_input = _safe_tool_input(raw_args)
    activity, raw_target, interaction = describe_generic_tool(safe_name, safe_input, privacy)
    safe_target = describe_file_target(raw_target, privacy) if raw_target else ""
    return {
        "name": safe_name,
        "interaction": interaction,
        "activity": activity,
        "target": safe_target,
    }, raw_target


def extract_request_meta(path, body_bytes, privacy=None):
    """Extract strictly safe metadata from an LLM HTTP request body."""
    privacy = privacy or Privacy()
    endpoint = _clean_endpoint(path)
    model = ""
    stream = False

    if body_bytes:
        try:
            data = json.loads(body_bytes.decode("utf-8", errors="ignore"))
        except ValueError:
            data = None
        if isinstance(data, dict):
            model = sanitize_model(data.get("model", ""), privacy)
            stream = bool(data.get("stream", False))

    return {
        "endpoint": endpoint,
        "model": model,
        "stream": stream,
    }


def _iter_response_objects(body_bytes):
    """Yield parsed JSON objects from a single JSON body, SSE stream, or NDJSON stream."""
    if not body_bytes:
        return
    text = body_bytes.decode("utf-8", errors="ignore").strip()
    if not text:
        return

    try:
        obj = json.loads(text)
    except ValueError:
        obj = None
    if isinstance(obj, dict):
        yield obj
        return

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("data:"):
            payload = line[5:].strip()
            if payload == "[DONE]":
                yield {"_sse_done": True}
                continue
            line = payload
        if not line.startswith("{"):
            continue
        try:
            chunk = json.loads(line)
        except ValueError:
            continue
        if isinstance(chunk, dict):
            yield chunk


def _extract_response_meta_internal(path, body_bytes, privacy=None):
    privacy = privacy or Privacy()
    endpoint = _clean_endpoint(path)
    model = ""
    done = False
    has_error = False

    # Preserve order for complete tool calls and accumulate delta tool calls by (choice_idx, tc_idx)
    completed_calls = []
    delta_calls = {}
    delta_order = []

    for obj in _iter_response_objects(body_bytes):
        if obj.get("_sse_done"):
            done = True
            continue

        if obj.get("model"):
            candidate = sanitize_model(obj.get("model"), privacy)
            if candidate:
                model = candidate

        if obj.get("done") is True:
            done = True

        if obj.get("error"):
            has_error = True

        # Ollama /api/chat non-streaming or final chunk
        msg = obj.get("message")
        if isinstance(msg, dict) and isinstance(msg.get("tool_calls"), list):
            for tc in msg["tool_calls"]:
                if not isinstance(tc, dict):
                    continue
                fn = tc.get("function") if isinstance(tc.get("function"), dict) else tc
                completed_calls.append((fn.get("name", ""), fn.get("arguments", {})))

        # OpenAI /api/chat/completions (non-streaming & SSE deltas)
        choices = obj.get("choices")
        if isinstance(choices, list):
            for c_idx, choice in enumerate(choices):
                if not isinstance(choice, dict):
                    continue
                if choice.get("finish_reason"):
                    done = True

                message = choice.get("message")
                if isinstance(message, dict):
                    if isinstance(message.get("tool_calls"), list):
                        for tc in message["tool_calls"]:
                            if not isinstance(tc, dict):
                                continue
                            fn = tc.get("function") if isinstance(tc.get("function"), dict) else tc
                            completed_calls.append((fn.get("name", ""), fn.get("arguments", "")))
                    elif isinstance(message.get("function_call"), dict):
                        fc = message["function_call"]
                        completed_calls.append((fc.get("name", ""), fc.get("arguments", "")))

                delta = choice.get("delta")
                if isinstance(delta, dict):
                    if isinstance(delta.get("tool_calls"), list):
                        for tc in delta["tool_calls"]:
                            if not isinstance(tc, dict):
                                continue
                            tc_idx = tc.get("index", 0)
                            key = (c_idx, tc_idx)
                            if key not in delta_calls:
                                delta_calls[key] = {"name": "", "args_parts": [], "args_dict": None}
                                delta_order.append(key)
                            entry = delta_calls[key]
                            fn = tc.get("function") if isinstance(tc.get("function"), dict) else tc
                            if isinstance(fn.get("name"), str) and fn["name"]:
                                entry["name"] += fn["name"]
                            args_piece = fn.get("arguments")
                            if isinstance(args_piece, str):
                                if sum(len(p) for p in entry["args_parts"]) < 4096:
                                    entry["args_parts"].append(args_piece)
                            elif isinstance(args_piece, dict):
                                entry["args_dict"] = args_piece
                    elif isinstance(delta.get("function_call"), dict):
                        fc = delta["function_call"]
                        key = (c_idx, "fc")
                        if key not in delta_calls:
                            delta_calls[key] = {"name": "", "args_parts": [], "args_dict": None}
                            delta_order.append(key)
                        entry = delta_calls[key]
                        if isinstance(fc.get("name"), str) and fc["name"]:
                            entry["name"] += fc["name"]
                        if isinstance(fc.get("arguments"), str):
                            if sum(len(p) for p in entry["args_parts"]) < 4096:
                                entry["args_parts"].append(fc["arguments"])

    tool_calls_out = []
    raw_targets = []
    for name, raw_args in completed_calls:
        meta, raw_target = _build_tool_meta(name, raw_args, privacy)
        if meta:
            tool_calls_out.append(meta)
            raw_targets.append(raw_target)

    for key in delta_order:
        entry = delta_calls[key]
        raw_args = entry["args_dict"] if entry["args_dict"] is not None else "".join(entry["args_parts"])
        meta, raw_target = _build_tool_meta(entry["name"], raw_args, privacy)
        if meta:
            tool_calls_out.append(meta)
            raw_targets.append(raw_target)

    return {
        "endpoint": endpoint,
        "model": model,
        "tool_calls": tool_calls_out,
        "done": done,
        "error": has_error,
    }, raw_targets


def extract_response_meta(path, body_bytes, privacy=None):
    """Extract strictly safe metadata from JSON, SSE, or NDJSON LLM responses."""
    meta, _ = _extract_response_meta_internal(path, body_bytes, privacy=privacy)
    return meta


def _parse_listen(listen_str):
    if ":" not in listen_str:
        raise ValueError(f"Invalid --listen value '{listen_str}', expected HOST:PORT")
    host, port_str = listen_str.rsplit(":", 1)
    return host or "127.0.0.1", int(port_str)


def _read_chunked_body(rfile):
    chunks = []
    while True:
        size_line = rfile.readline(65536)
        if not size_line:
            break
        size_hex = size_line.split(b";", 1)[0].strip()
        if not size_hex:
            continue
        size = int(size_hex, 16)
        if size == 0:
            while True:
                trailer = rfile.readline(65536)
                if not trailer or trailer in (b"\r\n", b"\n"):
                    break
            break
        chunks.append(rfile.read(size))
        rfile.readline(4)
    return b"".join(chunks)


class ProxyHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, RequestHandlerClass, upstream_url, agent, profile, cwd, session_id, verbose=False):
        self.upstream = urlsplit(upstream_url)
        if self.upstream.scheme not in ("http", "https") or not self.upstream.hostname:
            raise ValueError(f"Invalid --upstream URL: {upstream_url}")
        self.agent = sanitize_agent(agent)
        self.profile = profile
        self.cwd = cwd
        self.session_id = session_id
        self.verbose = verbose
        self.privacy = Privacy()
        self._event_queue = queue.Queue(maxsize=256)
        self._emitter = threading.Thread(target=self._emit_loop, name="aw-proxy-emit", daemon=True)
        self._emitter.start()
        super().__init__(server_address, RequestHandlerClass)

    def _emit_loop(self):
        while True:
            event = self._event_queue.get()
            if event is None:
                break
            publish(event, profile_name=self.profile)

    def emit_async(self, event):
        try:
            self._event_queue.put_nowait(event)
        except queue.Full:
            pass

    def server_close(self):
        try:
            self._event_queue.put_nowait(None)
        except queue.Full:
            pass
        super().server_close()


class ProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format, *args):
        if getattr(self.server, "verbose", False):
            super().log_message(format, *args)

    def _read_request_body(self):
        te = self.headers.get("Transfer-Encoding", "").lower()
        if "chunked" in te:
            return _read_chunked_body(self.rfile)
        length_header = self.headers.get("Content-Length")
        if not length_header:
            return b""
        try:
            length = int(length_header)
        except ValueError:
            return b""
        return self.rfile.read(max(0, length))

    def _forward_headers(self):
        out = {}
        for k, v in self.headers.items():
            low = k.lower()
            if low in _HOP_BY_HOP_HEADERS or low in ("host", "accept-encoding", "content-length"):
                continue
            out[k] = v
        out["Host"] = self.server.upstream.netloc
        out["Accept-Encoding"] = "identity"
        out["Connection"] = "close"
        return out

    def _emit(self, state, interaction, activity, model="", target=""):
        event = {
            "session_id": self.server.session_id,
            "agent": self.server.agent,
            "model": model,
            "cwd": self.server.cwd,
            "state": state,
            "interaction": interaction,
            "activity": activity,
        }
        if target:
            event["target"] = target
        self.server.emit_async(event)

    def _handle_proxy(self):
        body = self._read_request_body()
        req_meta = extract_request_meta(self.path, body, privacy=self.server.privacy)
        model = req_meta["model"]

        is_inference = body and req_meta["endpoint"] not in ("/", "/health", "/api/tags", "/api/ps", "/v1/models")
        if is_inference:
            self._emit("working", "think", "thinking…", model=model)

        upstream = self.server.upstream
        base_path = upstream.path.rstrip("/")
        target_path = f"{base_path}{self.path}" if self.path.startswith("/") else f"{base_path}/{self.path}"

        conn_cls = http.client.HTTPSConnection if upstream.scheme == "https" else http.client.HTTPConnection
        port = upstream.port or (443 if upstream.scheme == "https" else 80)
        conn = conn_cls(upstream.hostname, port, timeout=300)

        headers = self._forward_headers()
        if body or self.command in ("POST", "PUT", "PATCH"):
            headers["Content-Length"] = str(len(body))

        try:
            conn.request(self.command, target_path, body=body if body else None, headers=headers)
            resp = conn.getresponse()
        except Exception:
            conn.close()
            if is_inference:
                self._emit("error", "error", "upstream unavailable", model=model)
            err_body = b'{"error":"upstream unavailable"}\n'
            self.send_response(502, "Bad Gateway")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(err_body)))
            self.send_header("Connection", "close")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(err_body)
                self.wfile.flush()
            self.close_connection = True
            return

        try:
            self.send_response(resp.status, resp.reason)
            content_length = None
            for k, v in resp.getheaders():
                low = k.lower()
                if low in _HOP_BY_HOP_HEADERS:
                    continue
                if low == "content-length":
                    content_length = v
                self.send_header(k, v)

            has_body = self.command != "HEAD" and resp.status not in (204, 304)
            use_chunked = has_body and content_length is None
            if use_chunked:
                self.send_header("Transfer-Encoding", "chunked")
            self.send_header("Connection", "close")
            self.end_headers()
            self.close_connection = True

            collected = bytearray()
            line_buf = bytearray()
            seen_tools = set()

            if has_body:
                while True:
                    chunk = resp.read1(4096) if hasattr(resp, "read1") else resp.read(4096)
                    if not chunk:
                        break
                    if use_chunked:
                        self.wfile.write(f"{len(chunk):x}\r\n".encode("ascii"))
                        self.wfile.write(chunk)
                        self.wfile.write(b"\r\n")
                    else:
                        self.wfile.write(chunk)
                    self.wfile.flush()

                    if is_inference and len(collected) < _MAX_INSPECT_BYTES:
                        remaining = _MAX_INSPECT_BYTES - len(collected)
                        collected.extend(chunk[:remaining])

                    if is_inference:
                        line_buf.extend(chunk)
                        while b"\n" in line_buf:
                            raw_line, _, rest = line_buf.partition(b"\n")
                            line_buf = bytearray(rest)
                            line_meta, raw_targets = _extract_response_meta_internal(
                                self.path, raw_line, privacy=self.server.privacy
                            )
                            if line_meta["model"] and not model:
                                model = line_meta["model"]
                            for tc, raw_target in zip(line_meta["tool_calls"], raw_targets):
                                key = (tc["name"], tc["target"])
                                if key not in seen_tools:
                                    seen_tools.add(key)
                                    self._emit(
                                        "working",
                                        tc["interaction"],
                                        tc["activity"],
                                        model=model,
                                        target=raw_target,
                                    )

                if use_chunked:
                    self.wfile.write(b"0\r\n\r\n")
                    self.wfile.flush()

            if is_inference:
                resp_meta, raw_targets = _extract_response_meta_internal(
                    self.path, bytes(collected), privacy=self.server.privacy
                )
                final_model = resp_meta["model"] or model
                for tc, raw_target in zip(resp_meta["tool_calls"], raw_targets):
                    key = (tc["name"], tc["target"])
                    if key not in seen_tools:
                        seen_tools.add(key)
                        self._emit(
                            "working",
                            tc["interaction"],
                            tc["activity"],
                            model=final_model,
                            target=raw_target,
                        )
                if resp.status >= 400 or resp_meta["error"]:
                    self._emit("error", "error", f"HTTP {resp.status}", model=final_model)
                else:
                    self._emit("done", "done", "done", model=final_model)
        except (BrokenPipeError, ConnectionResetError):
            if is_inference:
                self._emit("done", "done", "done", model=model)
        finally:
            conn.close()

    do_GET = _handle_proxy
    do_POST = _handle_proxy
    do_PUT = _handle_proxy
    do_DELETE = _handle_proxy
    do_PATCH = _handle_proxy
    do_HEAD = _handle_proxy
    do_OPTIONS = _handle_proxy


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Transparent privacy-strict HTTP proxy for local LLM servers (Ollama, llama.cpp, LM Studio, vLLM)."
    )
    parser.add_argument("--listen", default="127.0.0.1:11435", help="Listen HOST:PORT (default: 127.0.0.1:11435)")
    parser.add_argument("--upstream", default="http://127.0.0.1:11434", help="Upstream base URL (default: http://127.0.0.1:11434)")
    parser.add_argument("--agent", default="local", help="Agent name (normalized via world_common, default: local)")
    parser.add_argument("--profile", default=None, help="agent_world profile name")
    parser.add_argument("--cwd", default=os.getcwd(), help="Working directory shown in agent_world")
    parser.add_argument("--session-id", default=f"proxy-{os.getpid()}", help="Session ID prefix")
    parser.add_argument("--verbose", action="store_true", help="Enable HTTP access log on stderr")
    args = parser.parse_args(argv)

    host, port = _parse_listen(args.listen)
    server = ProxyHTTPServer(
        (host, port),
        ProxyHandler,
        upstream_url=args.upstream,
        agent=args.agent,
        profile=args.profile,
        cwd=args.cwd,
        session_id=args.session_id,
        verbose=args.verbose,
    )

    def _stop(signum, frame):
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, _stop)
    print(f"agent_world local_proxy listening on http://{host}:{port} -> {args.upstream} (agent={server.agent})")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
