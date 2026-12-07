import numpy as np
from PIL import Image, ImageDraw

OUTLINE = (20, 19, 14)

AGENT_SPECS = {
    "claude": {"tag": "CLD", "label": "Claude", "color": (232, 108, 62), "hue": 16, "accessory": "antenna"},
    "gemini": {"tag": "GEM", "label": "Gemini", "color": (66, 133, 244), "hue": 216, "accessory": "star_crest"},
    "codex": {"tag": "CDX", "label": "Codex", "color": (16, 163, 127), "hue": 162, "accessory": "visor"},
    "opencode": {"tag": "OPC", "label": "OpenCode", "color": (124, 92, 250), "hue": 256, "accessory": "headphones"},
    "openclaw": {"tag": "OCW", "label": "OpenClaw", "color": (225, 58, 92), "hue": 348, "accessory": "claw_crest"},
    "hermes": {"tag": "HRM", "label": "Hermes", "color": (234, 170, 20), "hue": 42, "accessory": "winged_helm"},
    "local": {"tag": "LOC", "label": "Local", "color": (20, 184, 166), "hue": 172, "accessory": "cpu_chip"},
    "custom": {"tag": "AGT", "label": "Agent", "color": (148, 163, 184), "hue": 210, "accessory": "none"},
}

ORANGE_HUE_RANGE = (6, 20)
ORANGE_MIN_SATURATION = 180
ORANGE_BASE_HUE = 13

GREEN_HUE_RANGE = (95, 125)
GREEN_MIN_SATURATION = 100


def normalize_agent(name):
    """Normalizza il nome dell'agente in una chiave valida di AGENT_SPECS."""
    if name is None:
        return "claude"
    key = str(name).strip().lower()
    if not key:
        return "claude"
    return key if key in AGENT_SPECS else "custom"


def agent_spec(name):
    """Restituisce la configurazione visiva dell'agente normalizzato."""
    return AGENT_SPECS[normalize_agent(name)]


def format_agent_badge(agent, model=""):
    """Formatta un badge compatto (max 22 caratteri) come 'CLD · sonnet-4' o 'GEM'."""
    tag = agent_spec(agent)["tag"]
    model_text = str(model or "").strip()
    if not model_text:
        return tag
    badge = f"{tag} · {model_text}"
    if len(badge) <= 22:
        return badge
    return badge[:21] + "…"


def recolor_sprite_accent(image, target_hue):
    """Sposta in HSV gli accenti arancioni e verdi dello sprite lasciando intatti contorni, pelle e bianchi."""
    rgba = image.convert("RGBA")
    orig_arr = np.array(rgba)
    hsv = np.array(rgba.convert("RGB").convert("HSV"))
    hue = hsv[..., 0].astype(int)
    saturation = hsv[..., 1]

    orange = (hue >= ORANGE_HUE_RANGE[0]) & (hue <= ORANGE_HUE_RANGE[1]) & (saturation >= ORANGE_MIN_SATURATION)
    green = (hue >= GREEN_HUE_RANGE[0]) & (hue <= GREEN_HUE_RANGE[1]) & (saturation >= GREEN_MIN_SATURATION)
    mask = orange | green

    delta = round((target_hue % 360) / 360 * 256) - ORANGE_BASE_HUE
    hsv[..., 0] = np.where(mask, (hue + delta) % 256, hue).astype(np.uint8)

    recolored_rgb = np.array(Image.fromarray(hsv, "HSV").convert("RGB"))
    out_arr = orig_arr.copy()
    out_arr[mask, :3] = recolored_rgb[mask]
    return Image.fromarray(out_arr, "RGBA")


def _tint(color, amount):
    return tuple(max(0, min(255, round(c + (255 - c) * amount))) if amount >= 0
                 else max(0, min(255, round(c * (1 + amount)))) for c in color)


def _detect_head_anchor(image, facing):
    """Trova centro X e cima Y della testa dall'alpha channel, ignorando braccia alzate in cheer."""
    arr = np.array(image)
    h, w = arr.shape[:2]
    alpha = arr[..., 3] > 20

    # Nei frame di Edi (45px o 55px), la testa è spostata di ~6px dal centro verso il retro.
    expected_cx = (w // 2 - 6) if facing > 0 else (w - 1 - (w // 2 - 6))
    x_lo = max(0, expected_cx - 11)
    x_hi = min(w, expected_cx + 12)

    band = alpha[:min(h, 28), x_lo:x_hi]
    row_counts = band.sum(axis=1)
    head_rows = np.where(row_counts >= 6)[0]
    if len(head_rows) == 0:
        ys, xs = np.where(alpha)
        if len(ys) == 0:
            return w // 2, 0
        return int((xs.min() + xs.max()) // 2), int(ys.min())

    y_top = int(head_rows[0])
    crown_xs = np.where(band[y_top])[0] + x_lo
    cx = int((crown_xs.min() + crown_xs.max()) // 2)
    return cx, y_top


def _px(draw, x, y, fill, size=2):
    draw.rectangle([x, y, x + size - 1, y + size - 1], fill=fill)


def _draw_blocks(draw, cx, y_top, facing, blocks, palette):
    """Disegna blocchi pixel-art 2x2 relativi a (cx, y_top), specchiati automaticamente per facing."""
    for gx, gy, key in blocks:
        px = cx + (gx * 2 if facing > 0 else -gx * 2 - 1)
        py = y_top + gy * 2
        _px(draw, px, py, palette[key], size=2)


# Coordinate in unità griglia 2px relative a (cx, y_top), orientate per facing=+1 (destra).
_ACCESSORY_SHAPES = {
    "antenna": [
        (-4, 0, "o"), (-3, 0, "hi"), (-2, 0, "o"),
        (-3, 1, "c"), (-4, 1, "o"),
        (-3, 2, "o"), (-2, 2, "sh"),
    ],
    "star_crest": [
        (1, 0, "o"), (2, 0, "hi"), (3, 0, "o"),
        (0, 1, "o"), (1, 1, "c"), (2, 1, "hi"), (3, 1, "c"), (4, 1, "o"),
        (1, 2, "o"), (2, 2, "c"), (3, 2, "o"),
    ],
    "visor": [
        (-3, 5, "o"), (-2, 5, "sh"), (-1, 5, "o"), (0, 5, "c"), (1, 5, "hi"), (2, 5, "hi"), (3, 5, "c"), (4, 5, "o"),
        (-1, 6, "o"), (0, 6, "sh"), (1, 6, "c"), (2, 6, "c"), (3, 6, "sh"), (4, 6, "o"),
    ],
    "headphones": [
        (-4, 0, "o"), (-3, 0, "c"), (-2, 0, "hi"), (-1, 0, "c"), (0, 0, "c"), (1, 0, "o"),
        (-5, 1, "o"), (-4, 1, "c"), (1, 1, "c"), (2, 1, "o"),
        (-5, 2, "o"), (-4, 2, "sh"),
        (-5, 3, "o"), (-4, 3, "c"), (-3, 3, "o"),
        (-5, 4, "o"), (-4, 4, "hi"), (-3, 4, "c"), (-2, 4, "o"),
        (-5, 5, "o"), (-4, 5, "c"), (-3, 5, "sh"), (-2, 5, "o"),
        (-4, 6, "o"), (-3, 6, "o"),
    ],
    "claw_crest": [
        (-4, 0, "o"), (-3, 0, "hi"), (3, 0, "hi"), (4, 0, "o"),
        (-4, 1, "o"), (-3, 1, "c"), (-2, 1, "o"), (2, 1, "o"), (3, 1, "c"), (4, 1, "o"),
        (-3, 2, "o"), (-2, 2, "sh"), (-1, 2, "o"), (0, 2, "c"), (1, 2, "o"), (2, 2, "sh"), (3, 2, "o"),
    ],
    "winged_helm": [
        (-6, 1, "o"), (-5, 1, "hi"), (-4, 1, "o"), (4, 1, "o"), (5, 1, "hi"), (6, 1, "o"),
        (-7, 2, "o"), (-6, 2, "hi"), (-5, 2, "c"), (-4, 2, "c"), (-3, 2, "o"),
        (3, 2, "o"), (4, 2, "c"), (5, 2, "c"), (6, 2, "hi"), (7, 2, "o"),
        (-6, 3, "o"), (-5, 3, "sh"), (-4, 3, "c"), (-3, 3, "sh"),
        (3, 3, "sh"), (4, 3, "c"), (5, 3, "sh"), (6, 3, "o"),
        (-5, 4, "o"), (-4, 4, "o"), (4, 4, "o"), (5, 4, "o"),
    ],
    "cpu_chip": [
        (0, 0, "o"), (1, 0, "sh"), (2, 0, "o"), (3, 0, "sh"),
        (-1, 1, "o"), (0, 1, "c"), (1, 1, "hi"), (2, 1, "c"), (3, 1, "o"),
        (-1, 2, "o"), (0, 2, "sh"), (1, 2, "c"), (2, 2, "sh"), (3, 2, "o"),
        (0, 3, "o"), (1, 3, "o"), (2, 3, "o"), (3, 3, "o"),
    ],
}


def add_accessory(image, accessory, color, facing=1):
    """Disegna un accessorio pixel-art su griglia 2px ancorato alla testa dello sprite."""
    result = image.copy().convert("RGBA")
    blocks = _ACCESSORY_SHAPES.get(accessory)
    if not blocks:
        return result
    cx, y_top = _detect_head_anchor(result, facing)
    palette = {
        "o": OUTLINE + (255,),
        "c": tuple(color) + (255,),
        "hi": _tint(color, 0.45) + (255,),
        "sh": _tint(color, -0.35) + (255,),
    }
    draw = ImageDraw.Draw(result)
    _draw_blocks(draw, cx, y_top, facing, blocks, palette)
    return result


class AgentSpriteBank:
    """Cache pigra delle varianti sprite per ogni tipo di agente."""

    def __init__(self, base_sprites):
        self.base_sprites = base_sprites
        self._cache = {}

    def get(self, agent_name):
        key = normalize_agent(agent_name)
        if key in self._cache:
            return self._cache[key]
        if key == "claude":
            self._cache[key] = self.base_sprites
            return self.base_sprites

        spec = AGENT_SPECS[key]
        hue = spec["hue"]
        color = spec["color"]
        accessory = spec["accessory"]

        def transform(frame, facing):
            recolored = recolor_sprite_accent(frame, hue)
            if accessory == "none":
                return recolored
            return add_accessory(recolored, accessory, color, facing=facing)

        variant = {}
        for pose_key, value in self.base_sprites.items():
            if pose_key == "fallen":
                variant[pose_key] = recolor_sprite_accent(value, hue)
                continue
            facing = -1 if pose_key.endswith("_left") else 1
            if isinstance(value, list):
                variant[pose_key] = [transform(frame, facing) for frame in value]
            else:
                variant[pose_key] = transform(value, facing)

        self._cache[key] = variant
        return variant


def draw_agent_tag(draw, center_x, top_y, agent, model, font, dark=False):
    """Disegna una piccola pillola arrotondata sopra la testa dell'agente con colore e tag dedicati."""
    spec = agent_spec(agent)
    bg = spec["color"]
    luminance = 0.299 * bg[0] + 0.587 * bg[1] + 0.114 * bg[2]
    fg = OUTLINE if luminance >= 150 else (247, 247, 244)
    outline = (247, 247, 244) if dark else OUTLINE

    text = format_agent_badge(agent, model)
    bbox = draw.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    pad_x, pad_y = 5, 2
    pill_w = tw + pad_x * 2
    pill_h = max(12, th + pad_y * 2)

    bottom = int(round(top_y - 3))
    top = bottom - pill_h
    left = int(round(center_x - pill_w / 2))
    right = int(round(left + pill_w))

    draw.rounded_rectangle([left, top, right, bottom], radius=4, fill=bg, outline=outline)
    text_x = left + pad_x - bbox[0]
    text_y = top + (pill_h - th) // 2 - bbox[1]
    draw.text((text_x, text_y), text, font=font, fill=fg)
