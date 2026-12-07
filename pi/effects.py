import math

DURATIONS = {"commit": 2.6, "push": 3.2, "tests_ok": 2.8, "smoke": 3.0}
SPARK_COLORS = [(255, 120, 40), (44, 201, 126), (255, 214, 0), (0, 220, 235), (240, 80, 190), (250, 250, 245)]
CONFETTI_COLORS = [(44, 201, 126), (245, 78, 0), (255, 214, 0), (250, 250, 245), (0, 200, 220)]
SMOKE_TONES = [(70, 70, 74), (96, 96, 100), (126, 126, 130)]
BURST_RAYS = 24
GRAVITY = 70


def pseudo(index, salt):
    value = math.sin(index * 12.9898 + salt * 78.233) * 43758.5453
    return value - math.floor(value)


def burst(draw, center_x, center_y, age, radius, seed):
    if age < 0 or age > 1.2:
        return
    fade = 1 - age / 1.2
    for ray in range(BURST_RAYS):
        angle = ray * 2 * math.pi / BURST_RAYS + seed
        reach = radius * (0.6 + 0.4 * pseudo(ray, seed + 1)) * (1 - (1 - age / 1.2) ** 2)
        x = center_x + math.cos(angle) * reach
        y = center_y + math.sin(angle) * reach + GRAVITY * age * age * 0.4
        size = 4 if fade > 0.6 else 3 if fade > 0.35 else 2
        color = SPARK_COLORS[(ray + seed) % len(SPARK_COLORS)]
        tail_x = x - math.cos(angle) * size * 1.5
        tail_y = y - math.sin(angle) * size * 1.5
        draw.line([tail_x, tail_y, x, y], fill=color, width=1)
        draw.rectangle([x, y, x + size - 1, y + size - 1], fill=color)


def fireworks(draw, x, top, age):
    for index, (dx, dy, delay) in enumerate(((-55, -70, 0.0), (5, -105, 0.5), (60, -65, 1.0))):
        burst(draw, x + dx, top + dy, age - delay, 58, index * 2)


def rocket(draw, x, ground, top, age):
    launch_x = x + 46
    peak_y = top - 70
    climb = 1.3
    if age < climb:
        progress = (age / climb) ** 1.6
        y = ground - (ground - peak_y) * progress
        for index in range(6):
            trail_y = y + 12 + index * 5
            wobble = math.sin(age * 30 + index) * 2
            color = (255, 214, 0) if index < 3 else (255, 120, 40) if index < 5 else (150, 150, 150)
            draw.rectangle([launch_x - 2 + wobble, trail_y, launch_x + 1 + wobble, trail_y + 2], fill=color)
        draw.rectangle([launch_x - 3, y, launch_x + 2, y + 11], fill=(250, 250, 245), outline=(20, 19, 14))
        draw.polygon([(launch_x - 3, y), (launch_x + 2, y), (launch_x, y - 6)], fill=(245, 78, 0), outline=(20, 19, 14))
        draw.rectangle([launch_x - 1, y + 4, launch_x, y + 6], fill=(0, 200, 220))
        draw.polygon([(launch_x - 3, y + 11), (launch_x - 6, y + 14), (launch_x - 3, y + 8)], fill=(245, 78, 0))
        draw.polygon([(launch_x + 2, y + 11), (launch_x + 5, y + 14), (launch_x + 2, y + 8)], fill=(245, 78, 0))
        return
    burst(draw, launch_x, peak_y, age - climb, 70, 1)
    burst(draw, launch_x, peak_y, age - climb - 0.3, 40, 3)


def confetti(draw, x, top, age):
    for index in range(80):
        start_x = x - 140 + pseudo(index, 1) * 280
        delay = pseudo(index, 2) * 0.6
        local = age - delay
        if local < 0 or local > 2.2:
            continue
        y = top - 140 + local * (90 + pseudo(index, 3) * 60)
        sway = math.sin(local * 3 + index) * 6
        color = CONFETTI_COLORS[index % len(CONFETTI_COLORS)]
        flip = int(local * 5 + index) % 2
        draw.rectangle([start_x + sway, y, start_x + sway + (3 if flip else 1), y + (1 if flip else 3)], fill=color)


def smoke(draw, x, top, age):
    for puff in range(9):
        delay = puff * 0.22
        local = age - delay
        if local < 0 or local > 1.6:
            continue
        rise = local * 26
        radius = 6 + local * 7
        cx = x + math.sin(puff * 2.1 + local * 2) * 10 + (puff % 3 - 1) * 6
        cy = top + 6 - rise
        tone = SMOKE_TONES[min(2, int(local / 0.55))]
        draw.ellipse([cx - radius, cy - radius, cx + radius, cy + radius], fill=tone)
    for spark in range(6):
        local = age - spark * 0.07
        if 0 <= local < 0.5:
            angle = -math.pi / 2 + (pseudo(spark, 4) - 0.5) * 2.4
            sx = x + math.cos(angle) * local * 70
            sy = top + 10 + math.sin(angle) * local * 70 + local * local * 90
            draw.rectangle([sx, sy, sx + 1, sy + 1], fill=(255, 150, 40) if spark % 2 else (255, 214, 0))


DRAWERS = {"commit": lambda draw, x, top, ground, age: fireworks(draw, x, top, age),
           "push": lambda draw, x, top, ground, age: rocket(draw, x, ground, top, age),
           "tests_ok": lambda draw, x, top, ground, age: confetti(draw, x, top, age),
           "smoke": lambda draw, x, top, ground, age: smoke(draw, x, top, age)}


def draw_effects(draw, effects, x, top, ground, now):
    for kind, started_at in effects:
        age = now - started_at
        if 0 <= age < DURATIONS[kind]:
            DRAWERS[kind](draw, x, top, ground, age)


def live_effects(effects, now):
    return [(kind, started_at) for kind, started_at in effects if now - started_at < DURATIONS[kind]]
