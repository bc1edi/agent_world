"""2D game-inspired screen transitions, door animations, smooth camera, and motion juice.

Designed for 20 FPS rendering on Raspberry Pi 4 (480x320) with zero circular imports
from world.py and precomputed numpy wipe masks so per-frame overhead stays < 2 ms.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Callable, Optional, Tuple

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFont

WIDTH = 480
HEIGHT = 320
GROUND_Y = 292
EXIT_X = 60

INK_DARK = (12, 13, 24)
INK_PANEL = (20, 23, 38)
INK_BEVEL = (44, 52, 80)
INK_STRONG = (20, 19, 14)
PAPER = (247, 247, 244)
ACCENT = (245, 78, 0)
NEON_CYAN = (110, 220, 245)
WARNING = (255, 200, 0)

RGB = Tuple[int, int, int]
RGBA = Tuple[int, int, int, int]

DEFAULT_DURATIONS = {
    "iris": (0.22, 0.22),
    "shutter": (0.22, 0.22),
    "elevator": (0.22, 0.22),
    "focus": (0.10, 0.10),
    "teleport": (0.14, 0.14),
}

DOOR_STYLE_BY_KIND = {
    "project": "sliding",
    "studio": "sliding",
    "vault": "sliding",
    "hidden": "sliding",
    "cinema": "curtain",
    "library": "arch",
    "gallery": "arch",
    "warehouse": "industrial",
    "market": "industrial",
    "folder": "standard",
    "music": "standard",
}


def _load_font(name: str, size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    try:
        return ImageFont.truetype(f"/usr/share/fonts/truetype/dejavu/{name}", size)
    except OSError:
        return ImageFont.load_default()


FONT_BANNER = _load_font("DejaVuSans-Bold.ttf", 11)
FONT_PILL = _load_font("DejaVuSans-Bold.ttf", 10)
FONT_TINY = _load_font("DejaVuSans-Bold.ttf", 9)


def _clamp(value: float, lo: float, hi: float) -> float:
    return lo if value < lo else (hi if value > hi else value)


def _clamp_rgb(color: Tuple[int, ...]) -> RGB:
    return (
        max(0, min(255, int(color[0]))),
        max(0, min(255, int(color[1]))),
        max(0, min(255, int(color[2]))),
    )


def _mix_rgb(a: RGB, b: RGB, t: float) -> RGB:
    t = _clamp(t, 0.0, 1.0)
    inv = 1.0 - t
    return (
        int(a[0] * inv + b[0] * t),
        int(a[1] * inv + b[1] * t),
        int(a[2] * inv + b[2] * t),
    )


def _ease_out_cubic(t: float) -> float:
    t = _clamp(t, 0.0, 1.0)
    u = 1.0 - t
    return 1.0 - u * u * u


def _ease_in_out_quad(t: float) -> float:
    t = _clamp(t, 0.0, 1.0)
    return 2.0 * t * t if t < 0.5 else 1.0 - (-2.0 * t + 2.0) ** 2 / 2.0


def _fit_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: float) -> str:
    if draw.textlength(text, font=font) <= max_width:
        return text
    while text and draw.textlength(text + "…", font=font) > max_width:
        text = text[:-1]
    return text + "…"


# ---------------------------------------------------------------------------
# 1. Pre-computed Transition Masks
# ---------------------------------------------------------------------------


class WipeMasks:
    """Precomputed 480x320 numpy grids and solid buffers for <2 ms transitions."""

    def __init__(self, width: int = WIDTH, height: int = HEIGHT, ink: RGB = INK_DARK):
        self.width = width
        self.height = height
        self.ink = _clamp_rgb(ink)

        # (2H, 2W) squared-distance grid centered at (W, H).
        # Any (cx, cy) inside [0, W] x [0, H] slices an exact (H, W) distance view in O(1).
        dy = np.arange(-height, height, dtype=np.int32)[:, None]
        dx = np.arange(-width, width, dtype=np.int32)[None, :]
        self.iris_dist_sq = dx * dx + dy * dy

        # Normalized coordinate grids for directional wipes and hologram bands.
        x_norm = np.linspace(0.0, 1.0, width, dtype=np.float32)[None, :]
        y_norm = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
        self.x_norm = x_norm
        self.y_norm = y_norm

        # Sleek angled wipe field (0.0 on left edge -> 1.0 on right edge, slight forward slant).
        diag = x_norm * 0.88 + y_norm * 0.12
        self.focus_diag = diag.astype(np.float32, copy=False)

        # Precomputed horizontal scanline row masks for hologram teleport.
        rows = np.arange(height, dtype=np.int32)
        self.scanline_2 = (rows & 1) == 0
        self.scanline_3 = (rows % 3) == 0
        # Deterministic pseudo-random row phase offsets in [0, 1) for teleport bands.
        self.band_phase = ((rows * 37 + (rows // 6) * 53) % 100).astype(np.float32) / 100.0

        # Precomputed vertical louver bar specs for elevator transitions.
        self.elevator_bar_count = 10
        bar_w = width // self.elevator_bar_count
        self.elevator_bars = []
        for idx in range(self.elevator_bar_count):
            x0 = idx * bar_w
            x1 = width if idx == self.elevator_bar_count - 1 else (idx + 1) * bar_w
            # Gentle center-outward stagger so the elevator shaft feels mechanical.
            center_dist = abs((idx + 0.5) / self.elevator_bar_count - 0.5) * 2.0
            self.elevator_bars.append((x0, x1, center_dist * 0.24))

        # Precomputed ink arrays and PIL images for peak closure frames and blends.
        self.ink_rgb = np.array(self.ink, dtype=np.uint8)
        self.ink_rgba = np.array((*self.ink, 255), dtype=np.uint8)
        self.solid_rgb = Image.new("RGB", (width, height), self.ink)
        self.solid_rgba = Image.new("RGBA", (width, height), (*self.ink, 255))
        self.cyan_rgb = Image.new("RGB", (width, height), NEON_CYAN)
        self.cyan_rgba = Image.new("RGBA", (width, height), (*NEON_CYAN, 255))

    def iris_slice(self, cx: float, cy: float) -> np.ndarray:
        """Return zero-copy (H, W) int32 squared-distance view centered at (cx, cy)."""
        icx = int(_clamp(round(cx), 0, self.width))
        icy = int(_clamp(round(cy), 0, self.height))
        y0 = self.height - icy
        x0 = self.width - icx
        return self.iris_dist_sq[y0 : y0 + self.height, x0 : x0 + self.width]

    def max_iris_radius(self, cx: float, cy: float) -> float:
        icx = _clamp(cx, 0.0, float(self.width))
        icy = _clamp(cy, 0.0, float(self.height))
        dx = max(icx, self.width - icx)
        dy = max(icy, self.height - icy)
        return math.hypot(dx, dy) + 4.0


_DEFAULT_MASKS: Optional[WipeMasks] = None


def default_wipe_masks() -> WipeMasks:
    global _DEFAULT_MASKS
    if _DEFAULT_MASKS is None:
        _DEFAULT_MASKS = WipeMasks(WIDTH, HEIGHT)
    return _DEFAULT_MASKS


# ---------------------------------------------------------------------------
# 2. TransitionController State Machine
# ---------------------------------------------------------------------------


_FLOOR_NUM_RE = re.compile(r"F\s*(\d+)", re.IGNORECASE)


def _elevator_direction(label: str) -> int:
    """Return +1 for going up (F1 -> F3), -1 for going down (F3 -> F1)."""
    if "↓" in label or "▼" in label:
        return -1
    if "↑" in label or "▲" in label:
        return 1
    nums = _FLOOR_NUM_RE.findall(label)
    if len(nums) >= 2:
        try:
            return -1 if int(nums[-1]) < int(nums[0]) else 1
        except ValueError:
            pass
    return 1


class TransitionController:
    """Non-blocking screen transition state machine (idle -> closing -> opening -> idle)."""

    def __init__(self, masks: Optional[WipeMasks] = None):
        self.masks = masks if masks is not None else default_wipe_masks()
        self.state: str = "idle"
        self.kind: str = "iris"
        self.center_x: float = WIDTH / 2.0
        self.center_y: float = 230.0
        self.accent: RGB = ACCENT
        self.label: str = ""
        self.close_dur: float = 0.22
        self.open_dur: float = 0.22
        self.elapsed: float = 0.0
        self._on_midpoint: Optional[Callable[[], None]] = None
        self._overlay_cache_key: Optional[tuple] = None
        self._overlay_cache_img: Optional[Image.Image] = None

    @property
    def active(self) -> bool:
        return self.state != "idle"

    @property
    def is_closing(self) -> bool:
        return self.state == "closing"

    @property
    def is_opening(self) -> bool:
        return self.state == "opening"

    @property
    def progress(self) -> float:
        """Normalized 0..1 progress within the current phase."""
        if self.state == "closing":
            return 1.0 if self.close_dur <= 0.0 else _clamp(self.elapsed / self.close_dur, 0.0, 1.0)
        if self.state == "opening":
            return 1.0 if self.open_dur <= 0.0 else _clamp(self.elapsed / self.open_dur, 0.0, 1.0)
        return 0.0

    @property
    def closure(self) -> float:
        """0.0 = scene fully visible, 1.0 = scene fully covered."""
        if self.state == "closing":
            return self.progress
        if self.state == "opening":
            return 1.0 - self.progress
        return 0.0

    def cancel(self) -> None:
        self.state = "idle"
        self.elapsed = 0.0
        self._on_midpoint = None

    def _fire_midpoint(self) -> None:
        cb = self._on_midpoint
        self._on_midpoint = None
        if cb is not None:
            cb()

    def start(
        self,
        kind: str = "iris",
        center_x: float = 240,
        center_y: float = 230,
        accent: RGB = ACCENT,
        label: str = "",
        on_midpoint: Optional[Callable[[], None]] = None,
        close_dur: Optional[float] = None,
        open_dur: Optional[float] = None,
    ) -> None:
        """Start a new screen transition.

        If a previous transition is still closing with an unfired midpoint callback,
        fires that callback cleanly before starting the new transition.
        """
        if self.state == "closing" and self._on_midpoint is not None:
            self._fire_midpoint()

        default_close, default_open = DEFAULT_DURATIONS.get(kind, (0.22, 0.22))
        self.kind = kind if kind in DEFAULT_DURATIONS else "iris"
        self.center_x = _clamp(float(center_x), 0.0, float(self.masks.width))
        self.center_y = _clamp(float(center_y), 0.0, float(self.masks.height))
        self.accent = _clamp_rgb(accent)
        self.label = str(label or "")
        self.close_dur = default_close if close_dur is None else max(0.0, float(close_dur))
        self.open_dur = default_open if open_dur is None else max(0.0, float(open_dur))
        self._on_midpoint = on_midpoint
        self.elapsed = 0.0

        if self.close_dur <= 0.0:
            self.state = "opening" if self.open_dur > 0.0 else "idle"
            self._fire_midpoint()
        else:
            self.state = "closing"

    def update(self, dt: float) -> None:
        """Advance transition timer and invoke midpoint callback at peak closure."""
        if self.state == "idle":
            return
        dt = max(0.0, float(dt))
        self.elapsed += dt

        if self.state == "closing":
            if self.elapsed >= self.close_dur:
                if self.open_dur > 0.0:
                    self.state = "opening"
                    self.elapsed = 0.0
                else:
                    self.state = "idle"
                    self.elapsed = 0.0
                self._fire_midpoint()
        elif self.state == "opening":
            if self.elapsed >= self.open_dur:
                self.state = "idle"
                self.elapsed = 0.0
                self._on_midpoint = None

    def apply(self, frame: Image.Image) -> Image.Image:
        """Composite the active wipe mask and overlays onto an RGB or RGBA PIL frame."""
        if self.state == "idle":
            return frame

        mode = frame.mode
        if mode not in ("RGB", "RGBA"):
            frame = frame.convert("RGB")
            mode = "RGB"

        if self.kind == "iris":
            return self._apply_iris(frame, mode)
        if self.kind == "shutter":
            return self._apply_shutter(frame, mode)
        if self.kind == "elevator":
            return self._apply_elevator(frame, mode)
        if self.kind == "focus":
            return self._apply_focus(frame, mode)
        if self.kind == "teleport":
            return self._apply_teleport(frame, mode)
        return self._apply_iris(frame, mode)

    # -- Individual transition renderers -------------------------------------

    def _apply_iris(self, frame: Image.Image, mode: str) -> Image.Image:
        masks = self.masks
        max_r = masks.max_iris_radius(self.center_x, self.center_y)
        if self.state == "closing":
            open_ratio = (1.0 - self.progress) ** 1.35
        else:
            open_ratio = self.progress ** 1.25
        radius = max_r * open_ratio

        if radius <= 1.0:
            out = (masks.solid_rgba if mode == "RGBA" else masks.solid_rgb).copy()
            return out
        if radius >= max_r - 0.5:
            return frame

        arr = np.array(frame, copy=True)
        dist_sq = masks.iris_slice(self.center_x, self.center_y)
        r_sq = int(radius * radius)
        ink = masks.ink_rgba if mode == "RGBA" else masks.ink_rgb
        arr[dist_sq > r_sq] = ink
        out = Image.fromarray(arr, mode)

        # Crisp accent rim around the iris aperture.
        if 4.0 < radius < max_r - 3.0:
            draw = ImageDraw.Draw(out)
            r_int = int(radius)
            cx, cy = int(round(self.center_x)), int(round(self.center_y))
            rim = (*self.accent, 255) if mode == "RGBA" else self.accent
            draw.ellipse([cx - r_int, cy - r_int, cx + r_int, cy + r_int], outline=rim, width=2)
        return out

    def _apply_shutter(self, frame: Image.Image, mode: str) -> Image.Image:
        w, h = self.masks.width, self.masks.height
        half_h = h // 2
        closed_amt = _ease_in_out_quad(self.closure)
        door_h = int(round(half_h * closed_amt))
        if door_h <= 0:
            return frame

        out = frame.copy()
        draw = ImageDraw.Draw(out)
        ink = (*self.masks.ink, 255) if mode == "RGBA" else self.masks.ink
        panel = (*INK_PANEL, 255) if mode == "RGBA" else INK_PANEL
        bevel = (*INK_BEVEL, 255) if mode == "RGBA" else INK_BEVEL
        seam = (*self.accent, 255) if mode == "RGBA" else self.accent
        cyan_mix = _mix_rgb(self.accent, NEON_CYAN, 0.45)
        seam_glow = (*cyan_mix, 255) if mode == "RGBA" else cyan_mix

        # Top armored shutter plate
        draw.rectangle([0, 0, w, door_h], fill=ink)
        if door_h > 10:
            draw.rectangle([0, door_h - 8, w, door_h - 3], fill=panel)
            draw.line([0, door_h - 8, w, door_h - 8], fill=bevel, width=1)
        draw.rectangle([0, max(0, door_h - 2), w, door_h], fill=seam)

        # Bottom armored shutter plate
        bot_top = h - door_h
        draw.rectangle([0, bot_top, w, h], fill=ink)
        if door_h > 10:
            draw.rectangle([0, bot_top + 3, w, bot_top + 8], fill=panel)
            draw.line([0, bot_top + 8, w, bot_top + 8], fill=bevel, width=1)
        draw.rectangle([0, bot_top, w, min(h, bot_top + 2)], fill=seam)

        # Center lock clamps + bright seam flash when near/at peak closure
        cx = w // 2
        if door_h >= 12:
            draw.rectangle([cx - 34, max(0, door_h - 6), cx + 34, door_h], fill=bevel)
            draw.rectangle([cx - 34, bot_top, cx + 34, min(h, bot_top + 6)], fill=bevel)
        if closed_amt >= 0.92:
            draw.rectangle([0, half_h - 1, w, half_h + 1], fill=seam_glow)
            draw.rectangle([cx - 26, half_h - 2, cx + 26, half_h + 2], fill=(*PAPER, 255) if mode == "RGBA" else PAPER)

        return out

    def _apply_elevator(self, frame: Image.Image, mode: str) -> Image.Image:
        w, h = self.masks.width, self.masks.height
        direction = _elevator_direction(self.label)  # +1 up, -1 down
        out = frame.copy()
        draw = ImageDraw.Draw(out)

        ink = (*self.masks.ink, 255) if mode == "RGBA" else self.masks.ink
        rail = (*INK_BEVEL, 255) if mode == "RGBA" else INK_BEVEL
        tip = (*self.accent, 255) if mode == "RGBA" else self.accent

        phase_t = self.progress
        for x0, x1, stagger in self.masks.elevator_bars:
            local = _clamp((phase_t - stagger) / (1.0 - stagger), 0.0, 1.0)
            eased = _ease_out_cubic(local)
            if self.state == "closing":
                bar_h = int(round(h * eased))
                if bar_h <= 0:
                    continue
                if direction > 0:
                    # Going up: doors sweep upward from bottom to top
                    y0, y1 = h - bar_h, h
                    tip_y = y0
                else:
                    # Going down: doors sweep downward from top to bottom
                    y0, y1 = 0, bar_h
                    tip_y = y1 - 2
            else:
                # Opening: bars continue moving in the same travel direction to reveal the new floor
                bar_h = int(round(h * (1.0 - eased)))
                if bar_h <= 0:
                    continue
                if direction > 0:
                    y0, y1 = 0, bar_h
                    tip_y = y1 - 2
                else:
                    y0, y1 = h - bar_h, h
                    tip_y = y0

            draw.rectangle([x0, y0, x1, y1], fill=ink)
            draw.line([x0, y0, x0, y1], fill=rail, width=1)
            if 0 <= tip_y < h - 1:
                draw.rectangle([x0 + 1, tip_y, x1 - 1, tip_y + 2], fill=tip)

        # Crisp centered floor indicator pill
        pill_text = self.label.strip() or ("F↑" if direction > 0 else "F↓")
        if self.closure > 0.15:
            pill = self._cached_pill("elevator", pill_text, self.accent, direction)
            px = (w - pill.width) // 2
            py = (h - pill.height) // 2
            if mode == "RGBA":
                out.alpha_composite(pill, (px, py))
            else:
                out.paste(pill, (px, py), pill)
        return out

    def _apply_focus(self, frame: Image.Image, mode: str) -> Image.Image:
        masks = self.masks
        w, h = masks.width, masks.height
        t = _ease_out_cubic(self.progress)
        slant = 44
        edge_x = int(round(t * (w + slant)))

        out = frame.copy()
        draw = ImageDraw.Draw(out)
        ink = (*masks.ink, 255) if mode == "RGBA" else masks.ink
        acc = (*self.accent, 255) if mode == "RGBA" else self.accent

        if self.state == "closing":
            if edge_x > 0:
                draw.polygon([(0, 0), (edge_x, 0), (edge_x - slant, h), (0, h)], fill=ink)
        else:
            if edge_x - slant < w:
                draw.polygon([(edge_x, 0), (w, 0), (w, h), (edge_x - slant, h)], fill=ink)

        # Crisp diagonal leading accent stripe
        if 0 < edge_x < w + slant:
            draw.polygon(
                [
                    (edge_x - 3, 0),
                    (edge_x + 2, 0),
                    (edge_x - slant + 2, h),
                    (edge_x - slant - 3, h),
                ],
                fill=acc,
            )

        if self.label:
            banner = self._cached_pill("focus", self.label, self.accent, 0)
            bx = (w - banner.width) // 2
            by = 28
            if mode == "RGBA":
                out.alpha_composite(banner, (bx, by))
            else:
                out.paste(banner, (bx, by), banner)
        return out

    def _apply_teleport(self, frame: Image.Image, mode: str) -> Image.Image:
        masks = self.masks
        c = self.closure  # 0 -> 1 -> 0
        h = masks.height

        # Optional C-accelerated cyan hologram glow blend near peak closure.
        base = frame
        if c > 0.45:
            flash = _clamp((c - 0.45) / 0.55, 0.0, 1.0) * 0.42
            tint = masks.cyan_rgba if mode == "RGBA" else masks.cyan_rgb
            base = Image.blend(frame, tint, flash)

        arr = np.array(base, copy=True)
        ink = masks.ink_rgba if mode == "RGBA" else masks.ink_rgb
        beam_rgb = _mix_rgb(NEON_CYAN, self.accent, 0.25)
        beam = np.array((*beam_rgb, 255) if mode == "RGBA" else beam_rgb, dtype=np.uint8)
        white = np.array((232, 250, 255, 255) if mode == "RGBA" else (232, 250, 255), dtype=np.uint8)

        # Scanline dissolve into dark ink as closure rises.
        if c > 0.15:
            row_cut = masks.band_phase < (c * 1.12)
            if c < 0.75:
                row_cut = row_cut & masks.scanline_2
            arr[row_cut] = ink

        # Horizontal hologram beam stripes sweeping vertically across the viewport.
        sweep = int((self.progress if self.state == "closing" else 1.0 - self.progress) * (h - 12))
        for offset, thickness, col in ((0, 3, white), (18, 2, beam), (-26, 2, beam)):
            y0 = (sweep + offset) % h
            y1 = min(h, y0 + thickness)
            arr[y0:y1] = col

        # Crisp horizontal center energy flash line at peak closure.
        if c >= 0.88:
            mid = h // 2
            arr[mid - 2 : mid + 2] = white
            arr[mid - 5 : mid - 2] = beam
            arr[mid + 2 : mid + 5] = beam

        return Image.fromarray(arr, mode)

    def _cached_pill(self, style: str, text: str, accent: RGB, direction: int) -> Image.Image:
        key = (style, text, accent, direction)
        if self._overlay_cache_key == key and self._overlay_cache_img is not None:
            return self._overlay_cache_img

        font = FONT_PILL if style == "elevator" else FONT_BANNER
        probe = Image.new("RGBA", (1, 1))
        pdraw = ImageDraw.Draw(probe)
        max_w = 180 if style == "elevator" else WIDTH - 64
        label = _fit_text(pdraw, text, font, max_w)
        tw = int(math.ceil(pdraw.textlength(label, font=font)))

        if style == "elevator":
            pw = tw + 36
            ph = 26
            img = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.rounded_rectangle([0, 0, pw - 1, ph - 1], radius=8, fill=(18, 20, 36, 242), outline=(*accent, 255), width=2)
            # Crisp directional chevron icon on the left
            cx, cy = 13, ph // 2
            if direction >= 0:
                tri = [(cx, cy - 4), (cx - 4, cy + 3), (cx + 4, cy + 3)]
            else:
                tri = [(cx, cy + 4), (cx - 4, cy - 3), (cx + 4, cy - 3)]
            draw.polygon(tri, fill=(*accent, 255))
            draw.text((23, 6), label, font=font, fill=(*PAPER, 255))
        else:
            pw = tw + 28
            ph = 24
            img = Image.new("RGBA", (pw, ph), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            draw.rounded_rectangle([0, 0, pw - 1, ph - 1], radius=6, fill=(14, 16, 30, 236), outline=(*accent, 255), width=1)
            # Left accent vertical bar
            draw.rounded_rectangle([4, 4, 8, ph - 5], radius=2, fill=(*accent, 255))
            draw.text((15, 5), label, font=font, fill=(*PAPER, 255))

        self._overlay_cache_key = key
        self._overlay_cache_img = img
        return img


# ---------------------------------------------------------------------------
# 3. DoorAnimation & Physical Doorway Effects
# ---------------------------------------------------------------------------


@dataclass
class _DoorState:
    progress: float = 0.0
    target: float = 0.0
    hold_left: float = 0.0
    style: str = "standard"
    light_color: RGB = (255, 220, 150)
    is_exit: bool = False


def draw_animated_door(
    view: Image.Image,
    draw: ImageDraw.ImageDraw,
    center_x: float,
    ground_y: float,
    open_amount: float,
    style: str = "standard",
    light_color: RGB = (255, 220, 150),
    is_exit: bool = False,
) -> None:
    """Draw a physical opening/closing doorway with interior glow and threshold light spill."""
    amount = _clamp(float(open_amount), 0.0, 1.0)
    if amount <= 0.05:
        return

    light_rgb = _clamp_rgb(light_color)
    door_w = 50
    door_h = 80
    cx = int(round(center_x))
    gy = int(round(ground_y))
    left = cx - door_w // 2
    right = left + door_w
    top = gy - door_h
    bottom = gy

    # 1. Angled threshold light trapezoid spilling softly onto the sidewalk/floor.
    spread = int(round(26 * amount))
    spill_h = int(round(16 * amount))
    if spill_h >= 2:
        spill_alpha = int(round(92 * amount))
        trap = [
            (left + 2, bottom),
            (right - 2, bottom),
            (right + spread, bottom + spill_h),
            (left - spread, bottom + spill_h),
        ]
        rgba_draw = ImageDraw.Draw(view, "RGBA")
        rgba_draw.polygon(trap, fill=(*light_rgb, spill_alpha))
        # Brighter core beam right at the threshold edge
        inner_spread = spread // 2
        inner_trap = [
            (left + 6, bottom),
            (right - 6, bottom),
            (right + inner_spread, bottom + max(2, spill_h // 2)),
            (left - inner_spread, bottom + max(2, spill_h // 2)),
        ]
        rgba_draw.polygon(inner_trap, fill=(*_mix_rgb(light_rgb, PAPER, 0.35), min(145, spill_alpha + 40)))

    # 2. Outer door architrave frame.
    frame_col = (145, 72, 34) if is_exit else (46, 48, 66)
    if style == "arch":
        frame_col = (94, 62, 38)
    elif style == "curtain":
        frame_col = (72, 22, 34)
    elif style == "sliding":
        frame_col = (38, 46, 70)
    elif style == "industrial":
        frame_col = (60, 66, 82)

    draw.rectangle([left - 4, top - 4, right + 4, bottom], fill=frame_col, outline=INK_STRONG)

    # 3. Interior glow cavity behind the animated door panels.
    glow_mid = _mix_rgb(INK_PANEL, light_rgb, 0.45 + 0.50 * amount)
    glow_core = _mix_rgb(light_rgb, PAPER, 0.35 * amount)
    draw.rectangle([left, top, right, bottom], fill=glow_mid)
    # Soft vertical brightness band toward the floor threshold
    mid_y = top + int(door_h * 0.45)
    draw.rectangle([left + 4, mid_y, right - 4, bottom], fill=glow_core)
    draw.rectangle([left + 2, bottom - 4, right - 2, bottom], fill=_mix_rgb(glow_core, PAPER, 0.3))

    # 4. Animated door panels by architectural style.
    if style == "sliding":
        half_w = door_w // 2
        slide = int(round((half_w - 3) * _ease_out_cubic(amount)))
        panel_w = max(2, half_w - slide)
        neon = _mix_rgb(light_rgb, NEON_CYAN, 0.5)
        # Left sliding metallic leaf
        draw.rectangle([left, top, left + panel_w, bottom], fill=(34, 40, 62), outline=(58, 68, 98))
        draw.line([left + panel_w, top, left + panel_w, bottom], fill=neon, width=2)
        # Right sliding metallic leaf
        draw.rectangle([right - panel_w, top, right, bottom], fill=(34, 40, 62), outline=(58, 68, 98))
        draw.line([right - panel_w, top, right - panel_w, bottom], fill=neon, width=2)
        if panel_w >= 8:
            mid = top + door_h // 2
            draw.line([left + 2, mid, left + panel_w - 3, mid], fill=(70, 82, 114), width=1)
            draw.line([right - panel_w + 3, mid, right - 2, mid], fill=(70, 82, 114), width=1)

    elif style == "curtain":
        half_w = door_w // 2
        part = int(round((half_w - 6) * _ease_out_cubic(amount)))
        curtain_w = max(5, half_w - part)
        velvet = (140, 22, 46)
        fold = (96, 12, 30)
        gold = (232, 194, 84)
        tie_y = top + int(door_h * 0.58)
        # Left plush curtain with slight draped taper at tieback
        draw.polygon(
            [
                (left, top),
                (left + curtain_w + 2, top),
                (left + max(3, curtain_w - 3), tie_y),
                (left + curtain_w + 1, bottom),
                (left, bottom),
            ],
            fill=velvet,
        )
        # Right plush curtain
        draw.polygon(
            [
                (right, top),
                (right - curtain_w - 2, top),
                (right - max(3, curtain_w - 3), tie_y),
                (right - curtain_w - 1, bottom),
                (right, bottom),
            ],
            fill=velvet,
        )
        if curtain_w >= 8:
            draw.line([left + curtain_w // 2, top, left + curtain_w // 2, bottom], fill=fold, width=2)
            draw.line([right - curtain_w // 2, top, right - curtain_w // 2, bottom], fill=fold, width=2)
        # Gold tieback bands
        draw.rectangle([left, tie_y - 2, left + max(4, curtain_w - 2), tie_y + 1], fill=gold)
        draw.rectangle([right - max(4, curtain_w - 2), tie_y - 2, right, tie_y + 1], fill=gold)

    elif style == "arch":
        # Classic warm arched transom + double wooden/glass doors swinging inward
        transom_h = 16
        draw.pieslice([left - 4, top - transom_h, right + 4, top + transom_h], 180, 360, fill=frame_col, outline=INK_STRONG)
        draw.pieslice([left, top - transom_h + 4, right, top + transom_h - 4], 180, 360, fill=glow_core)
        draw.line([cx, top - transom_h + 4, cx, top], fill=frame_col, width=2)

        half_w = door_w // 2
        leaf_w = max(3, int(round(half_w * (1.0 - 0.84 * _ease_out_cubic(amount)))))
        inset = int(round(5 * amount))
        wood = (120, 78, 44)
        wood_dark = (84, 52, 28)
        pane = _mix_rgb(light_rgb, (255, 240, 195), 0.5)
        # Left leaf perspective polygon
        draw.polygon(
            [(left, top), (left + leaf_w, top + inset), (left + leaf_w, bottom - inset // 2), (left, bottom)],
            fill=wood,
            outline=wood_dark,
        )
        # Right leaf perspective polygon
        draw.polygon(
            [(right, top), (right - leaf_w, top + inset), (right - leaf_w, bottom - inset // 2), (right, bottom)],
            fill=wood,
            outline=wood_dark,
        )
        if leaf_w >= 8:
            draw.rectangle([left + 3, top + 8, left + leaf_w - 2, top + 34], fill=pane)
            draw.rectangle([right - leaf_w + 2, top + 8, right - 3, top + 34], fill=pane)

    elif style == "industrial":
        # Metallic corrugated roll-up shutter lifting from the bottom
        shutter_h = max(0, int(round(door_h * (1.0 - _ease_out_cubic(amount)))))
        if shutter_h > 0:
            shutter_bot = top + shutter_h
            draw.rectangle([left, top, right, shutter_bot], fill=(74, 82, 100), outline=(46, 52, 68))
            for ry in range(top + 5, shutter_bot - 3, 6):
                draw.line([left + 1, ry, right - 1, ry], fill=(54, 60, 76), width=1)
                draw.line([left + 1, ry + 1, right - 1, ry + 1], fill=(96, 106, 126), width=1)
            # Yellow/dark hazard bar at the shutter bottom edge
            bar_top = max(top, shutter_bot - 5)
            draw.rectangle([left, bar_top, right, shutter_bot], fill=WARNING)
            for sx in range(left, right, 10):
                draw.rectangle([sx, bar_top, min(right, sx + 4), shutter_bot], fill=INK_STRONG)

    else:
        # "standard" single panel door swinging inward from left hinge
        leaf_w = max(3, int(round(door_w * (1.0 - 0.86 * _ease_out_cubic(amount)))))
        inset = int(round(6 * amount))
        panel_col = (182, 92, 42) if is_exit else (82, 74, 96)
        panel_edge = (128, 58, 22) if is_exit else (52, 46, 64)
        draw.polygon(
            [(left, top), (left + leaf_w, top + inset), (left + leaf_w, bottom - inset // 2), (left, bottom)],
            fill=panel_col,
            outline=panel_edge,
        )
        if leaf_w >= 10:
            knob_x = left + leaf_w - 5
            knob_y = top + door_h // 2 + 4
            draw.ellipse([knob_x - 2, knob_y - 2, knob_x + 2, knob_y + 2], fill=WARNING)

    if is_exit:
        draw.rectangle([left - 2, top - 4, right + 2, top - 1], fill=ACCENT)


def step_in_clip(sprite: Image.Image, progress: float) -> Image.Image:
    """Subtly shrink and lift an entering avatar into the doorway architrave (progress 0..1)."""
    p = _clamp(float(progress), 0.0, 1.0)
    if p <= 0.0:
        return sprite

    rgba = sprite if sprite.mode == "RGBA" else sprite.convert("RGBA")
    w, h = rgba.size
    eased = _ease_out_cubic(p)

    # Subtle depth shrink (100% -> 76%) + upward step-in lift (0 -> 10 px)
    scale = max(0.72, 1.0 - 0.24 * eased)
    nw = max(1, int(round(w * scale)))
    nh = max(1, int(round(h * scale)))
    resized = rgba.resize((nw, nh), Image.NEAREST)

    # Slightly clip feet at the threshold line as the character steps deeper inside
    clip_bottom = int(round(nh * 0.14 * eased))
    if clip_bottom > 0 and nh - clip_bottom > 1:
        resized = resized.crop((0, 0, nw, nh - clip_bottom))

    # Gentle fade during the final 35% so the sprite melts into the interior light
    if p > 0.65:
        fade = 1.0 - ((p - 0.65) / 0.35) * 0.72
        alpha = resized.getchannel("A").point(lambda a: int(a * fade))
        resized.putalpha(alpha)

    canvas = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    paste_x = (w - resized.width) // 2
    lift = int(round(10 * eased))
    paste_y = max(0, h - resized.height - lift)
    canvas.alpha_composite(resized, (paste_x, paste_y))
    return canvas


class DoorAnimation:
    """Tracks opening/closing progress (0.0 -> 1.0) for doors being entered or exited."""

    draw_animated_door = staticmethod(draw_animated_door)
    step_in_clip = staticmethod(step_in_clip)

    def __init__(self, open_speed: float = 4.6, close_speed: float = 3.6):
        self.open_speed = open_speed
        self.close_speed = close_speed
        self._doors: dict[object, _DoorState] = {}

    @staticmethod
    def style_for_kind(kind: str) -> str:
        return DOOR_STYLE_BY_KIND.get(kind, "standard")

    def open_door(
        self,
        key: object,
        style: str = "standard",
        light_color: RGB = (255, 220, 150),
        is_exit: bool = False,
        hold: float = 0.0,
    ) -> None:
        state = self._doors.get(key)
        if state is None:
            state = _DoorState(style=style, light_color=_clamp_rgb(light_color), is_exit=is_exit)
            self._doors[key] = state
        else:
            state.style = style
            state.light_color = _clamp_rgb(light_color)
            state.is_exit = is_exit
        state.target = 1.0
        state.hold_left = max(state.hold_left, max(0.0, float(hold)))

    def trigger(
        self,
        key: object,
        hold: float = 0.35,
        style: str = "standard",
        light_color: RGB = (255, 220, 150),
        is_exit: bool = False,
    ) -> None:
        """Open a door, hold it open for `hold` seconds, then let it close automatically."""
        self.open_door(key, style=style, light_color=light_color, is_exit=is_exit, hold=hold)

    def close_door(self, key: object) -> None:
        state = self._doors.get(key)
        if state is not None:
            state.hold_left = 0.0
            state.target = 0.0

    def progress(self, key: object) -> float:
        state = self._doors.get(key)
        return state.progress if state is not None else 0.0

    def active_doors(self) -> dict[object, _DoorState]:
        return {k: v for k, v in self._doors.items() if v.progress > 0.05}

    def clear(self) -> None:
        self._doors.clear()

    def update(self, dt: float) -> None:
        dt = max(0.0, float(dt))
        finished = []
        for key, state in self._doors.items():
            if state.target > state.progress:
                state.progress = min(state.target, state.progress + self.open_speed * dt)
            elif state.hold_left > 0.0:
                state.hold_left = max(0.0, state.hold_left - dt)
                if state.hold_left <= 0.0:
                    state.target = 0.0
            elif state.target < state.progress:
                state.progress = max(state.target, state.progress - self.close_speed * dt)
            if state.progress <= 0.0 and state.target <= 0.0 and state.hold_left <= 0.0:
                finished.append(key)
        for key in finished:
            del self._doors[key]


# ---------------------------------------------------------------------------
# 4. SmoothCamera with Look-Ahead and Micro Screen Shake
# ---------------------------------------------------------------------------


class SmoothCamera:
    """Exponentially damped 2D camera with directional look-ahead and screen shake."""

    def __init__(
        self,
        width: int = WIDTH,
        damping: float = 7.5,
        lookahead_walk: float = 36.0,
        lookahead_idle: float = 14.0,
    ):
        self.width = float(width)
        self.damping = float(damping)
        self.lookahead_walk = float(lookahead_walk)
        self.lookahead_idle = float(lookahead_idle)

        self.center: Optional[float] = None
        self.travel: float = 0.0
        self.lookahead: float = 0.0

        self.shake_x: float = 0.0
        self.shake_y: float = 0.0
        self._shake_amp: float = 0.0
        self._shake_dur: float = 0.0
        self._shake_left: float = 0.0
        self._shake_phase: float = 0.0

    @property
    def left(self) -> int:
        c = 0.0 if self.center is None else self.center
        return int(round(c - self.width / 2.0 + self.shake_x))

    @property
    def shake_offset(self) -> Tuple[int, int]:
        return (int(round(self.shake_x)), int(round(self.shake_y)))

    @property
    def shaking(self) -> bool:
        return self._shake_left > 0.0

    def reset(self) -> None:
        self.center = None
        self.lookahead = 0.0

    def trigger_shake(self, amplitude: float = 4.0, duration: float = 0.26) -> None:
        """Start or intensify a short decaying micro screen-shake."""
        amp = max(0.0, float(amplitude))
        dur = max(0.01, float(duration))
        remaining_amp = self._shake_amp * (self._shake_left / self._shake_dur) if self._shake_dur > 0 else 0.0
        self._shake_amp = max(remaining_amp, amp)
        self._shake_dur = dur
        self._shake_left = dur

    def update(
        self,
        avatar_x: float,
        facing: int,
        moving: bool,
        place_length: float,
        wraps: bool,
        dt: float,
        snap: bool = False,
    ) -> int:
        """Update camera center with smooth damping, directional look-ahead, and shake.

        Returns integer `camera_left` (compatible with world.py's `camera_for`).
        """
        dt = max(0.0, float(dt))
        sign = 1.0 if facing >= 0 else -1.0
        target_la = (self.lookahead_walk if moving else self.lookahead_idle) * sign

        if snap or self.center is None:
            self.lookahead = target_la
        else:
            la_alpha = 1.0 - math.exp(-5.0 * dt)
            self.lookahead += (target_la - self.lookahead) * la_alpha

        desired = float(avatar_x) + self.lookahead
        half_w = self.width / 2.0
        length = float(place_length)

        if wraps and length > 0.0:
            desired %= length
        else:
            if length <= self.width:
                desired = length / 2.0
            else:
                desired = _clamp(desired, half_w, length - half_w)

        if snap or self.center is None:
            self.center = desired
        else:
            delta = desired - self.center
            if wraps and length > 0.0:
                delta = (delta + length / 2.0) % length - length / 2.0
            alpha = 1.0 - math.exp(-self.damping * dt)
            shift = delta * alpha
            new_center = self.center + shift
            if wraps and length > 0.0:
                new_center %= length
            else:
                if length <= self.width:
                    new_center = length / 2.0
                else:
                    new_center = _clamp(new_center, half_w, length - half_w)
                shift = new_center - self.center
            self.center = new_center
            self.travel += shift

        # Update micro screen-shake
        if self._shake_left > 0.0:
            self._shake_left = max(0.0, self._shake_left - dt)
            ratio = self._shake_left / self._shake_dur if self._shake_dur > 0.0 else 0.0
            decay = ratio * ratio
            self._shake_phase += dt * 62.0
            self.shake_x = math.sin(self._shake_phase * 1.7) * self._shake_amp * decay
            self.shake_y = math.cos(self._shake_phase * 2.3 + 0.8) * self._shake_amp * 0.7 * decay
        else:
            self.shake_x = 0.0
            self.shake_y = 0.0

        return self.left

    def apply_shake(self, frame: Image.Image) -> Image.Image:
        """Apply current vertical/horizontal micro-shake offset to a rendered frame."""
        dx, dy = self.shake_offset
        if dx == 0 and dy == 0:
            return frame
        shifted = ImageChops.offset(frame, dx, dy)
        draw = ImageDraw.Draw(shifted)
        w, h = frame.size
        ink = (*INK_DARK, 255) if frame.mode == "RGBA" else INK_DARK
        if dx > 0:
            draw.rectangle([0, 0, dx - 1, h], fill=ink)
        elif dx < 0:
            draw.rectangle([w + dx, 0, w, h], fill=ink)
        if dy > 0:
            draw.rectangle([0, 0, w, dy - 1], fill=ink)
        elif dy < 0:
            draw.rectangle([0, h + dy, w, h], fill=ink)
        return shifted


# ---------------------------------------------------------------------------
# 5. MotionJuice (Footstep Dust Puffs & Interaction Sparks)
# ---------------------------------------------------------------------------


@dataclass
class _Particle:
    kind: str  # "dust" | "spark" | "greeting"
    x: float
    y: float
    vx: float
    vy: float
    age: float
    life: float
    size: float
    color: RGB
    x2: float = 0.0
    arc_h: float = 0.0
    phase: float = 0.0


class MotionJuice:
    """Zero-allocation lightweight particle system (<= 20 particles) for footsteps and interactions."""

    DUST_COLORS = ((216, 208, 194), (190, 184, 172), (232, 224, 210), (168, 162, 152))

    def __init__(self, max_particles: int = 20):
        self.max_particles = max(1, int(max_particles))
        self.particles: list[_Particle] = []
        self._seq: int = 0

    def _add(self, particle: _Particle) -> None:
        if len(self.particles) >= self.max_particles:
            del self.particles[: len(self.particles) - self.max_particles + 1]
        self.particles.append(particle)

    def clear(self) -> None:
        self.particles.clear()

    def emit_dust(self, x: float, y: float, facing: int) -> None:
        """Emit 3-4 tiny warm/grey pixel puffs drifting slightly backward and upward over 0.35 s."""
        sign = 1.0 if facing >= 0 else -1.0
        count = 3 + (self._seq % 2)
        for i in range(count):
            self._seq += 1
            spread = ((self._seq * 17) % 10) / 10.0  # deterministic 0.0..0.9
            px = float(x) - sign * (4.0 + i * 2.5 + spread * 3.0)
            py = float(y) - 1.0 - (i % 3) * 1.5
            vx = -sign * (14.0 + i * 5.0 + spread * 9.0)
            vy = -(10.0 + spread * 14.0)
            life = 0.30 + spread * 0.08
            color = self.DUST_COLORS[(self._seq + i) % len(self.DUST_COLORS)]
            self._add(
                _Particle(
                    kind="dust",
                    x=px,
                    y=py,
                    vx=vx,
                    vy=vy,
                    age=0.0,
                    life=life,
                    size=2.0 + (i % 2),
                    color=color,
                )
            )

    def emit_briefing_spark(self, x1: float, x2: float, y: float, color: RGB) -> None:
        """Emit a glowing orb + trailing motes arcing from protagonist x1 to spawned creature x2 over 0.4 s."""
        rgb = _clamp_rgb(color)
        arc_h = 20.0 + min(24.0, abs(x2 - x1) * 0.12)
        # Main orb + 2 tiny trailing motes staggered slightly behind
        for idx, (delay, size) in enumerate(((0.0, 3.0), (-0.04, 2.0), (-0.08, 1.5))):
            self._add(
                _Particle(
                    kind="spark",
                    x=float(x1),
                    y=float(y),
                    vx=0.0,
                    vy=0.0,
                    age=delay,
                    life=0.40,
                    size=size,
                    color=rgb if idx == 0 else _mix_rgb(rgb, PAPER, 0.45),
                    x2=float(x2),
                    arc_h=arc_h,
                    phase=float(idx),
                )
            )

    def emit_greeting(self, x: float, y: float, color: RGB) -> None:
        """Emit a tiny floating pixel wave/nod icon for 0.8 s when two agents pass each other."""
        self._seq += 1
        self._add(
            _Particle(
                kind="greeting",
                x=float(x),
                y=float(y),
                vx=0.0,
                vy=-16.0,
                age=0.0,
                life=0.80,
                size=4.0,
                color=_clamp_rgb(color),
                phase=float(self._seq % 5),
            )
        )

    def update(self, dt: float) -> None:
        dt = max(0.0, float(dt))
        if not self.particles:
            return
        drag = math.exp(-4.5 * dt)
        alive: list[_Particle] = []
        for p in self.particles:
            p.age += dt
            if p.age >= p.life:
                continue
            if p.kind == "dust":
                p.x += p.vx * dt
                p.y += p.vy * dt
                p.vx *= drag
                p.vy *= drag
            elif p.kind == "greeting":
                p.y += p.vy * dt
                p.vy *= math.exp(-1.8 * dt)
            alive.append(p)
        self.particles = alive

    def draw(
        self,
        draw: ImageDraw.ImageDraw,
        camera_left: float,
        place,
        screen_x_fn: Callable,
    ) -> None:
        """Render all active particles directly onto `draw` with zero PIL allocations."""
        if not self.particles:
            return
        wraps = bool(getattr(place, "wraps", False))
        place_len = float(getattr(place, "length", WIDTH)) if wraps else 0.0

        for p in self.particles:
            if p.age < 0.0:
                continue
            t = _clamp(p.age / p.life, 0.0, 1.0)

            if p.kind == "dust":
                sx = screen_x_fn(place, p.x, camera_left)
                if sx < -10 or sx > WIDTH + 10:
                    continue
                r = max(1, int(round(p.size * (1.0 - 0.65 * t))))
                ix, iy = int(round(sx)), int(round(p.y))
                draw.rectangle([ix - r, iy - r, ix + r, iy + r], fill=p.color)

            elif p.kind == "spark":
                dx = p.x2 - p.x
                if wraps and place_len > 0.0:
                    dx = (dx + place_len / 2.0) % place_len - place_len / 2.0
                wx = p.x + dx * _ease_out_cubic(t)
                if wraps and place_len > 0.0:
                    wx %= place_len
                sx = screen_x_fn(place, wx, camera_left)
                if sx < -12 or sx > WIDTH + 12:
                    continue
                wy = p.y - math.sin(math.pi * t) * p.arc_h
                ix, iy = int(round(sx)), int(round(wy))
                r = max(1, int(round(p.size * (1.0 - 0.35 * t))))
                draw.ellipse([ix - r, iy - r, ix + r, iy + r], fill=p.color)
                if p.phase == 0.0 and r >= 2:
                    draw.rectangle([ix - 1, iy - 1, ix + 1, iy + 1], fill=PAPER)

            elif p.kind == "greeting":
                wobble = math.sin(p.age * 16.0 + p.phase) * 2.0
                sx = screen_x_fn(place, p.x, camera_left) + wobble
                if sx < -14 or sx > WIDTH + 14:
                    continue
                ix, iy = int(round(sx)), int(round(p.y))
                # Tiny pixel greeting bubble with a waving 2-stroke "hi" / nod mark
                draw.rectangle([ix - 6, iy - 5, ix + 6, iy + 3], fill=PAPER, outline=INK_STRONG)
                draw.rectangle([ix - 1, iy + 4, ix + 1, iy + 5], fill=PAPER)
                # Animated pixel wave chevron inside the micro-bubble
                tilt = 1 if int(p.age * 8.0) % 2 == 0 else -1
                draw.line([ix - 3, iy - 1 + tilt, ix - 1, iy - 2 - tilt], fill=p.color, width=1)
                draw.line([ix, iy + 1, ix + 2, iy - 2], fill=p.color, width=1)
                draw.rectangle([ix + 3, iy - 2, ix + 4, iy - 1], fill=p.color)


__all__ = [
    "WIDTH",
    "HEIGHT",
    "GROUND_Y",
    "EXIT_X",
    "INK_DARK",
    "DEFAULT_DURATIONS",
    "DOOR_STYLE_BY_KIND",
    "WipeMasks",
    "default_wipe_masks",
    "TransitionController",
    "DoorAnimation",
    "draw_animated_door",
    "step_in_clip",
    "SmoothCamera",
    "MotionJuice",
]
