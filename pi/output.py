"""Pluggable display output backends for agent_world (framebuffer, MJPEG/HTTP, null)."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import os
from pathlib import Path
import threading

import numpy as np
from PIL import Image


class FramebufferWriter:
    """Dirty-row differential writer for Linux /dev/fb* devices (RGB565 or BGRA)."""

    def __init__(self, path="/dev/fb1", width=480, height=320):
        self.path = str(path)
        self.width = int(width)
        self.height = int(height)
        self.descriptor = os.open(self.path, os.O_RDWR)
        bpp_path = Path(f"/sys/class/graphics/{Path(self.path).name}/bits_per_pixel")
        self.bits_per_pixel = int(bpp_path.read_text()) if bpp_path.exists() else 16
        self.previous = None

    def encode(self, image):
        if image.size != (self.width, self.height):
            image = image.resize((self.width, self.height), Image.NEAREST)
        if self.bits_per_pixel == 16:
            rgb = image if image.mode in ("RGB", "RGBA") else image.convert("RGB")
            pixels = np.asarray(rgb, dtype=np.uint8)
            red, green, blue = (pixels[..., channel].astype(np.uint16) for channel in range(3))
            return ((red >> 3) << 11) | ((green >> 2) << 5) | (blue >> 3)
        return np.asarray(image.convert("RGBA").tobytes("raw", "BGRA"), dtype=np.uint8).reshape(
            self.height, self.width * 4
        )

    def show(self, image):
        if self.descriptor is None:
            return
        frame = self.encode(image)
        row_bytes = frame[0].nbytes
        if self.previous is None:
            os.pwrite(self.descriptor, frame.tobytes(), 0)
        else:
            changed = np.flatnonzero(np.any(frame != self.previous, axis=1))
            if changed.size:
                breaks = np.flatnonzero(np.diff(changed) > 1)
                starts = np.concatenate(([changed[0]], changed[breaks + 1]))
                ends = np.concatenate((changed[breaks], [changed[-1]])) + 1
                for start, end in zip(starts, ends):
                    os.pwrite(self.descriptor, frame[start:end].tobytes(), int(start) * row_bytes)
        self.previous = frame

    def close(self):
        if self.descriptor is not None:
            os.close(self.descriptor)
            self.descriptor = None


class _ReuseThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


class MjpegWriter:
    """Non-blocking HTTP server streaming MJPEG frames and lossless PNG snapshots."""

    def __init__(self, host="127.0.0.1", port=8080, width=480, height=320, scale=2):
        self.host = host
        self.width = int(width)
        self.height = int(height)
        self.scale = max(1, int(scale))
        self._condition = threading.Condition()
        self._encode_lock = threading.Lock()
        self._latest_image = None
        self._seq = 0
        self._cached_jpeg_seq = -1
        self._cached_jpeg = None
        self._cached_png_seq = -1
        self._cached_png = None
        self._closed = False
        self._html_bytes = self._build_html().encode("utf-8")

        writer = self

        class _Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, format, *args):
                return

            def do_GET(self):
                route = self.path.split("?", 1)[0]
                if route in ("/", "/index.html"):
                    self._send_bytes(200, "text/html; charset=utf-8", writer._html_bytes)
                elif route == "/frame.png":
                    payload = writer._get_png()
                    if payload is None:
                        self._send_bytes(503, "text/plain; charset=utf-8", b"No frame available yet\n")
                    else:
                        self._send_bytes(200, "image/png", payload)
                elif route == "/stream.mjpg":
                    self._stream_mjpeg()
                else:
                    self._send_bytes(404, "text/plain; charset=utf-8", b"Not Found\n")

            def _send_bytes(self, status, content_type, data):
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                self.end_headers()
                self.wfile.write(data)

            def _stream_mjpeg(self):
                self.send_response(200)
                self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
                self.send_header("Cache-Control", "no-store, no-cache, must-revalidate, max-age=0")
                self.send_header("Pragma", "no-cache")
                self.end_headers()
                last_sent = -1
                while not writer._closed:
                    with writer._condition:
                        while not writer._closed and (writer._seq == last_sent or writer._latest_image is None):
                            writer._condition.wait(timeout=0.5)
                        if writer._closed:
                            break
                        seq = writer._seq
                    jpeg = writer._get_jpeg()
                    if jpeg is None:
                        continue
                    part_header = (
                        f"--frame\r\n"
                        f"Content-Type: image/jpeg\r\n"
                        f"Content-Length: {len(jpeg)}\r\n\r\n"
                    ).encode("ascii")
                    try:
                        self.wfile.write(part_header)
                        self.wfile.write(jpeg)
                        self.wfile.write(b"\r\n")
                        self.wfile.flush()
                        last_sent = seq
                    except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                        break

        self.server = _ReuseThreadingHTTPServer((host, int(port)), _Handler)
        self.port = self.server.server_address[1]
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def _build_html(self):
        disp_w = self.width * self.scale
        disp_h = self.height * self.scale
        return (
            "<!doctype html>\n"
            "<html lang=\"en\">\n"
            "<head>\n"
            "  <meta charset=\"utf-8\">\n"
            "  <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "  <title>agent_world</title>\n"
            "  <style>\n"
            "    html, body { margin: 0; padding: 0; width: 100%; height: 100%; background: #0b0c14; "
            "display: flex; align-items: center; justify-content: center; overflow: hidden; }\n"
            "    img { display: block; width: "
            f"{disp_w}px; height: {disp_h}px; max-width: 100vw; max-height: 100vh; "
            "object-fit: contain; image-rendering: pixelated; image-rendering: crisp-edges; }\n"
            "  </style>\n"
            "</head>\n"
            "<body>\n"
            "  <img src=\"/stream.mjpg\" alt=\"agent_world live view\">\n"
            "</body>\n"
            "</html>\n"
        )

    def show(self, image):
        frame = image.convert("RGB") if image.mode != "RGB" else image.copy()
        with self._condition:
            self._latest_image = frame
            self._seq += 1
            self._condition.notify_all()

    def _snapshot(self):
        with self._condition:
            return self._latest_image, self._seq

    def _get_jpeg(self):
        img, seq = self._snapshot()
        if img is None:
            return None
        with self._encode_lock:
            if self._cached_jpeg_seq == seq and self._cached_jpeg is not None:
                return self._cached_jpeg
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=92, subsampling=0)
            self._cached_jpeg = buf.getvalue()
            self._cached_jpeg_seq = seq
            return self._cached_jpeg

    def _get_png(self):
        img, seq = self._snapshot()
        if img is None:
            return None
        with self._encode_lock:
            if self._cached_png_seq == seq and self._cached_png is not None:
                return self._cached_png
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            self._cached_png = buf.getvalue()
            self._cached_png_seq = seq
            return self._cached_png

    def close(self):
        with self._condition:
            self._closed = True
            self._condition.notify_all()
        self.server.shutdown()
        self.server.server_close()


class NullWriter:
    """No-op display writer that tracks rendered frame count for benchmarks."""

    def __init__(self):
        self.frames = 0

    @property
    def frame_count(self):
        return self.frames

    def show(self, image):
        self.frames += 1

    def close(self):
        return


def create_writer(output_spec=None, fb_path="/dev/fb1", width=480, height=320):
    """Instantiate a display backend from ``output_spec`` or ``AGENT_WORLD_OUTPUT``."""
    spec = (os.environ.get("AGENT_WORLD_OUTPUT", "fb") if output_spec is None else str(output_spec)).strip()
    if not spec:
        spec = "fb"
    lower = spec.lower()

    if lower in ("null", "none"):
        return NullWriter()
    if lower == "fb":
        return FramebufferWriter(fb_path, width=width, height=height)
    if lower.startswith("fb:"):
        custom_path = spec.split(":", 1)[1].strip() or fb_path
        return FramebufferWriter(custom_path, width=width, height=height)
    if lower == "mjpeg":
        return MjpegWriter(host="127.0.0.1", port=8080, width=width, height=height)
    if lower.startswith("mjpeg:"):
        rest = spec.split(":", 1)[1].strip()
        if ":" in rest:
            host, port_str = rest.rsplit(":", 1)
            host = host.strip() or "127.0.0.1"
            port = int(port_str)
        else:
            host = "127.0.0.1"
            port = int(rest)
        return MjpegWriter(host=host, port=port, width=width, height=height)
    raise ValueError(f"Unsupported AGENT_WORLD_OUTPUT spec: {spec!r}")
