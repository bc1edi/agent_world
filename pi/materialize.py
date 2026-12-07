"""Comparsa e scomparsa: ologramma per ciò che nasce, rogo e mucchio di cenere per ciò che non serve più."""
import numpy as np
from PIL import Image, ImageDraw

HOLOGRAM_SECONDS = 2.0
BURN_SECONDS = 1.8
ASH_SECONDS = 2.5
GONE_SECONDS = BURN_SECONDS + ASH_SECONDS
FLAME_HEIGHT = 30

HOLOGRAM_TINT = np.array([40, 205, 255], dtype=np.float32)
SOLIDIFY_FROM = 0.7
FLAME_COLORS = [(200, 40, 20), (245, 110, 0), (255, 205, 40)]
ASH_COLORS = [(92, 88, 86), (128, 124, 120), (60, 56, 56), (168, 164, 158)]


def pseudo(index, salt=0):
    value = np.sin(index * 12.9898 + salt * 78.233) * 43758.5453
    return float(value - np.floor(value))


def hologram(sprite, age):
    """Si disegna dal basso come proiezione azzurra a righe, poi diventa solido."""
    progress = min(1.0, age / HOLOGRAM_SECONDS)
    pixels = np.asarray(sprite, dtype=np.float32)
    light = pixels[..., :3].mean(axis=2, keepdims=True) / 255
    projected = np.empty_like(pixels)
    projected[..., :3] = np.clip(HOLOGRAM_TINT * (0.55 + light * 0.8), 0, 255)
    projected[..., 3] = pixels[..., 3] * 0.8
    rows = np.arange(sprite.height)
    scanline = (rows + int(age * 30)) % 4 == 0
    projected[scanline, :, 3] *= 0.25
    revealed_top = int(sprite.height * (1 - min(1.0, progress / 0.55)))
    projected[:revealed_top, :, 3] = 0
    edge = projected[revealed_top:revealed_top + 2]
    edge[..., :3] = 255
    if int(age * 14) % 5 == 0:
        band = int(pseudo(int(age * 14)) * max(1, sprite.height - 8))
        projected[band:band + 7] = np.roll(projected[band:band + 7], 3, axis=1)
    if progress > SOLIDIFY_FROM:
        solid = (progress - SOLIDIFY_FROM) / (1 - SOLIDIFY_FROM)
        projected = projected * (1 - solid) + pixels * solid
    return Image.fromarray(projected.astype(np.uint8), "RGBA")


def burn(sprite, age):
    """Le fiamme consumano dall'alto in basso; resta un mucchio di cenere che fuma e poi svanisce.

    L'immagine restituita è più alta dello sprite: va appoggiata sulla stessa base.
    """
    canvas = Image.new("RGBA", (sprite.width, sprite.height + FLAME_HEIGHT))
    progress = min(1.0, age / BURN_SECONDS)
    fade = 1.0 if age < GONE_SECONDS - 0.8 else max(0.0, (GONE_SECONDS - age) / 0.8)
    draw = ImageDraw.Draw(canvas)
    if progress < 1.0:
        pixels = np.array(sprite, dtype=np.float32)
        columns = np.arange(sprite.width)
        jagged = (np.sin(columns * 0.55 + age * 9) * 4 + np.sin(columns * 0.21 - age * 5) * 3).astype(int)
        edge = int(sprite.height * progress) + jagged
        rows = np.arange(sprite.height)[:, None]
        pixels[..., 3][rows < edge[None, :]] = 0
        char = np.clip(1 - (rows - edge[None, :]) / 26, 0, 1)[..., None]
        pixels[..., :3] = pixels[..., :3] * (1 - 0.35 * progress)
        pixels[..., :3] = pixels[..., :3] * (1 - char) + np.array([60, 20, 8], dtype=np.float32) * char
        canvas.alpha_composite(Image.fromarray(pixels.astype(np.uint8), "RGBA"), (0, FLAME_HEIGHT))
        _flames(draw, canvas.width, FLAME_HEIGHT + np.clip(edge, 0, sprite.height - 1), np.asarray(sprite)[..., 3], age)
    _ash(draw, canvas.width, canvas.height, progress, age, fade)
    return canvas


def _flames(draw, width, edge_rows, alpha, age):
    solid_columns = np.flatnonzero(alpha.max(axis=0) > 40)
    if not solid_columns.size:
        return
    step = 7
    for index, x in enumerate(range(int(solid_columns[0]), int(solid_columns[-1]) + 1, step)):
        base = int(edge_rows[min(x, width - 1)]) + 4
        flicker = pseudo(index, int(age * 12))
        for layer, color in enumerate(FLAME_COLORS):
            height = (24 - layer * 7) * (0.6 + flicker * 0.7)
            half = 6 - layer * 1.6
            sway = (pseudo(index, int(age * 12) + layer) - 0.5) * 6
            draw.polygon([(x - half, base), (x + sway, base - height), (x + half, base)], fill=color + (255,))
    for index in range(10):
        life = (age * 1.4 + pseudo(index, 3)) % 1.0
        x = solid_columns[0] + pseudo(index, 5) * (solid_columns[-1] - solid_columns[0]) + np.sin(age * 4 + index) * 4
        y = int(edge_rows[int(min(max(x, 0), width - 1))]) - life * 34
        draw.rectangle([x, y, x + 2, y + 2], fill=(255, 170, 30, int(255 * (1 - life))))


def _ash(draw, width, bottom, progress, age, fade):
    half = width * 0.36 * (0.3 + 0.7 * progress)
    height = 14 * progress
    middle = width / 2
    if height >= 2:
        draw.pieslice([middle - half, bottom - height, middle + half, bottom + height], 180, 360,
                      fill=ASH_COLORS[0] + (int(255 * fade),))
        for index in range(int(40 * progress)):
            offset = (pseudo(index, 11) - 0.5) * 2 * half * 0.85
            room_above = height * (1 - (offset / half) ** 2) ** 0.5
            x, y = middle + offset, bottom - 2 - pseudo(index, 13) * max(0.0, room_above - 2)
            draw.rectangle([x, y, x + 2, y + 1], fill=ASH_COLORS[1 + index % 3] + (int(255 * fade),))
        if int(age * 6) % 2:
            draw.rectangle([middle - 5, bottom - 5, middle - 3, bottom - 3], fill=(255, 120, 0, int(255 * fade)))
    if age > BURN_SECONDS * 0.6:
        for index in range(3):
            life = (age * 0.6 + index / 3) % 1.0
            x = middle + (pseudo(index, 17) - 0.5) * half + np.sin(age * 2 + index) * 5
            y = bottom - height - life * 34
            size = 3 + life * 5
            draw.ellipse([x - size, y - size, x + size, y + size], fill=(120, 116, 118, int(110 * (1 - life) * fade)))
