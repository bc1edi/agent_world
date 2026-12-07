import math
import time
import zlib
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

from agents import agent_spec
from materialize import GONE_SECONDS, HOLOGRAM_SECONDS, burn, hologram

SPECIES_SPARK_COLORS = {
    "bird": (110, 220, 245),
    "robot": (124, 92, 250),
    "alien": (44, 201, 126),
    "dinosaur": (255, 200, 0),
    "person": (245, 78, 0),
    "animal": (255, 140, 80),
}

FRAME_COUNT = 8
SPAWN_OFFSET = 70
ARRIVAL_DISTANCE = 70
MAX_VISIBLE = 4
NEAR_DOOR = 150
PACE_NEAR = 85
PACE_SLOT_STEP = 55
PACE_LENGTH = 55
PACE_PAUSE_SECONDS = 1.4


@dataclass
class Creature:
    key: tuple
    species: str
    street: tuple
    x: float
    facing: int = 1
    phase: float = 0.0
    mode: str = "out"
    visible: bool = True
    travelled: float = 0.0
    moving: bool = True
    pace_side: int = 1
    slot: int = 0
    pause_left: float = 0.0
    born_age: float = 0.0
    burn_age: float = 0.0

    def transform(self):
        if self.mode == "burning":
            return lambda sprite, age=self.burn_age: burn(sprite, age)
        if self.born_age < HOLOGRAM_SECONDS:
            return lambda sprite, age=self.born_age: hologram(sprite, age)
        return None


class CastSprites:
    def __init__(self, folder, prefix, species_names):
        self.walk = {}
        self.stand = {}
        for name in species_names:
            walk_path = Path(folder) / f"{prefix}-{name}-walk.png"
            stand_path = Path(folder) / f"{prefix}-{name}-stand.png"
            if not walk_path.exists():
                continue
            sheet = Image.open(walk_path).convert("RGBA")
            width = sheet.width // FRAME_COUNT
            right = [sheet.crop((index * width, 0, (index + 1) * width, sheet.height)) for index in range(FRAME_COUNT)]
            self.walk[(name, 1)] = right
            self.walk[(name, -1)] = [ImageOps.mirror(frame) for frame in right]
            standing = Image.open(stand_path).convert("RGBA") if stand_path.exists() else right[0]
            self.stand[(name, 1)] = standing
            self.stand[(name, -1)] = ImageOps.mirror(standing)

    def has(self, species):
        return (species, 1) in self.walk


class Cast:
    """Le creature degli aiutanti: nascono accanto al protagonista, vanno alla cartella del compito e tornano."""

    def __init__(self, config, sprites, ground_y, exit_x):
        self.config = config
        self.sprites = sprites
        self.ground_y = ground_y
        self.exit_x = exit_x
        self.creatures = {}
        self.speed = float(config.get("speed", 95))
        self.long_task_seconds = float(config.get("long_task_seconds", 90))

    def species_for(self, helper, now):
        if now - helper.started_at > self.long_task_seconds and self.sprites.has(self.config["long"]):
            return self.config["long"]
        if helper.tool_class == "web" and self.sprites.has(self.config["web"]):
            return self.config["web"]
        by_kind = self.config["by_kind"]
        name = by_kind.get(helper.kind, by_kind["other"])
        return name if self.sprites.has(name) else None

    @staticmethod
    def _delta(place, origin, destination):
        delta = destination - origin
        if place.wraps:
            delta = (delta + place.length / 2) % place.length - place.length / 2
        return delta

    def _door_x(self, place, helper_path, street_path):
        depth = len(street_path)
        if tuple(helper_path[:depth]) == tuple(street_path) and len(helper_path) > depth:
            name = helper_path[depth]
            if name in place.lot_index:
                return place.lot_x(name)
        return None if place.wraps else self.exit_x

    def update(self, session_id, helpers, avatar, place, now, dt, on_spawn=None):
        live_keys = set()
        for helper in helpers:
            key = (session_id, helper.helper_id)
            live_keys.add(key)
            creature = self.creatures.get(key)
            if creature is None:
                species = self.species_for(helper, now)
                if species is None or helper.finished:
                    continue
                creature = Creature(key, species, avatar.street, avatar.x + SPAWN_OFFSET * avatar.facing, avatar.facing,
                                    slot=len(self.creatures))
                self.creatures[key] = creature
                if on_spawn is not None:
                    color = SPECIES_SPARK_COLORS.get(species, (110, 220, 245))
                    on_spawn(avatar.x, creature.x, self.ground_y, color)
            self._advance(creature, helper, avatar, place, now, dt)
        for key in [key for key in self.creatures if key not in live_keys]:
            del self.creatures[key]

    def _advance(self, creature, helper, avatar, place, now, dt):
        if creature.mode == "burning":
            creature.burn_age += dt
            creature.moving = False
            creature.visible = creature.street == avatar.street
            if creature.burn_age >= GONE_SECONDS:
                creature.mode, creature.visible = "gone", False
            return
        if creature.street != avatar.street:
            if creature.mode == "back":
                creature.mode = "gone"
            creature.visible = False
            return
        if creature.mode == "gone":
            creature.visible = False
            return
        if creature.born_age < HOLOGRAM_SECONDS:
            creature.born_age += dt
            creature.visible, creature.moving = True, False
            return
        door_x = self._door_x(place, helper.path, avatar.street)
        if creature.mode in ("out", "pacing") and helper.finished:
            creature.mode, creature.moving = "back", True
        if creature.mode == "out" and door_x is not None and abs(self._delta(place, avatar.x, door_x)) < NEAR_DOOR:
            creature.mode = "pacing"
        if creature.mode == "out":
            if door_x is None:
                door_x = creature.x + creature.facing * 400
            before = creature.x
            reached = self._walk(creature, place, door_x, dt)
            creature.travelled += abs(self._delta(place, before, creature.x))
            if reached or creature.travelled > 500:
                creature.mode, creature.visible = "inside", False
        elif creature.mode == "pacing":
            self._pace(creature, place, door_x, dt)
        elif creature.mode == "inside":
            creature.visible = False
            if helper.finished:
                creature.species = self.species_for(helper, now) or creature.species
                creature.mode, creature.visible = "back", True
        elif creature.mode == "back":
            creature.visible = True
            creature.moving = True
            if self._walk(creature, place, avatar.x, dt, stop_at=ARRIVAL_DISTANCE):
                creature.mode, creature.moving = "burning", False

    def _pace(self, creature, place, door_x, dt):
        if creature.pause_left > 0:
            creature.pause_left -= dt
            creature.moving = False
            return
        side = 1 if creature.slot % 2 == 0 else -1
        distance = PACE_NEAR + PACE_SLOT_STEP * (creature.slot // 2) + (PACE_LENGTH if creature.pace_side < 0 else 0)
        waypoint = door_x + side * distance
        if self._walk(creature, place, waypoint, dt):
            creature.pace_side = -creature.pace_side
            creature.pause_left = PACE_PAUSE_SECONDS
            creature.moving = False
        else:
            creature.moving = True

    def _walk(self, creature, place, destination_x, dt, stop_at=0):
        delta = self._delta(place, creature.x, destination_x)
        if abs(delta) <= max(stop_at, 1):
            return True
        step = min(abs(delta) - stop_at, self.speed * dt)
        creature.facing = 1 if delta > 0 else -1
        creature.x += math.copysign(step, delta)
        if place.wraps:
            creature.x %= place.length
        creature.phase += step * 0.14
        return False

    def entries(self, avatar, place):
        found = []
        for creature in self.creatures.values():
            if not creature.visible or creature.street != avatar.street or len(found) >= MAX_VISIBLE:
                continue
            stand = self.sprites.stand[(creature.species, creature.facing)]
            found.append(Entry(creature.key, creature.x, creature.moving, creature.facing, creature.phase, stand.width, 4,
                               lambda facing, name=creature.species: self.sprites.walk[(name, facing)],
                               lambda facing, name=creature.species: self.sprites.stand[(name, facing)],
                               creature.transform()))
        return found


PASSER_TARGET_HUES = [200, 285, 335, 45, 0]
JACKET_HUE_RANGE = (98, 125)
JACKET_MIN_SATURATION = 150
MAX_PASSERS = 3
PASSER_STATES = ("working", "waiting")


def recolor_jacket(image, target_hue):
    """Cambia il colore della giacca (il verde saturo) dello sprite, lasciando pelle, capelli e scarpe."""
    alpha = image.getchannel("A")
    hsv = np.array(image.convert("RGB").convert("HSV"))
    hue, saturation = hsv[..., 0].astype(int), hsv[..., 1]
    jacket = (hue >= JACKET_HUE_RANGE[0]) & (hue <= JACKET_HUE_RANGE[1]) & (saturation >= JACKET_MIN_SATURATION)
    hsv[..., 0] = np.where(jacket, (hue + round(target_hue / 360 * 256) - 112) % 256, hue).astype(np.uint8)
    result = Image.fromarray(hsv, "HSV").convert("RGB").convert("RGBA")
    result.putalpha(alpha)
    return result


class Passers:
    """Altre sessioni reali che lavorano nella stessa strada di chi si guarda: nessun passante inventato."""

    def __init__(self, sprites, ground_y, agent_bank=None):
        self.sprites = sprites
        self.ground_y = ground_y
        self.agent_bank = agent_bank
        self.variants = {}
        self.present = {}
        self.leaving = {}

    def _frames(self, variant, facing):
        key = (variant, facing)
        if key not in self.variants:
            hue = PASSER_TARGET_HUES[variant]
            walk = [recolor_jacket(frame, hue) for frame in self.sprites.walk[("person", facing)]]
            stand = recolor_jacket(self.sprites.stand[("person", facing)], hue)
            self.variants[key] = (walk, stand)
        return self.variants[key]

    def entries(self, others, focus, now=None):
        if now is None:
            now = time.time()
        has_person = self.sprites is not None and self.sprites.has("person")
        if self.agent_bank is None and not has_person:
            return []
        found, here = [], {}
        for other in others:
            avatar = other.avatar
            if other.state not in PASSER_STATES or avatar.street != focus.street or len(found) >= MAX_PASSERS:
                continue
            variant = zlib.crc32(other.session_id.encode()) % len(PASSER_TARGET_HUES)
            facing = 1 if avatar.facing > 0 else -1
            other_agent = getattr(other, "agent", "") or ""
            other_model = getattr(other, "model", "") or ""
            if not (self.agent_bank is not None and other_agent) and not has_person:
                continue
            here[other.session_id] = (avatar.street, avatar.x, facing, variant, other_agent, other_model)
            self.leaving.pop(other.session_id, None)
            age = now - other.born_at
            transform = (lambda sprite, age=age: hologram(sprite, age)) if age < HOLOGRAM_SECONDS else None
            found.append(self._entry(other.session_id, avatar.x, avatar.moving, facing, avatar.walk_phase, variant,
                                     transform, agent=other_agent, model=other_model))
        working = {other.session_id for other in others if other.state in PASSER_STATES} | {focus_id for focus_id in here}
        for session_id, where in self.present.items():
            if session_id not in here and session_id not in working and where[0] == focus.street:
                self.leaving[session_id] = (now, where)
        self.present = here
        for session_id, (since, where) in list(self.leaving.items()):
            street, x, facing, variant, other_agent, other_model = where
            if now - since >= GONE_SECONDS or street != focus.street:
                del self.leaving[session_id]
                continue
            found.append(self._entry(session_id, x, False, facing, 0.0, variant,
                                     lambda sprite, age=now - since: burn(sprite, age),
                                     agent=other_agent, model=other_model, show_tag=False))
        return found

    def _entry(self, session_id, x, moving, facing, phase, variant, transform, agent="", model="", show_tag=True):
        if self.agent_bank is not None and agent:
            bank_sprites = self.agent_bank.get(agent)
            spec = agent_spec(agent)
            return Entry(
                ("passer", session_id), x, moving, facing, phase,
                bank_sprites["stand_right"].width, 6,
                lambda side, s=bank_sprites: s["walk_right" if side > 0 else "walk_left"],
                lambda side, s=bank_sprites: s["stand_right" if side > 0 else "stand_left"],
                transform,
                agent=agent if show_tag else "",
                model=model if show_tag else "",
                tag_color=spec["color"],
            )
        return Entry(("passer", session_id), x, moving, facing, phase, self.sprites.stand[("person", 1)].width, 5,
                     lambda side, v=variant: self._frames(v, side)[0], lambda side, v=variant: self._frames(v, side)[1],
                     transform,
                     agent=agent if show_tag else "",
                     model=model if show_tag else "",
                     tag_color=agent_spec(agent)["color"] if agent else None)


@dataclass
class Entry:
    key: tuple
    x: float
    moving: bool
    facing: int
    phase: float
    width: int
    baseline: int
    walk: object
    stand: object
    transform: object = None
    agent: str = ""
    model: str = ""
    tag_color: tuple = None


class Crowd:
    """Chi sta fermo non si sovrappone mai a un altro: si sposta di lato camminando. Solo chi cammina incrocia gli altri."""

    SIDE_SPEED = 70
    MIN_GAP_FACTOR = 0.72
    GAP_PADDING = 8

    def __init__(self, ground_y):
        self.ground_y = ground_y
        self.shift = {}
        self.phase = {}

    def _gap(self, width_a, width_b):
        return (width_a + width_b) / 2 * self.MIN_GAP_FACTOR + self.GAP_PADDING

    def _targets(self, relative, entries, anchor_width, anchor_moving):
        still = [entry for entry in entries if not entry.moving]
        side = {}
        for entry in still:
            r = relative[entry.key]
            side[entry.key] = 1 if r > 0 else -1 if r < 0 else (1 if zlib.crc32(repr(entry.key).encode()) % 2 else -1)
        targets = {}
        for direction in (1, -1):
            group = sorted((e for e in still if side[e.key] == direction), key=lambda e: abs(relative[e.key]))
            previous_edge, previous_width = (None, 0) if anchor_moving else (0.0, anchor_width)
            for entry in group:
                position = abs(relative[entry.key])
                if previous_edge is not None:
                    position = max(position, previous_edge + self._gap(previous_width, entry.width))
                targets[entry.key] = direction * position
                previous_edge, previous_width = position, entry.width
        return targets

    def draw(self, view, draw, entries, anchor, anchor_width, place, camera_left, screen_x, shadow_color, dt, tag_drawer=None):
        if not entries:
            return
        relative = {}
        for entry in entries:
            delta = entry.x - anchor.x
            if place.wraps:
                delta = (delta + place.length / 2) % place.length - place.length / 2
            relative[entry.key] = delta
        targets = self._targets(relative, entries, anchor_width, anchor.moving)
        for key in [key for key in self.shift if key not in relative]:
            del self.shift[key]
            self.phase.pop(key, None)
        for entry in entries:
            current = self.shift.get(entry.key, 0.0)
            goal = targets[entry.key] - relative[entry.key] if entry.key in targets else 0.0
            step = max(-self.SIDE_SPEED * dt, min(self.SIDE_SPEED * dt, goal - current))
            current += step
            self.shift[entry.key] = current
            facing, moving, phase = entry.facing, entry.moving, entry.phase
            if abs(step) > 1e-6:
                facing, moving = (1 if step > 0 else -1), True
                self.phase[entry.key] = self.phase.get(entry.key, 0.0) + abs(step) * 0.14
                phase = self.phase[entry.key]
            if moving:
                walk_frames = entry.walk(facing)
                sprite = walk_frames[int(phase) % len(walk_frames)]
            else:
                sprite = entry.stand(facing)
            if entry.transform:
                sprite = entry.transform(sprite)
            x = screen_x(place, entry.x + current, camera_left)
            if x < -sprite.width or x > view.width + sprite.width:
                continue
            baseline = self.ground_y + entry.baseline
            half = sprite.width * 0.4
            draw.ellipse([x - half, baseline - 4, x + half, baseline + 4], fill=shadow_color)
            top = baseline - sprite.height
            view.paste(sprite, (int(x - sprite.width / 2), top), sprite)
            if entry.agent and tag_drawer is not None:
                tag_drawer(draw, x, top, entry.agent, entry.model)
