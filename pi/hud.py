"""Pro HUD elements, event toasts, and debug overlay for agent_world."""

from dataclasses import dataclass
import re
import time

from PIL import Image, ImageDraw, ImageFont

HEADER_HEIGHT = 24
TOAST_SLIDE_IN = 0.18
TOAST_SLIDE_OUT = 0.25
TOAST_MAX_VISIBLE = 2
MAX_OTHER_CHIPS = 4

_PAPER = (247, 247, 244)
_INK = (20, 19, 14)

_DEFAULT_AGENT_SPECS = {
    "claude": ("CLD", (245, 78, 0)),
    "gemini": ("GEM", (66, 133, 244)),
    "codex": ("CDX", (16, 163, 127)),
    "openai": ("CDX", (16, 163, 127)),
    "copilot": ("COP", (110, 86, 207)),
    "qwen": ("QWN", (139, 92, 246)),
    "cursor": ("CSR", (59, 130, 246)),
}

_SIGNAL_TOASTS = {
    "en": {
        "commit": ("COMMIT ✓", (31, 138, 101)),
        "push": ("PUSH ↑", (37, 99, 235)),
        "tests_ok": ("TESTS OK", (22, 128, 72)),
        "tests_fail": ("TESTS FAIL", (180, 35, 24)),
    },
    "it": {
        "commit": ("COMMIT ✓", (31, 138, 101)),
        "push": ("PUSH ↑", (37, 99, 235)),
        "tests_ok": ("TESTS OK", (22, 128, 72)),
        "tests_fail": ("TESTS FAIL", (180, 35, 24)),
    },
}


def toast_for_signal(signal, ui_lang="en"):
    """Return ``(label, color)`` for a recognized session signal, or ``None``."""
    lang = "it" if str(ui_lang).lower().startswith("it") else "en"
    return _SIGNAL_TOASTS[lang].get(signal)


@dataclass
class _Toast:
    text: str
    color: tuple
    fg: tuple
    start: float
    duration: float

    @property
    def expires_at(self):
        return self.start + self.duration


class ToastManager:
    """Manages short-lived animated notification toasts under the top header."""

    toast_for_signal = staticmethod(toast_for_signal)

    def __init__(self, max_visible=TOAST_MAX_VISIBLE):
        self.max_visible = max_visible
        self._toasts = []

    def push(self, text, color, fg=_PAPER, now=None, duration=2.5):
        """Queue a toast notification starting at ``now``."""
        ts = time.time() if now is None else float(now)
        self._prune(ts)
        self._toasts.append(_Toast(str(text), tuple(color), tuple(fg), ts, max(0.2, float(duration))))
        if len(self._toasts) > max(4, self.max_visible * 2):
            self._toasts = self._toasts[-max(4, self.max_visible * 2):]

    def _prune(self, now):
        self._toasts = [toast for toast in self._toasts if toast.expires_at > now]

    @staticmethod
    def _slide_progress(age, duration):
        """Return horizontal slide fraction in ``[0.0, 1.0]`` (0 = visible, 1 = offscreen right)."""
        remaining = duration - age
        if remaining <= 0.0:
            return 1.0
        if age < TOAST_SLIDE_IN and remaining >= TOAST_SLIDE_OUT:
            p = max(0.0, min(1.0, age / TOAST_SLIDE_IN))
            return (1.0 - p) ** 2
        if remaining < TOAST_SLIDE_OUT:
            p = max(0.0, min(1.0, 1.0 - remaining / TOAST_SLIDE_OUT))
            return p ** 2
        return 0.0

    def draw(self, draw, width, header_height, font, now=None):
        """Draw up to ``max_visible`` stacked rounded-rect toasts at top-right."""
        ts = time.time() if now is None else float(now)
        self._prune(ts)
        visible = self._toasts[-self.max_visible:]
        if not visible:
            return
        active_font = font or ImageFont.load_default()
        y = header_height + 6
        margin_right = 8
        pad_x = 7
        toast_h = 16
        gap = 4
        for toast in reversed(visible):
            age = max(0.0, ts - toast.start)
            slide = self._slide_progress(age, toast.duration)
            text_w = draw.textlength(toast.text, font=active_font)
            toast_w = int(round(text_w + pad_x * 2))
            offset_x = int(round(slide * (toast_w + margin_right + 4)))
            x1 = width - margin_right + offset_x
            x0 = x1 - toast_w
            if x0 >= width:
                y += toast_h + gap
                continue
            draw.rounded_rectangle([x0, y, x1, y + toast_h], radius=5, fill=toast.color)
            _draw_centered_text(draw, x0, y, toast_w, toast_h, toast.text, active_font, toast.fg)
            y += toast_h + gap


def _default_fit_text(draw, text, font, max_width):
    if max_width <= 0:
        return ""
    if draw.textlength(text, font=font) <= max_width:
        return text
    while text and draw.textlength(text + "…", font=font) > max_width:
        text = text[:-1]
    return (text + "…") if text else ""


def _unpack_fonts(fonts):
    if isinstance(fonts, dict):
        title = fonts.get("title") or fonts.get("FONT_TITLE")
        text = fonts.get("text") or fonts.get("FONT_TEXT") or title
        plaque = fonts.get("plaque") or fonts.get("FONT_PLAQUE") or fonts.get("small") or text
        return title, text, plaque
    if isinstance(fonts, (tuple, list)):
        title = fonts[0] if len(fonts) > 0 else ImageFont.load_default()
        text = fonts[1] if len(fonts) > 1 else title
        plaque = fonts[2] if len(fonts) > 2 else text
        return title, text, plaque
    default = ImageFont.load_default()
    return (
        getattr(fonts, "title", default),
        getattr(fonts, "text", default),
        getattr(fonts, "plaque", default),
    )


def _contrast_fg(bg):
    r, g, b = bg[:3]
    luminance = (0.299 * r + 0.587 * g + 0.114 * b) / 255.0
    return _INK if luminance > 0.62 else _PAPER


def _resolve_agent_spec(agent_spec_fn, session):
    agent_key = (
        getattr(session, "agent", None)
        or getattr(session, "agent_kind", None)
        or getattr(session, "client", None)
        or "claude"
    )
    spec = None
    if callable(agent_spec_fn):
        try:
            spec = agent_spec_fn(agent_key)
        except (TypeError, AttributeError):
            spec = agent_spec_fn(session)

    tag = None
    color = None
    fg = None
    if isinstance(spec, dict):
        tag = spec.get("tag") or spec.get("short") or spec.get("badge") or spec.get("code") or spec.get("label")
        color = spec.get("color") or spec.get("bg") or spec.get("accent") or spec.get("tint")
        fg = spec.get("fg") or spec.get("text")
    elif isinstance(spec, (tuple, list)) and len(spec) >= 2:
        tag, color = spec[0], spec[1]
        fg = spec[2] if len(spec) >= 3 else None
    elif spec is not None:
        tag = getattr(spec, "tag", None) or getattr(spec, "short", None) or getattr(spec, "badge", None)
        color = getattr(spec, "color", None) or getattr(spec, "bg", None) or getattr(spec, "accent", None)
        fg = getattr(spec, "fg", None) or getattr(spec, "text", None)

    default_tag, default_color = _DEFAULT_AGENT_SPECS.get(
        str(agent_key).lower(),
        (str(agent_key)[:3].upper() or "AGT", (90, 88, 82)),
    )
    resolved_tag = str(tag or default_tag)[:4].upper()
    resolved_color = tuple(color) if color else default_color
    resolved_fg = tuple(fg) if fg else _contrast_fg(resolved_color)
    return str(agent_key), resolved_tag, resolved_color, resolved_fg


def _compact_model(model):
    if not model:
        return ""
    text = str(model).strip()
    text = re.sub(r"^(?:claude|gemini)-", "", text, flags=re.IGNORECASE)
    text = re.sub(r"-\d{8}$", "", text)
    return text[:12]


def _draw_centered_text(draw, x, y, box_w, box_h, text, font, fill):
    bbox = draw.textbbox((0, 0), text, font=font)
    text_w = bbox[2] - bbox[0]
    text_h = bbox[3] - bbox[1]
    tx = x + (box_w - text_w) / 2 - bbox[0]
    ty = y + (box_h - text_h) / 2 - bbox[1]
    draw.text((tx, ty), text, font=font, fill=fill)


def _draw_pill(draw, x, y, text, font, bg, fg, pad_x=5, height=14, radius=4, outline=None):
    box_w = int(round(draw.textlength(text, font=font) + pad_x * 2))
    draw.rounded_rectangle([x, y, x + box_w, y + height], radius=radius, fill=bg, outline=outline)
    _draw_centered_text(draw, x, y, box_w, height, text, font, fg)
    return box_w


def _muted_pill_bg(theme):
    if theme.get("daylight", True):
        return (230, 228, 220)
    return (30, 32, 54)


def _render_layer(layer_cache_fn, key, size, background, painter):
    if callable(layer_cache_fn):
        return layer_cache_fn(key, size, background, painter)
    layer = Image.new("RGBA", size, background)
    painter(ImageDraw.Draw(layer))
    return layer


def _paint_pro_header(draw, width, session, others, theme, state_badges, agent_spec_fn, fonts, fit_fn, blink):
    font_title, font_text, font_plaque = fonts
    draw.rectangle([0, 0, width, HEADER_HEIGHT], fill=theme["header_bg"])

    state = getattr(session, "state", "idle")
    label, badge_bg, badge_fg = state_badges.get(state, (str(state).upper(), (90, 88, 82), _PAPER))
    if blink:
        badge_bg, badge_fg = badge_fg, badge_bg
    badge_w = int(round(draw.textlength(label, font=font_text) + 12))
    badge_x = width - 8 - badge_w
    draw.rounded_rectangle([badge_x, 4, width - 8, 20], radius=4, fill=badge_bg)
    _draw_centered_text(draw, badge_x, 4, badge_w, 16, label, font_text, badge_fg)

    x = 8
    _, agent_tag, agent_color, agent_fg = _resolve_agent_spec(agent_spec_fn, session)
    tag_w = _draw_pill(draw, x, 5, agent_tag, font_plaque, agent_color, agent_fg, pad_x=5, height=14, radius=4)
    x += tag_w + 5

    model_str = _compact_model(getattr(session, "model", ""))
    if model_str:
        model_w = int(round(draw.textlength(model_str, font=font_plaque) + 10))
        if badge_x - (x + model_w + 6) >= 88:
            _draw_pill(draw, x, 5, model_str, font_plaque, _muted_pill_bg(theme), theme["header_muted"],
                       pad_x=5, height=14, radius=4)
            x += model_w + 6

    project = getattr(session, "project", "") or ""
    activity = getattr(session, "activity", "") or ""
    max_proj_w = max(36, min(150, badge_x - x - 10))
    title = fit_fn(draw, project, font_title, max_proj_w)
    draw.text((x, 4), title, font=font_title, fill=theme["header_text"])
    x += int(round(draw.textlength(title, font=font_title))) + 6

    avail_activity = badge_x - x - 10
    if activity and avail_activity >= 28:
        act_text = fit_fn(draw, "· " + activity, font_text, avail_activity)
        draw.text((x, 6), act_text, font=font_text, fill=theme["header_muted"])

    chip_list = list(others or ())[:MAX_OTHER_CHIPS]
    if not chip_list:
        return
    chip_y = HEADER_HEIGHT + 4
    chip_h = 15
    chip_x = 8
    gap = 6
    max_chip_w = min(130, (width - 16 - gap * (len(chip_list) - 1)) // len(chip_list))
    for other in chip_list:
        other_state = getattr(other, "state", "idle")
        dot_color = state_badges.get(other_state, ("", (90, 88, 82), _PAPER))[1]
        _, other_tag, other_color, _ = _resolve_agent_spec(agent_spec_fn, other)
        tag_part = other_tag + " "
        tag_w_px = draw.textlength(tag_part, font=font_plaque)
        proj_budget = max(18, max_chip_w - 18 - tag_w_px)
        proj_text = fit_fn(draw, getattr(other, "project", "") or "", font_plaque, proj_budget)
        chip_w = int(round(18 + tag_w_px + draw.textlength(proj_text, font=font_plaque)))
        if chip_x + chip_w > width - 8:
            break
        draw.rounded_rectangle([chip_x, chip_y, chip_x + chip_w, chip_y + chip_h], radius=7, fill=theme["chip_bg"])
        draw.ellipse([chip_x + 4, chip_y + 4, chip_x + 11, chip_y + 11], fill=dot_color)
        draw.text((chip_x + 14, chip_y + 2), tag_part, font=font_plaque, fill=other_color)
        draw.text((chip_x + 14 + tag_w_px, chip_y + 2), proj_text, font=font_plaque, fill=theme["chip_text"])
        chip_x += chip_w + gap


def draw_pro_header(view, session, others, theme, state_badges, agent_spec_fn, fonts, fit_text, now, layer_cache_fn):
    """Composite the compact 24px pro header bar and second-row session chips onto ``view``."""
    width = view.width
    fit_fn = fit_text or _default_fit_text
    unpacked = _unpack_fonts(fonts)
    blink = getattr(session, "state", "idle") == "waiting" and bool(int(now * 2) % 2)
    agent_key, _, _, _ = _resolve_agent_spec(agent_spec_fn, session)
    model_str = _compact_model(getattr(session, "model", ""))
    chip_list = list(others or ())[:MAX_OTHER_CHIPS]
    others_key = tuple(
        (
            getattr(other, "session_id", getattr(other, "project", "")),
            getattr(other, "agent", ""),
            getattr(other, "project", ""),
            getattr(other, "state", "idle"),
        )
        for other in chip_list
    )
    key = (
        "pro_header",
        width,
        getattr(session, "state", "idle"),
        blink,
        agent_key,
        model_str,
        getattr(session, "project", ""),
        getattr(session, "activity", ""),
        others_key,
        theme.get("header_bg"),
    )
    layer = _render_layer(
        layer_cache_fn,
        key,
        (width, HEADER_HEIGHT + 22),
        (0, 0, 0, 0),
        lambda draw: _paint_pro_header(
            draw, width, session, chip_list, theme, state_badges, agent_spec_fn, unpacked, fit_fn, blink
        ),
    )
    view.alpha_composite(layer, (0, 0))


def _format_room_badge(avatar, room_badge, ui):
    if isinstance(room_badge, str) and room_badge.strip():
        return room_badge.strip()
    if isinstance(room_badge, (tuple, list)) and len(room_badge) >= 2:
        floor, archetype = room_badge[0], room_badge[1]
        floor_label = f"F{floor}" if isinstance(floor, int) else str(floor)
        return f"{floor_label} · {archetype}" if archetype else floor_label
    if isinstance(room_badge, dict):
        floor = room_badge.get("floor")
        archetype = room_badge.get("archetype") or room_badge.get("label") or room_badge.get("name") or ""
        if floor is not None and archetype:
            floor_label = f"F{floor}" if isinstance(floor, int) else str(floor)
            return f"{floor_label} · {archetype}"
        if archetype:
            return str(archetype)
    if getattr(avatar, "indoors", False):
        return str((ui or {}).get("inside", "inside")).upper()
    return ""


def _paint_pro_footer(draw, width, crumbs, room_text, active_count, theme, font_plaque, fit_fn):
    right_x = width - 8
    pills = []
    if active_count and active_count > 1:
        pills.append((f"{active_count} agents", _muted_pill_bg(theme), theme.get("chip_text", theme["crumb"]), None))
    if room_text:
        pills.append((room_text, theme.get("plaque_bg", theme["chip_bg"]), theme.get("plaque_text", theme["crumb"]),
                      theme.get("plaque_outline")))

    for text, bg, fg, outline in pills:
        pill_w = int(round(draw.textlength(text, font=font_plaque) + 10))
        x0 = right_x - pill_w
        if x0 < 96:
            break
        draw.rounded_rectangle([x0, 1, right_x, 15], radius=4, fill=bg, outline=outline)
        _draw_centered_text(draw, x0, 1, pill_w, 14, text, font_plaque, fg)
        right_x = x0 - 5

    max_crumb_w = max(40, right_x - 20)
    crumb_line = fit_fn(draw, crumbs, font_plaque, max_crumb_w)
    crumb_bg = theme.get("plaque_bg", theme["chip_bg"])
    crumb_bg_rgba = crumb_bg + (215,) if len(crumb_bg) == 3 else crumb_bg
    crumb_w = int(round(draw.textlength(crumb_line, font=font_plaque) + 10))
    draw.rounded_rectangle([6, 1, 6 + crumb_w, 15], radius=4, fill=crumb_bg_rgba, outline=theme.get("plaque_outline"))
    _draw_centered_text(draw, 6, 1, crumb_w, 14, crumb_line, font_plaque, theme.get("plaque_text", theme["crumb"]))


def draw_pro_footer(view, avatar, root_label, room_badge, active_count, theme, ui, font_plaque, fit_text, ground_y, layer_cache_fn):
    """Composite the bottom breadcrumb bar with optional indoor room badge and active-agent pill."""
    width = view.width
    fit_fn = fit_text or _default_fit_text
    street = tuple(getattr(avatar, "street", ()) or ())
    crumbs = " › ".join((root_label,) + street)
    room_text = _format_room_badge(avatar, room_badge, ui)
    count = int(active_count or 0)
    key = (
        "pro_footer",
        width,
        crumbs,
        room_text,
        count if count > 1 else 0,
        theme.get("crumb"),
        theme.get("plaque_bg"),
    )
    layer = _render_layer(
        layer_cache_fn,
        key,
        (width, 18),
        (0, 0, 0, 0),
        lambda draw: _paint_pro_footer(draw, width, crumbs, room_text, count, theme, font_plaque, fit_fn),
    )
    view.alpha_composite(layer, (0, ground_y + 7))


def draw_debug_overlay(draw, width, height, stats_dict, font):
    """Draw a dark translucent performance strip at bottom-right when debug mode is active."""
    stats = stats_dict or {}
    fps = float(stats.get("fps", 0.0))
    ms = float(stats.get("ms", stats.get("frame_ms", stats.get("render_ms", 0.0))))
    udp_ok = int(stats.get("udp_ok", 0))
    udp_drop = int(stats.get("udp_drop", stats.get("udp_dropped", 0)))
    cache = int(stats.get("cache", stats.get("cache_count", 0)))
    text = f"FPS {fps:.1f} · {ms:.1f}ms · UDP {udp_ok}/{udp_drop} · cache {cache}"

    active_font = font or ImageFont.load_default()
    pad_x = 6
    box_h = 15
    box_w = int(round(draw.textlength(text, font=active_font) + pad_x * 2))
    x0 = max(4, width - box_w - 6)
    y0 = max(4, height - box_h - 4)

    bg_rgba = (12, 14, 24, 205)
    fg_rgb = (210, 235, 245)
    target = getattr(draw, "_image", None)
    if target is not None and getattr(target, "mode", None) == "RGBA":
        patch = Image.new("RGBA", (box_w, box_h), (0, 0, 0, 0))
        patch_draw = ImageDraw.Draw(patch)
        patch_draw.rounded_rectangle([0, 0, box_w - 1, box_h - 1], radius=4, fill=bg_rgba)
        _draw_centered_text(patch_draw, 0, 0, box_w, box_h, text, active_font, fg_rgb + (255,))
        target.alpha_composite(patch, (x0, y0))
    elif target is not None and getattr(target, "mode", None) == "RGB":
        rgba_draw = ImageDraw.Draw(target, "RGBA")
        rgba_draw.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h], radius=4, fill=bg_rgba)
        _draw_centered_text(rgba_draw, x0, y0, box_w, box_h, text, active_font, fg_rgb)
    else:
        draw.rounded_rectangle([x0, y0, x0 + box_w, y0 + box_h], radius=4, fill=(12, 14, 24))
        _draw_centered_text(draw, x0, y0, box_w, box_h, text, active_font, fg_rgb)
