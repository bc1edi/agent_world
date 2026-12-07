"""Mappa a graticolato della home: pianta dall'alto.

Il calcolo della città (layout) è separato dal disegno. Il fondo si disegna
una volta sola ogni volta che cambia map.json (o ogni 30 minuti, per aggiornare
le recenze); ogni fotogramma aggiunge soltanto il protagonista, le luci che lampeggiano e
le auto.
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
    base = style.type_colors[lot.color_key]
    if lot.new:
        return base
    return mix(base, style.block_old, OLD_FADE.get(lot.level, 0.5))


def flat_rect(rect):
    x0, y0 = int(round(rect[0])), int(round(rect[1]))
    return x0, y0, max(x0 + 1, int(round(rect[2]))) - 1, max(y0 + 1, int(round(rect[3]))) - 1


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
        self._draw_legend(draw)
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
        outline = style.type_colors[district.node.color_key]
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
        style = self.style
        draw.rectangle([0, MAP_BOTTOM, WIDTH, HEIGHT], fill=style.bg)
        x, y = 6, HEIGHT - 13
        for label, key in style.legend:
            draw.rectangle([x, y + 2, x + 6, y + 8], fill=style.type_colors[key])
            draw.text((x + 9, y), label, font=style.font_label, fill=style.muted)
            x += 16 + draw.textlength(label, font=style.font_label)

    def render(self, city, avatar_path, now):
        view = self.base.copy()
        draw = ImageDraw.Draw(view)
        if int(now * 2) % 2 == 0:
            for box in self.hot_marks:
                draw.rectangle(box, outline=(230, 40, 40))
        self._draw_traffic(draw, now)
        x, y = city.locate(avatar_path)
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


class CityMapView:
    def __init__(self, style, world_map):
        self.style = style
        self.world_map = world_map
        self.flat = FlatView(style)
        self.city = None
        self.key = None

    def set_style(self, style):
        self.style = style
        self.flat.style = style

    def _ensure(self, now):
        key = (self.world_map.loaded_mtime, int(now // 1800), id(self.style))
        if key != self.key:
            self.city = City(self.world_map.root, now)
            self.flat.build(self.city, now)
            self.key = key

    def render_flat(self, avatar_path, now):
        self._ensure(now)
        return self.flat.render(self.city, avatar_path, now)
