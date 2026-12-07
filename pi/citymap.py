"""Mappa a graticolato della home: pianta dall'alto e vista isometrica 2.5D.

Il calcolo della città (layout) è separato dal disegno. Il fondo si disegna
una volta sola ogni volta che cambia map.json (o ogni 30 minuti, per aggiornare
le recenze); ogni fotogramma aggiunge soltanto i pin degli agenti, le luci che
lampeggiano e le auto.
"""
import math
import random
import zlib
from dataclasses import dataclass, field

from PIL import Image, ImageDraw

WIDTH, HEIGHT = 480, 320
MAP_TOP, MAP_BOTTOM = 26, 306
DECUMANO_Y = 166
CARDO_X = 272
PLAZA_HALF = (17, 9)
RIVER_HALF = 7
RIVER_WOBBLE = 5
SHORE_GAP = 18
NEW_BANK_SECONDS = 60 * 86400
HOT_SECONDS = 2 * 86400
MAX_DISTRICTS = 40
MAX_CHILDREN = 24
MAX_DEPTH = 3
FLAT_PITCH = 4
ISO_WORLD = 100.0
ISO_PITCH = 14.0
ISO_ALLEY = 3.0
ISO_SX = 1.65
ISO_SY = 0.825
ISO_CX = WIDTH / 2.0
ISO_CY = 184.0
ISO_CACHE_LIMIT = 8
IDLE_MAP_CYCLE_SECONDS = 40
IDLE_FLAT_SECONDS = 22
LIT_WINDOW = (255, 214, 120)
FILLER_DENSITY = 0.7
OLD_FADE = {"quiet": 0.4, "asleep": 0.65}


@dataclass
class CityStyle:
    daylight: bool
    bg: tuple
    road: tuple
    plot_new: tuple
    plot_old: tuple
    block_new: tuple
    block_old: tuple
    filler_new: tuple
    filler_old: tuple
    water: tuple
    water_edge: tuple
    text: tuple
    muted: tuple
    label_bg: tuple
    label_text: tuple
    accent: tuple
    paper: tuple
    type_colors: dict
    legend: list
    font_label: object
    font_title: object
    fit_text: object
    protagonist_name: str
    mark: tuple = (20, 19, 14)


def mix(first, second, amount):
    return tuple(int(a + (b - a) * amount) for a, b in zip(first, second))


def shade(color, factor):
    return tuple(int(channel * factor) for channel in color)


def seed_of(name):
    return zlib.crc32(name.encode())


def inset(rect, amount):
    return (rect[0] + amount, rect[1] + amount, rect[2] - amount, rect[3] - amount)


def overlaps(box, others):
    return any(box[0] < other[2] and box[2] > other[0] and box[1] < other[3] and box[3] > other[1] for other in others)


@dataclass
class Node:
    name: str
    kind: str
    building_type: str
    floors: int
    dirty: int
    modified: float
    children: list = field(default_factory=list)
    weight: float = 1.0

    @property
    def color_key(self):
        if self.kind in ("project", "vault", "warehouse", "hidden"):
            return self.kind
        return self.building_type or "folder"

    @property
    def size(self):
        return 2 + self.weight ** 0.55

    def is_new(self, now):
        return bool(self.modified) and now - self.modified < NEW_BANK_SECONDS

    def is_hot(self, now):
        return bool(self.modified) and now - self.modified < HOT_SECONDS


def build_nodes(raw_nodes, depth=1):
    nodes = []
    for raw in raw_nodes:
        children = build_nodes(raw.get("c", []), depth + 1) if depth < MAX_DEPTH else []
        children = sorted(children, key=lambda child: -child.weight)[:MAX_CHILDREN]
        weight = 1 + sum(child.weight for child in children)
        nodes.append(Node(raw["n"], raw.get("k", "folder"), raw.get("t"), raw.get("f", 0), raw.get("d", 0),
                          raw.get("m", 0.0), children, weight))
    return nodes


def treemap(items, rect, weight):
    """Divide un rettangolo in parti proporzionali ai pesi, tagliando sempre il lato più lungo."""
    if not items:
        return []
    if len(items) == 1:
        return [(items[0], rect)]
    ordered = sorted(items, key=lambda item: -weight(item))
    total = sum(weight(item) for item in ordered)
    running, split = 0.0, 1
    for index, item in enumerate(ordered[:-1]):
        running += weight(item)
        split = index + 1
        if running >= total / 2:
            break
    first, second = ordered[:split], ordered[split:]
    share = sum(weight(item) for item in first) / total
    x0, y0, x1, y1 = rect
    if x1 - x0 >= y1 - y0:
        cut = x0 + (x1 - x0) * share
        return treemap(first, (x0, y0, cut, y1), weight) + treemap(second, (cut, y0, x1, y1), weight)
    cut = y0 + (y1 - y0) * share
    return treemap(first, (x0, y0, x1, cut), weight) + treemap(second, (x0, cut, x1, y1), weight)


@dataclass
class Lot:
    rect: tuple
    color_key: str = "folder"
    floors: int = 0
    new: bool = False
    hot: bool = False
    dirty: int = 0
    level: str = "recent"
    filler: bool = False
    height_jitter: float = 1.0


@dataclass
class Block:
    name: str
    rect: tuple
    new: bool


@dataclass
class DistrictLayout:
    node: Node
    rect: tuple
    new: bool
    blocks: list
    lots: list


def recency_level(modified, now):
    if not modified:
        return "asleep"
    age = now - modified
    if age < NEW_BANK_SECONDS:
        return "recent"
    return "quiet" if age < 365 * 86400 else "asleep"


def fill_block(node, rect, now, pitch, lots):
    x0, y0, x1, y1 = rect
    columns = max(1, int((x1 - x0) // pitch))
    rows = max(1, int((y1 - y0) // pitch))
    cell_w, cell_h = (x1 - x0) / columns, (y1 - y0) / rows
    gap = pitch * 0.15
    rng = random.Random(seed_of(node.name))
    real = node.children or [node]
    cells = list(range(columns * rows))
    chosen = rng.sample(cells, min(len(real), len(cells)))
    real_by_cell = dict(zip(chosen, sorted(real, key=lambda child: -child.weight)))
    for cell in cells:
        column, row = cell % columns, cell // columns
        rect_cell = (x0 + column * cell_w + gap, y0 + row * cell_h + gap, x0 + (column + 1) * cell_w - gap, y0 + (row + 1) * cell_h - gap)
        owner = real_by_cell.get(cell)
        if owner is not None:
            lots.append(Lot(rect_cell, owner.color_key, owner.floors, owner.is_new(now), owner.is_hot(now), owner.dirty,
                            recency_level(owner.modified, now), height_jitter=0.85 + 0.3 * rng.random()))
        elif rng.random() < FILLER_DENSITY:
            lots.append(Lot(rect_cell, filler=True, floors=0, new=node.is_new(now), height_jitter=0.5 + rng.random()))


def layout_district(node, rect, now, pitch, alley):
    blocks, lots = [], []
    children = node.children or [node]
    for child, cell in treemap(children, rect, lambda item: item.size):
        block_rect = inset(cell, alley)
        if block_rect[2] - block_rect[0] < 1 or block_rect[3] - block_rect[1] < 1:
            continue
        blocks.append(Block(child.name, block_rect, child.is_new(now)))
        fill_block(child, block_rect, now, pitch, lots)
    return blocks, lots


class City:
    """Posiziona i quartieri: sponda vecchia a sinistra del fiume, sponda nuova a destra."""

    def __init__(self, raw_streets, now):
        nodes = sorted(build_nodes(raw_streets), key=lambda node: -node.weight)[:MAX_DISTRICTS]
        new_nodes = [node for node in nodes if node.is_new(now)]
        old_nodes = [node for node in nodes if not node.is_new(now)]
        old_share = sum(n.size for n in old_nodes) / max(1.0, sum(n.size for n in nodes))
        self.river_base = max(128, min(200, int(118 + 190 * old_share)))
        old_right, new_left = self.river_base - SHORE_GAP, self.river_base + SHORE_GAP
        upper, lower = (MAP_TOP + 3, DECUMANO_Y - 3), (DECUMANO_Y + 3, MAP_BOTTOM - 3)
        old_cells = [(3, upper[0], old_right, upper[1]), (3, lower[0], old_right, lower[1])]
        new_cells = [(new_left, upper[0], CARDO_X - 3, upper[1]), (new_left, lower[0], CARDO_X - 3, lower[1]),
                     (CARDO_X + 3, upper[0], WIDTH - 3, upper[1]), (CARDO_X + 3, lower[0], WIDTH - 3, lower[1])]
        self.districts = []
        for group, cells, is_new in ((old_nodes, old_cells, False), (new_nodes, new_cells, True)):
            for node, rect in self._spread(group, cells):
                blocks, lots = layout_district(node, inset(rect, 2), now, FLAT_PITCH, 1)
                self.districts.append(DistrictLayout(node, inset(rect, 2), is_new, blocks, lots))

    @staticmethod
    def _spread(nodes, cells):
        area = lambda cell: (cell[2] - cell[0]) * (cell[3] - cell[1])
        total_weight, total_area = sum(n.size for n in nodes), sum(area(c) for c in cells)
        assigned = {index: [] for index in range(len(cells))}
        given = [0.0] * len(cells)
        for node in sorted(nodes, key=lambda n: -n.size):
            index = max(range(len(cells)), key=lambda i: area(cells[i]) / total_area * total_weight - given[i])
            assigned[index].append(node)
            given[index] += node.size
        placed = []
        for index, group in assigned.items():
            placed.extend(treemap(group, cells[index], lambda n: n.size))
        return placed

    def river_x(self, y):
        return self.river_base + RIVER_WOBBLE * math.sin(y / 38.0)

    def district(self, name):
        return next((item for item in self.districts if item.node.name == name), None)

    def locate(self, path):
        """Centro (x, y) del quartiere o isolato indicato dal percorso del protagonista."""
        district = self.district(path[0]) if path else None
        if district is None:
            return CARDO_X, DECUMANO_Y
        if len(path) > 1:
            block = next((item for item in district.blocks if item.name == path[1]), None)
            if block:
                return (block.rect[0] + block.rect[2]) / 2, (block.rect[1] + block.rect[3]) / 2
        rect = district.rect
        return (rect[0] + rect[2]) / 2, (rect[1] + rect[3]) / 2

    def hottest_district(self):
        return max(self.districts, key=lambda item: item.node.modified, default=None)


def lot_color(style, lot, new_bank_context):
    if lot.filler:
        return style.filler_new if lot.new else style.filler_old
    base = style.type_colors.get(lot.color_key, style.type_colors.get("folder", style.accent))
    if lot.new:
        return base
    return mix(base, style.block_old, OLD_FADE.get(lot.level, 0.5))


def flat_rect(rect):
    x0, y0 = int(round(rect[0])), int(round(rect[1]))
    return x0, y0, max(x0 + 1, int(round(rect[2]))) - 1, max(y0 + 1, int(round(rect[3]))) - 1


def draw_legend(draw, style):
    draw.rectangle([0, MAP_BOTTOM, WIDTH, HEIGHT], fill=style.bg)
    x, y = 6, HEIGHT - 13
    for label, key in style.legend:
        color = style.type_colors.get(key, style.accent)
        draw.rectangle([x, y + 2, x + 6, y + 8], fill=color)
        draw.text((x + 9, y), label, font=style.font_label, fill=style.muted)
        x += 16 + draw.textlength(label, font=style.font_label)


@dataclass
class AgentPin:
    id: str
    path: tuple
    tag: str
    color: tuple
    label: str = ""
    active: bool = True
    trail: list = field(default_factory=list)


def _normalize_path(raw_path):
    if not raw_path:
        return ()
    if isinstance(raw_path, str):
        return (raw_path,)
    return tuple(raw_path)


def _normalize_agents(agents, style):
    if not agents:
        return []
    result = []
    for index, raw in enumerate(agents):
        if isinstance(raw, AgentPin):
            result.append(raw)
            continue
        if isinstance(raw, dict):
            sid = str(raw.get("id", f"agent-{index}"))
            path = _normalize_path(raw.get("path"))
            tag = str(raw.get("tag") or raw.get("label") or style.protagonist_name)
            color = tuple(raw["color"]) if raw.get("color") else style.accent
            label = str(raw.get("label") or "")
            active = bool(raw.get("active", True))
            raw_trail = raw.get("trail") or []
        elif isinstance(raw, (tuple, list)):
            if len(raw) >= 2 and isinstance(raw[1], (tuple, list)):
                sid = str(raw[0])
                path = _normalize_path(raw[1])
                tag = str(raw[2]) if len(raw) > 2 and raw[2] else style.protagonist_name
                color = tuple(raw[3]) if len(raw) > 3 and raw[3] else style.accent
                label = str(raw[4]) if len(raw) > 4 and raw[4] else ""
                active = bool(raw[5]) if len(raw) > 5 else True
                raw_trail = raw[6] if len(raw) > 6 and raw[6] else []
            elif len(raw) >= 1 and isinstance(raw[0], (tuple, list)):
                sid = f"agent-{index}"
                path = _normalize_path(raw[0])
                tag = str(raw[1]) if len(raw) > 1 and raw[1] else style.protagonist_name
                color = tuple(raw[2]) if len(raw) > 2 and raw[2] else style.accent
                label = str(raw[3]) if len(raw) > 3 and raw[3] else ""
                active = bool(raw[4]) if len(raw) > 4 else True
                raw_trail = raw[5] if len(raw) > 5 and raw[5] else []
            else:
                sid = str(raw[0]) if raw else f"agent-{index}"
                path = ()
                tag = style.protagonist_name
                color = style.accent
                label = ""
                active = True
                raw_trail = []
        else:
            sid = str(getattr(raw, "id", f"agent-{index}"))
            path = _normalize_path(getattr(raw, "path", ()))
            tag = str(getattr(raw, "tag", None) or getattr(raw, "label", None) or style.protagonist_name)
            raw_color = getattr(raw, "color", None)
            color = tuple(raw_color) if raw_color else style.accent
            label = str(getattr(raw, "label", "") or "")
            active = bool(getattr(raw, "active", True))
            raw_trail = getattr(raw, "trail", None) or []
        trail = [_normalize_path(item) for item in raw_trail if item is not None]
        result.append(AgentPin(sid, path, tag, color, label, active, trail))
    return result


def _contrast_text(color):
    luminance = 0.299 * color[0] + 0.587 * color[1] + 0.114 * color[2]
    return (20, 19, 14) if luminance > 152 else (247, 247, 244)


def _draw_dotted_line(draw, p0, p1, color, step=5.0, dot_len=2.0):
    dx, dy = p1[0] - p0[0], p1[1] - p0[1]
    dist = math.hypot(dx, dy)
    if dist < 2.0:
        return
    t = 0.0
    while t < dist:
        u0 = t / dist
        u1 = min(1.0, (t + dot_len) / dist)
        draw.line(
            [p0[0] + dx * u0, p0[1] + dy * u0, p0[0] + dx * u1, p0[1] + dy * u1],
            fill=color,
            width=1,
        )
        t += step


def _spread_colocated(points, radius=6.0):
    """Apply a small radial offset when multiple pins land on the same spot."""
    adjusted = list(points)
    groups = {}
    for idx, (x, y) in enumerate(points):
        bucket = (round(x / 3.0), round(y / 3.0))
        groups.setdefault(bucket, []).append(idx)
    for indices in groups.values():
        count = len(indices)
        if count <= 1:
            continue
        for pos, idx in enumerate(indices):
            angle = (2.0 * math.pi * pos / count)
            bx, by = points[idx]
            adjusted[idx] = (
                max(6.0, min(WIDTH - 6.0, bx + math.cos(angle) * radius)),
                max(MAP_TOP + 6.0, min(MAP_BOTTOM - 6.0, by + math.sin(angle) * radius)),
            )
    return adjusted


def _place_tag_badge(draw, style, px, py, tag, color, active, occupied, top_min=MAP_TOP + 2):
    text = style.fit_text(draw, tag.strip() or style.protagonist_name, style.font_label, 48)
    tw = draw.textlength(text, font=style.font_label)
    bw, bh = tw + 6, 11
    candidates = [
        (px - bw / 2, py - 19),
        (px - bw / 2, py + 8),
        (px + 8, py - bh / 2),
        (px - bw - 8, py - bh / 2),
        (px + 6, py - 18),
        (px - bw - 6, py - 18),
        (px + 6, py + 7),
        (px - bw - 6, py + 7),
        (px - bw / 2, py - 31),
        (px - bw / 2, py + 20),
    ]
    chosen = None
    first_clamped = None
    for cx, cy in candidates:
        bx = max(3.0, min(WIDTH - 3.0 - bw, cx))
        by = max(float(top_min), min(MAP_BOTTOM - 2.0 - bh, cy))
        box = (bx, by, bx + bw, by + bh)
        if first_clamped is None:
            first_clamped = box
        if not overlaps(box, occupied):
            chosen = box
            break
    if chosen is None:
        chosen = first_clamped
    occupied.append((chosen[0] - 1, chosen[1] - 1, chosen[2] + 1, chosen[3] + 1))
    fill = color if active else mix(color, style.label_bg, 0.55)
    outline = (style.mark if style.daylight else style.paper) if active else None
    draw.rounded_rectangle(chosen, radius=3, fill=fill, outline=outline)
    draw.text((chosen[0] + 3, chosen[1]), text, font=style.font_label, fill=_contrast_text(fill))


def draw_agent_trails_and_pins(draw, style, city, agents, now):
    raw_positions = [city.locate(agent.path) for agent in agents]
    positions = _spread_colocated(raw_positions, radius=6.0)

    # 1. Subtle dotted trails beneath all pins
    for agent, end_pos in zip(agents, positions):
        if not agent.trail:
            continue
        pts = []
        for step_path in agent.trail:
            pt = city.locate(step_path)
            if not pts or math.hypot(pt[0] - pts[-1][0], pt[1] - pts[-1][1]) >= 2.0:
                pts.append(pt)
        if not pts or math.hypot(end_pos[0] - pts[-1][0], end_pos[1] - pts[-1][1]) >= 2.0:
            pts.append(end_pos)
        if len(pts) < 2:
            continue
        hops = len(pts) - 1
        for i in range(hops):
            recency = (i + 1) / hops
            fade = 0.62 - 0.34 * recency
            trail_color = mix(agent.color, style.road, fade if agent.active else min(0.8, fade + 0.18))
            _draw_dotted_line(draw, pts[i], pts[i + 1], trail_color, step=5.0, dot_len=2.0)
            if i < hops - 1:
                wx, wy = pts[i + 1]
                draw.ellipse([wx - 1.5, wy - 1.5, wx + 1.5, wy + 1.5], fill=trail_color)
        sx, sy = pts[0]
        start_color = mix(agent.color, style.road, 0.62)
        draw.ellipse([sx - 1.5, sy - 1.5, sx + 1.5, sy + 1.5], fill=start_color)

    # 2. Pins and pulsing halos (inactive first, active on top)
    order = sorted(range(len(agents)), key=lambda i: (1 if agents[i].active else 0, i))
    for idx in order:
        agent = agents[idx]
        px, py = positions[idx]
        if agent.active:
            phase = (seed_of(agent.id) % 628) / 100.0
            pulse = 4.5 + 3.0 * abs(math.sin(now * 3.0 + phase))
            draw.ellipse(
                [px - pulse - 2, py - pulse - 2, px + pulse + 2, py + pulse + 2],
                outline=agent.color,
                width=1,
            )
            outline = style.mark if style.daylight else style.paper
            draw.ellipse([px - 4, py - 4, px + 4, py + 4], fill=agent.color, outline=outline)
        else:
            muted_fill = mix(agent.color, style.muted, 0.45)
            draw.ellipse([px - 3, py - 3, px + 3, py + 3], fill=muted_fill, outline=style.label_bg)

    # 3. Non-overlapping compact tag badges (active agents get placement priority)
    occupied = [(px - 5, py - 5, px + 5, py + 5) for px, py in positions]
    badge_order = sorted(range(len(agents)), key=lambda i: (0 if agents[i].active else 1, i))
    for idx in badge_order:
        agent = agents[idx]
        px, py = positions[idx]
        _place_tag_badge(draw, style, px, py, agent.tag, agent.color, agent.active, occupied)


class FlatView:
    def __init__(self, style):
        self.style = style
        self.base = None
        self.hot_marks = []

    def build(self, city, now):
        style = self.style
        image = Image.new("RGB", (WIDTH, HEIGHT), style.bg)
        draw = ImageDraw.Draw(image)
        draw.rectangle([0, MAP_TOP, WIDTH, MAP_BOTTOM], fill=style.road)
        self._draw_river(draw, city)
        self._draw_axes(draw)
        self.hot_marks = []
        for district in city.districts:
            self._draw_district(draw, district)
        self._draw_bridges(draw, city)
        self._draw_plaza(draw, len(city.districts))
        occupied = [(CARDO_X - PLAZA_HALF[0] - 2, DECUMANO_Y - PLAZA_HALF[1] - 2, CARDO_X + PLAZA_HALF[0] + 2, DECUMANO_Y + PLAZA_HALF[1] + 2)]
        for district in city.districts:
            self._place_label(draw, district, occupied)
        draw_legend(draw, style)
        self.base = image

    def _draw_river(self, draw, city):
        style = self.style
        left = [(city.river_x(y) - RIVER_HALF, y) for y in range(MAP_TOP, MAP_BOTTOM + 1, 2)]
        right = [(city.river_x(y) + RIVER_HALF, y) for y in range(MAP_TOP, MAP_BOTTOM + 1, 2)]
        draw.polygon(left + right[::-1], fill=style.water)
        draw.line(left, fill=style.water_edge, width=1)
        draw.line(right, fill=style.water_edge, width=1)
        rng = random.Random(3)
        for _ in range(26):
            y = rng.randint(MAP_TOP + 4, MAP_BOTTOM - 4)
            x = city.river_x(y) + rng.randint(-3, 2)
            draw.line([x, y, x + 3, y], fill=style.water_edge)

    def _draw_axes(self, draw):
        dash = mix(self.style.road, self.style.paper, 0.55)
        for x in range(3, WIDTH, 14):
            draw.line([x, DECUMANO_Y, x + 6, DECUMANO_Y], fill=dash)
        for y in range(MAP_TOP + 2, MAP_BOTTOM, 14):
            draw.line([CARDO_X, y, CARDO_X, y + 6], fill=dash)

    def _draw_district(self, draw, district):
        style = self.style
        rect = flat_rect(district.rect)
        plot = style.plot_new if district.new else style.plot_old
        outline = style.type_colors.get(district.node.color_key, style.accent)
        if not district.new:
            outline = mix(outline, plot, 0.5)
        draw.rectangle(rect, fill=plot, outline=outline)
        for block in district.blocks:
            draw.rectangle(flat_rect(block.rect), fill=style.block_new if block.new else style.block_old)
        for lot in district.lots:
            x0, y0, x1, y1 = flat_rect(lot.rect)
            draw.rectangle([x0, y0, x1, y1], fill=lot_color(style, lot, district.new))
            if lot.new and x1 - x0 >= 2 and y1 - y0 >= 2 and (lot.filler is False or seed_of(f"{x0},{y0}") % 3 == 0):
                draw.point((x0 + 1, y0 + 1), fill=LIT_WINDOW)
            if lot.dirty and x1 - x0 >= 2:
                self._draw_site(draw, x0, y0, x1, y1)
            elif lot.hot and not lot.filler and len(self.hot_marks) < 40:
                self.hot_marks.append((x0 - 1, y0 - 1, x1 + 1, y1 + 1))

    def _draw_site(self, draw, x0, y0, x1, y1):
        draw.rectangle([x0 - 1, y0 - 1, x1 + 1, y1 + 1], fill=self.style.accent, outline=self.style.mark)
        draw.line([x0 - 1, y1 + 1, x1 + 1, y0 - 1], fill=self.style.mark)

    def _draw_bridges(self, draw, city):
        style = self.style
        for y in (DECUMANO_Y, 96, 236):
            x = city.river_x(y)
            left, right = int(x - RIVER_HALF - SHORE_GAP + 6), int(x + RIVER_HALF + SHORE_GAP - 6)
            draw.rectangle([left, y - 4, right, y + 4], fill=mix(style.road, style.paper, 0.35))
            draw.line([left, y - 4, right, y - 4], fill=style.muted)
            draw.line([left, y + 4, right, y + 4], fill=style.muted)

    def _draw_plaza(self, draw, count):
        style = self.style
        box = [CARDO_X - PLAZA_HALF[0], DECUMANO_Y - PLAZA_HALF[1], CARDO_X + PLAZA_HALF[0], DECUMANO_Y + PLAZA_HALF[1]]
        draw.rectangle(box, fill=style.block_new, outline=style.accent, width=2)
        label_width = draw.textlength("HOME", font=style.font_label)
        draw.text((CARDO_X - label_width / 2, DECUMANO_Y - 6), "HOME", font=style.font_label, fill=style.text)

    def _place_label(self, draw, district, occupied):
        style = self.style
        left, top, right, bottom = district.rect
        label = style.fit_text(draw, district.node.name, style.font_label, max(10, right - left - 6))
        width = draw.textlength(label, font=style.font_label) + 5
        corners = [(left + 2, top + 2), (right - width - 2, top + 2), (left + 2, bottom - 13), (right - width - 2, bottom - 13),
                   ((left + right - width) / 2, (top + bottom) / 2 - 5)]
        chosen = None
        for x, y in corners:
            box = (x, y, x + width, y + 11)
            if not overlaps(box, occupied):
                chosen = box
                break
        if chosen is None:
            chosen = (corners[0][0], corners[0][1], corners[0][0] + width, corners[0][1] + 11)
        occupied.append(chosen)
        draw.rounded_rectangle(chosen, radius=3, fill=style.label_bg)
        draw.text((chosen[0] + 2, chosen[1]), label, font=style.font_label, fill=style.label_text)

    def _draw_legend(self, draw):
        draw_legend(draw, self.style)

    def render(self, city, avatar_path, now, agents=None):
        view = self.base.copy()
        draw = ImageDraw.Draw(view)
        if int(now * 2) % 2 == 0:
            for box in self.hot_marks:
                draw.rectangle(box, outline=(230, 40, 40))
        self._draw_traffic(draw, now)
        normalized = _normalize_agents(agents, self.style)
        if normalized:
            draw_agent_trails_and_pins(draw, self.style, city, normalized, now)
        else:
            x, y = city.locate(_normalize_path(avatar_path))
            draw_edi_marker(draw, self.style, x, y, now)
        return view

    def _draw_traffic(self, draw, now):
        for car in range(6):
            progress = (now * (0.05 + car * 0.012) + car * 0.17) % 1.0
            color = (255, 190, 60) if car % 2 else (230, 60, 60)
            if car % 2:
                x, y = CARDO_X - 2 + (car % 3), MAP_TOP + progress * (MAP_BOTTOM - MAP_TOP)
            else:
                x, y = progress * WIDTH, DECUMANO_Y - 2 + (car % 3)
            draw.rectangle([x - 1, y - 1, x + 1, y + 1], fill=color)


def draw_edi_marker(draw, style, x, y, now):
    pulse = 4 + 3 * abs(math.sin(now * 3))
    draw.ellipse([x - pulse - 3, y - pulse - 3, x + pulse + 3, y + pulse + 3], outline=style.accent, width=1)
    draw.ellipse([x - 4, y - 4, x + 4, y + 4], fill=style.accent, outline=style.paper)
    label_width = draw.textlength(style.protagonist_name, font=style.font_label)
    top = max(MAP_TOP, y - 24)
    draw.rounded_rectangle([x - label_width / 2 - 3, top, x + label_width / 2 + 3, top + 11], radius=3, fill=style.accent)
    draw.text((x - label_width / 2, top), style.protagonist_name, font=style.font_label, fill=style.paper)


@dataclass
class _IsoScene:
    district_name: str
    base: object
    hot_beacons: list
    district_anchor: tuple
    block_anchors: dict
    pill_box: tuple


def _iso_project(u, v, z=0.0):
    du = u - ISO_WORLD * 0.5
    dv = v - ISO_WORLD * 0.5
    return (ISO_CX + (du - dv) * ISO_SX, ISO_CY + (du + dv) * ISO_SY - z)


def _topo_sort_lots(items):
    """Back-to-front topological order for disjoint axis-aligned rectangles in isometric space."""
    n = len(items)
    if n <= 1:
        return list(items)
    rects = [item[1].rect for item in items]
    adj = [[] for _ in range(n)]
    indeg = [0] * n
    eps = 1e-6
    for i in range(n):
        au0, av0, au1, av1 = rects[i]
        for j in range(n):
            if i == j:
                continue
            bu0, bv0, bu1, bv1 = rects[j]
            if (au1 <= bu0 + eps and av0 < bv1 - eps) or (av1 <= bv0 + eps and au0 < bu1 - eps):
                adj[i].append(j)
                indeg[j] += 1
    depth_key = [r[0] + r[1] + 0.5 * (r[2] + r[3]) for r in rects]
    ready = sorted((i for i in range(n) if indeg[i] == 0), key=lambda i: depth_key[i])
    order = []
    while ready:
        curr = ready.pop(0)
        order.append(items[curr])
        added = False
        for nxt in adj[curr]:
            indeg[nxt] -= 1
            if indeg[nxt] == 0:
                ready.append(nxt)
                added = True
        if added:
            ready.sort(key=lambda i: depth_key[i])
    if len(order) < n:
        seen = {id(item) for item in order}
        rest = [item for item in items if id(item) not in seen]
        rest.sort(key=lambda item: (item[1].rect[0] + item[1].rect[1], item[1].rect[2] + item[1].rect[3]))
        order.extend(rest)
    return order


def _lot_iso_height(lot):
    if lot.filler:
        return max(4.0, min(14.0, 5.0 + 5.0 * lot.height_jitter))
    floors = max(1, lot.floors)
    raw = (10.0 + min(floors, 8) * 8.5) * lot.height_jitter
    return max(8.0, min(60.0, raw))


class IsometricView:
    """2.5D isometric flyover of the focused district, pre-rendered and cached per district + map mtime + theme."""

    def __init__(self, style):
        self.style = style
        self._cache = {}
        self._cache_order = []

    def clear_cache(self):
        self._cache.clear()
        self._cache_order.clear()

    @staticmethod
    def _select_district(city, avatar_path, agents):
        if avatar_path:
            district = city.district(avatar_path[0])
            if district is not None:
                return district
        for active_only in (True, False):
            for agent in agents:
                if active_only and not agent.active:
                    continue
                if agent.path:
                    district = city.district(agent.path[0])
                    if district is not None:
                        return district
        return city.hottest_district()

    @staticmethod
    def _river_side(city, district):
        if district is None:
            return None
        old_right = city.river_base - SHORE_GAP
        new_left = city.river_base + SHORE_GAP
        if not district.new and district.rect[2] >= old_right - 8:
            return "east"
        if district.new and district.rect[0] <= new_left + 8:
            return "west"
        return None

    def _get_scene(self, city, district, now, cache_token):
        district_name = district.node.name if district is not None else "HOME"
        key = (district_name, cache_token)
        scene = self._cache.get(key)
        if scene is not None:
            return scene
        scene = self._build_scene(city, district, now)
        if len(self._cache) >= ISO_CACHE_LIMIT and self._cache_order:
            oldest = self._cache_order.pop(0)
            self._cache.pop(oldest, None)
        self._cache[key] = scene
        self._cache_order.append(key)
        return scene

    def _build_scene(self, city, district, now):
        style = self.style
        image = Image.new("RGB", (WIDTH, HEIGHT), style.bg)
        draw = ImageDraw.Draw(image)
        backdrop = mix(style.bg, style.road, 0.22) if style.daylight else style.bg
        draw.rectangle([0, MAP_TOP, WIDTH, MAP_BOTTOM], fill=backdrop)

        self._draw_ground_grid(draw, backdrop)
        river_side = self._river_side(city, district)
        if river_side == "west":
            self._draw_river_edge(draw, side="west")
        self._draw_avenues(draw)
        if river_side == "east":
            self._draw_river_edge(draw, side="east")

        hot_beacons = []
        block_anchors = {}
        district_anchor = _iso_project(ISO_WORLD * 0.5, ISO_WORLD * 0.5, 16.0)
        district_name = district.node.name if district is not None else "HOME"

        if district is not None:
            self._draw_district_plinth(draw, district)
            blocks, lots_with_block = self._layout_iso_district(district, now)
            for block in blocks:
                self._draw_block_pad(draw, block)
                cx = (block.rect[0] + block.rect[2]) * 0.5
                cy = (block.rect[1] + block.rect[3]) * 0.5
                block_anchors[block.name] = _iso_project(cx, cy, 10.0)

            ordered = _topo_sort_lots(lots_with_block)
            best_district_h = -1.0
            best_block_h = {}
            for block_name, lot in ordered:
                h = _lot_iso_height(lot)
                roof_center = self._draw_building(draw, district, lot, h, hot_beacons)
                if not lot.filler or block_name not in best_block_h:
                    score = h + (12.0 if not lot.filler else 0.0)
                    if score > best_block_h.get(block_name, -1.0):
                        best_block_h[block_name] = score
                        block_anchors[block_name] = roof_center
                    if score > best_district_h:
                        best_district_h = score
                        district_anchor = roof_center
        else:
            # Empty map fallback: crisp isometric Home plaza
            plaza_poly = [_iso_project(20, 20), _iso_project(80, 20), _iso_project(80, 80), _iso_project(20, 80)]
            draw.polygon(plaza_poly, fill=style.block_new, outline=style.accent)

        # Cleanly clip header band and bottom legend strip
        draw.rectangle([0, 0, WIDTH, MAP_TOP], fill=style.bg)
        draw_legend(draw, style)
        pill_box = self._draw_title_pill(draw, district, district_name)
        return _IsoScene(district_name, image, hot_beacons, district_anchor, block_anchors, pill_box)

    def _layout_iso_district(self, district, now):
        blocks, lots_with_block = [], []
        children = district.node.children or [district.node]
        for child, cell in treemap(children, (0.0, 0.0, ISO_WORLD, ISO_WORLD), lambda item: item.size):
            block_rect = inset(cell, ISO_ALLEY)
            if block_rect[2] - block_rect[0] < 2.0 or block_rect[3] - block_rect[1] < 2.0:
                continue
            blocks.append(Block(child.name, block_rect, child.is_new(now)))
            block_lots = []
            fill_block(child, block_rect, now, ISO_PITCH, block_lots)
            for lot in block_lots:
                lots_with_block.append((child.name, lot))
        if district.node.dirty and lots_with_block and not any(lot.dirty for _, lot in lots_with_block):
            real_lots = [lot for _, lot in lots_with_block if not lot.filler]
            if real_lots:
                flagship = max(real_lots, key=lambda item: (item.floors, item.height_jitter))
                flagship.dirty = district.node.dirty
        return blocks, lots_with_block

    def _draw_ground_grid(self, draw, backdrop):
        style = self.style
        grid_color = mix(backdrop, style.road, 0.55) if style.daylight else mix(backdrop, style.road, 0.42)
        for coord in range(-90, 200, 14):
            draw.line([_iso_project(coord, -90), _iso_project(coord, 190)], fill=grid_color, width=1)
            draw.line([_iso_project(-90, coord), _iso_project(190, coord)], fill=grid_color, width=1)

    def _draw_avenues(self, draw):
        style = self.style
        road_pad = [_iso_project(-12, -12), _iso_project(112, -12), _iso_project(112, 112), _iso_project(-12, 112)]
        road_edge = mix(style.road, style.muted, 0.4)
        draw.polygon(road_pad, fill=style.road, outline=road_edge)
        dash = mix(style.road, style.paper, 0.45)
        for pos in (-6.0, 106.0):
            for t in range(-8, 108, 12):
                draw.line([_iso_project(pos, t), _iso_project(pos, min(108, t + 5))], fill=dash, width=1)
                draw.line([_iso_project(t, pos), _iso_project(min(108, t + 5), pos)], fill=dash, width=1)

    def _draw_river_edge(self, draw, side):
        style = self.style
        u_near, u_far = (-13.0, -37.0) if side == "west" else (113.0, 137.0)
        u_min, u_max = min(u_near, u_far), max(u_near, u_far)
        vs = list(range(-120, 224, 8))
        near_pts = [_iso_project(u_min + 1.8 * math.sin(v / 14.0), v, -3.0) for v in vs]
        far_pts = [_iso_project(u_max + 1.8 * math.sin(v / 14.0), v, -3.0) for v in vs]
        # Embankment wall along the bank closest to the district
        bank_u = u_near
        bank_top = [_iso_project(bank_u + 1.8 * math.sin(v / 14.0), v, 0.0) for v in vs]
        bank_bot = [_iso_project(bank_u + 1.8 * math.sin(v / 14.0), v, -3.0) for v in vs]
        draw.polygon(bank_top + bank_bot[::-1], fill=shade(style.road, 0.72))
        # Water channel
        draw.polygon(near_pts + far_pts[::-1], fill=style.water)
        draw.line(near_pts, fill=style.water_edge, width=1)
        draw.line(far_pts, fill=style.water_edge, width=1)
        # Water ripples
        rng = random.Random(17 if side == "west" else 29)
        for _ in range(28):
            rv = rng.uniform(-90, 190)
            ru = rng.uniform(u_min + 3.0, u_max - 3.0)
            draw.line([_iso_project(ru, rv, -3.0), _iso_project(ru, rv + 4.5, -3.0)], fill=style.water_edge, width=1)
        # Stylized bridge crossing at v = 50
        bridge_fill = mix(style.road, style.paper, 0.35)
        bridge_poly = [
            _iso_project(u_min - 2.0, 45.0, 0.5),
            _iso_project(u_max + 2.0, 45.0, 0.5),
            _iso_project(u_max + 2.0, 55.0, 0.5),
            _iso_project(u_min - 2.0, 55.0, 0.5),
        ]
        draw.polygon(bridge_poly, fill=bridge_fill, outline=style.muted)

    def _draw_district_plinth(self, draw, district):
        style = self.style
        plot = style.plot_new if district.new else style.plot_old
        outline = style.type_colors.get(district.node.color_key, style.accent)
        if not district.new:
            outline = mix(outline, plot, 0.5)
        p_top = _iso_project(0.0, 0.0, 0.0)
        p_right = _iso_project(ISO_WORLD, 0.0, 0.0)
        p_front = _iso_project(ISO_WORLD, ISO_WORLD, 0.0)
        p_left = _iso_project(0.0, ISO_WORLD, 0.0)
        slab_d = 3.0
        b_left = _iso_project(0.0, ISO_WORLD, -slab_d)
        b_front = _iso_project(ISO_WORLD, ISO_WORLD, -slab_d)
        b_right = _iso_project(ISO_WORLD, 0.0, -slab_d)
        draw.polygon([p_left, p_front, b_front, b_left], fill=shade(plot, 0.80))
        draw.polygon([p_front, p_right, b_right, b_front], fill=shade(plot, 0.64))
        draw.polygon([p_top, p_right, p_front, p_left], fill=plot, outline=outline)

    def _draw_block_pad(self, draw, block):
        style = self.style
        u0, v0, u1, v1 = block.rect
        fill = style.block_new if block.new else style.block_old
        edge = mix(fill, style.road, 0.35)
        poly = [_iso_project(u0, v0), _iso_project(u1, v0), _iso_project(u1, v1), _iso_project(u0, v1)]
        draw.polygon(poly, fill=fill, outline=edge)

    def _draw_building(self, draw, district, lot, h, hot_beacons):
        style = self.style
        u0, v0, u1, v1 = lot.rect
        base = lot_color(style, lot, district.new)
        if not lot.new and not style.daylight:
            base = shade(base, 0.78 if lot.level == "quiet" else 0.62)

        if style.daylight:
            top_color = mix(base, (255, 255, 255), 0.28)
            left_color = shade(base, 0.86)
            right_color = shade(base, 0.66)
            edge_color = shade(base, 0.48)
            ridge_color = mix(top_color, (255, 255, 255), 0.35)
        else:
            top_color = mix(base, (255, 255, 255), 0.18)
            left_color = shade(base, 0.78)
            right_color = shade(base, 0.52)
            edge_color = shade(base, 0.32)
            ridge_color = mix(top_color, (255, 255, 255), 0.32)

        # Ground contact shadow
        shadow_color = mix(style.block_new if district.new else style.block_old, style.mark, 0.18 if style.daylight else 0.45)
        s_off = min(2.4, h * 0.08)
        shadow = [
            _iso_project(u0 + s_off, v0 + s_off * 0.4, 0.0),
            _iso_project(u1 + s_off, v0 + s_off * 0.4, 0.0),
            _iso_project(u1 + s_off, v1 + s_off * 0.4, 0.0),
            _iso_project(u0 + s_off, v1 + s_off * 0.4, 0.0),
        ]
        draw.polygon(shadow, fill=shadow_color)

        b_left = _iso_project(u0, v1, 0.0)
        b_front = _iso_project(u1, v1, 0.0)
        b_right = _iso_project(u1, v0, 0.0)
        t_top = _iso_project(u0, v0, h)
        t_right = _iso_project(u1, v0, h)
        t_front = _iso_project(u1, v1, h)
        t_left = _iso_project(u0, v1, h)

        # 3 shaded isometric faces: left (mid), right (dark), top (bright)
        draw.polygon([b_left, b_front, t_front, t_left], fill=left_color, outline=edge_color)
        draw.polygon([b_front, b_right, t_right, t_front], fill=right_color, outline=edge_color)
        draw.polygon([t_top, t_right, t_front, t_left], fill=top_color, outline=edge_color)
        draw.line([t_left, t_front, t_right], fill=ridge_color, width=1)

        # Subtle rooftop parapet/inset on taller real buildings
        if not lot.filler and lot.floors >= 2 and (u1 - u0) >= 6.0 and (v1 - v0) >= 6.0:
            du_in = (u1 - u0) * 0.22
            dv_in = (v1 - v0) * 0.22
            parapet = [
                _iso_project(u0 + du_in, v0 + dv_in, h),
                _iso_project(u1 - du_in, v0 + dv_in, h),
                _iso_project(u1 - du_in, v1 - dv_in, h),
                _iso_project(u0 + du_in, v1 - dv_in, h),
            ]
            draw.polygon(parapet, fill=shade(top_color, 0.88), outline=shade(top_color, 0.72))

        # Pixel windows on left and right facades
        self._draw_facade_windows(draw, lot, u0, v0, u1, v1, h, left_color, right_color)

        roof_center = _iso_project((u0 + u1) * 0.5, (v0 + v1) * 0.5, h)
        if lot.dirty and not lot.filler:
            self._draw_crane_mark(draw, roof_center, t_left, t_front, t_right)
        if lot.hot and not lot.filler and len(hot_beacons) < 24:
            rx, ry = roof_center
            draw.line([rx, ry, rx, ry - 3], fill=style.muted, width=1)
            hot_beacons.append((rx, ry - 3))
        return roof_center

    def _draw_facade_windows(self, draw, lot, u0, v0, u1, v1, h, left_color, right_color):
        if h < 8.5:
            return
        rows = min(7, max(1, int((h - 4.0) // 5.5)))
        cols_l = min(4, max(1, int((u1 - u0) // 4.2)))
        cols_r = min(4, max(1, int((v1 - v0) // 4.2)))
        rng = random.Random(seed_of(f"iso:{u0:.1f},{v0:.1f},{u1:.1f},{v1:.1f}"))
        dark_l = shade(left_color, 0.62 if lot.new else (0.74 if lot.level == "quiet" else 0.84))
        dark_r = shade(right_color, 0.58 if lot.new else (0.72 if lot.level == "quiet" else 0.84))
        lit_prob = 1.0 if lot.hot else (0.72 if (lot.new and not lot.filler) else (0.35 if lot.new else 0.0))

        for r in range(rows):
            z = 3.0 + (r + 0.5) * ((h - 5.0) / rows)
            for c in range(cols_l):
                u = u0 + (c + 0.5) * ((u1 - u0) / cols_l)
                wx, wy = _iso_project(u, v1, z)
                is_lit = lit_prob > 0.0 and rng.random() < lit_prob
                color = LIT_WINDOW if is_lit else dark_l
                draw.rectangle([wx, wy, wx + 1, wy + 1], fill=color)
            for c in range(cols_r):
                v = v0 + (c + 0.5) * ((v1 - v0) / cols_r)
                wx, wy = _iso_project(u1, v, z)
                is_lit = lit_prob > 0.0 and rng.random() < lit_prob
                color = LIT_WINDOW if is_lit else dark_r
                draw.rectangle([wx, wy, wx + 1, wy + 1], fill=color)

    def _draw_crane_mark(self, draw, roof_center, t_left, t_front, t_right):
        style = self.style
        rx, ry = roof_center
        # Orange scaffold accent along front roof edge
        draw.line([t_left, t_front, t_right], fill=style.accent, width=1)
        # Tiny orange tower crane mast + boom + hanging cable
        draw.line([rx - 1, ry, rx - 1, ry - 9], fill=style.mark, width=1)
        draw.line([rx, ry, rx, ry - 9], fill=style.accent, width=1)
        draw.line([rx - 3, ry - 8, rx + 7, ry - 11], fill=style.accent, width=2)
        draw.line([rx + 6, ry - 10, rx + 6, ry - 5], fill=style.mark, width=1)

    def _draw_title_pill(self, draw, district, district_name):
        style = self.style
        dot_color = (
            style.type_colors.get(district.node.color_key, style.accent)
            if district is not None
            else style.accent
        )
        raw_title = f"ISO · {district_name}"
        text = style.fit_text(draw, raw_title, style.font_label, 180)
        tw = draw.textlength(text, font=style.font_label)
        box = (8, MAP_TOP + 6, 8 + tw + 18, MAP_TOP + 20)
        draw.rounded_rectangle(box, radius=4, fill=style.label_bg, outline=dot_color, width=1)
        draw.ellipse([box[0] + 5, box[1] + 5, box[0] + 9, box[1] + 9], fill=dot_color)
        draw.text((box[0] + 13, box[1] + 2), text, font=style.font_label, fill=style.label_text)
        return box

    def _draw_floating_pins(self, draw, scene, avatar_path, agents, now):
        style = self.style
        pins = []
        if agents:
            for agent in agents:
                if agent.path and agent.path[0] == scene.district_name:
                    anchor = (
                        scene.block_anchors.get(agent.path[1], scene.district_anchor)
                        if len(agent.path) > 1
                        else scene.district_anchor
                    )
                    pins.append((agent.id, anchor, agent.tag, agent.color, agent.active))
        elif avatar_path and avatar_path[0] == scene.district_name:
            anchor = (
                scene.block_anchors.get(avatar_path[1], scene.district_anchor)
                if len(avatar_path) > 1
                else scene.district_anchor
            )
            pins.append(("edi", anchor, style.protagonist_name, style.accent, True))

        if not pins:
            return

        base_pts = [item[1] for item in pins]
        spread_pts = _spread_colocated(base_pts, radius=8.0)
        occupied = [scene.pill_box]

        for (sid, roof_pt, tag, color, active), (ax, ay) in zip(pins, spread_pts):
            phase = (seed_of(sid) % 628) / 100.0
            bob = 2.5 * math.sin(now * 3.2 + phase) if active else 0.0
            pin_x = ax
            pin_y = max(MAP_TOP + 12.0, ay - 14.0 - bob)
            # Subtle vertical tether down to rooftop
            tether_color = mix(color, style.paper if not style.daylight else style.mark, 0.25)
            draw.line([pin_x, pin_y + 4, roof_pt[0], roof_pt[1]], fill=tether_color, width=1)
            draw.ellipse([roof_pt[0] - 2, roof_pt[1] - 1, roof_pt[0] + 2, roof_pt[1] + 1], fill=color)
            if active:
                pulse = 4.0 + 2.8 * abs(math.sin(now * 3.0 + phase))
                draw.ellipse(
                    [pin_x - pulse - 2, pin_y - pulse - 2, pin_x + pulse + 2, pin_y + pulse + 2],
                    outline=color,
                    width=1,
                )
            outline = style.mark if style.daylight else style.paper
            r = 4 if active else 3
            fill = color if active else mix(color, style.muted, 0.45)
            draw.ellipse([pin_x - r, pin_y - r, pin_x + r, pin_y + r], fill=fill, outline=outline)
            occupied.append((pin_x - 5, pin_y - 5, pin_x + 5, pin_y + 5))

        for (sid, _, tag, color, active), (ax, ay) in zip(pins, spread_pts):
            phase = (seed_of(sid) % 628) / 100.0
            bob = 2.5 * math.sin(now * 3.2 + phase) if active else 0.0
            pin_y = max(MAP_TOP + 12.0, ay - 14.0 - bob)
            _place_tag_badge(draw, style, ax, pin_y, tag, color, active, occupied)

    def render(self, city, avatar_path, now, agents=None, cache_token=None):
        norm_path = _normalize_path(avatar_path)
        norm_agents = _normalize_agents(agents, self.style)
        district = self._select_district(city, norm_path, norm_agents)
        token = cache_token if cache_token is not None else (id(city), int(now // 1800), id(self.style))
        scene = self._get_scene(city, district, now, token)

        view = scene.base.copy()
        draw = ImageDraw.Draw(view)
        if int(now * 2) % 2 == 0 and scene.hot_beacons:
            for bx, by in scene.hot_beacons:
                draw.ellipse([bx - 3, by - 3, bx + 3, by + 3], outline=(230, 40, 40), width=1)
                draw.ellipse([bx - 1, by - 1, bx + 1, by + 1], fill=(255, 90, 80))
        self._draw_floating_pins(draw, scene, norm_path, norm_agents, now)
        return view


class CityMapView:
    def __init__(self, style, world_map):
        self.style = style
        self.world_map = world_map
        self.flat = FlatView(style)
        self.iso = IsometricView(style)
        self.city = None
        self.key = None

    def set_style(self, style):
        changed = style is not self.style
        self.style = style
        self.flat.style = style
        self.iso.style = style
        if changed:
            self.iso.clear_cache()
            self.key = None

    def _ensure(self, now):
        key = (self.world_map.loaded_mtime, int(now // 1800), id(self.style))
        if key != self.key:
            self.city = City(self.world_map.root, now)
            self.flat.build(self.city, now)
            self.iso.clear_cache()
            self.key = key

    def render_flat(self, avatar_path, now, agents=None):
        self._ensure(now)
        return self.flat.render(self.city, avatar_path, now, agents=agents)

    def render_iso(self, avatar_path, now, agents=None):
        self._ensure(now)
        return self.iso.render(self.city, avatar_path, now, agents=agents, cache_token=self.key)

    def render_idle(self, avatar_path, now, agents=None):
        if (now % IDLE_MAP_CYCLE_SECONDS) < IDLE_FLAT_SECONDS:
            return self.render_flat(avatar_path, now, agents=agents), "flat"
        return self.render_iso(avatar_path, now, agents=agents), "iso"
