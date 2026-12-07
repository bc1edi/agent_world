#!/usr/bin/env python3
"""Regista: rifà il video verticale (3:4) dal registro degli eventi, disegnando col motore del Pi."""
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "pc"))
os.environ.update({"AGENT_WORLD_PROFILE": "demo", "AGENT_WORLD_THEME": "light", "AGENT_WORLD_WEATHER": "clear",
                   "AGENT_WORLD_MAP": "/nonexistent/map.json", "AGENT_WORLD_LOCATION": "/nonexistent/location.json"})
sys.path.insert(0, str(ROOT / "pi"))

REAL_TIME = time.time
SIM = [0.0]
time.time = lambda: SIM[0]

import world  # noqa: E402
from filetypes import file_category  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

FPS = 30
CANVAS = (1080, 1440)
SCENE_POSITION = (60, 208)
TARGET_SECONDS = 48
MAX_SPEED = 8
TAIL_SECONDS = 5
INTRO_SECONDS = 2.8
INTRO_WALK_PIXELS = 330
FINAL_FILE = ["Desktop", "agent_world", "agent_world.mp4"]
CUT_SECONDS = 2.6
CUT_COOLDOWN = 5.0
INK = (38, 37, 30)
INK_STRONG = (20, 19, 14)
PAPER = (247, 247, 244)
GRIDLINE = (230, 229, 224)
CLOUD = (255, 255, 255)
CLOUD_BORDER = (216, 214, 206)
CLOUD_SHADE = (239, 238, 232)
MUTED = (90, 88, 82)
ACCENT = (245, 78, 0)
ACCENT_SOFT = (255, 241, 230)
SECONDARY = (44, 201, 126)
SECONDARY_DEEP = (31, 138, 101)
SECONDARY_SOFT = (210, 250, 230)
SITE = Path(os.environ.get("EDIMD_SITE", Path.home() / "Scrivania/FAKTOTUM_project/edi.md"))
NEW_ORDER_SECONDS = 3.0
AGENTS = {}


def font(family, weight, size):
    loaded = ImageFont.truetype(str(SITE / "fonts" / f"{family}.woff2"), size)
    loaded.set_variation_by_name(weight)
    return loaded


TITLE_FONT = font("PixelifySans", "Bold", 104)
BADGE_FONT = font("Montserrat", "SemiBold", 24)
HEADING_FONT = font("PixelifySans", "Bold", 30)
LEAD_FONT = font("PixelifySans", "Bold", 44)
CHIP_FONT = font("Montserrat", "Bold", 19)
BODY_FONT = font("Montserrat", "Medium", 23)
BODY_BOLD = font("Montserrat", "Bold", 23)
SPEED_FONT = font("Montserrat", "ExtraBold", 32)
BAR_FONT = font("PixelifySans", "Bold", 24)
NAME_FONT = font("PixelifySans", "Bold", 40)
ROLE_FONT = font("PixelifySans", "Bold", 27)
LABEL_FONT = font("Montserrat", "Bold", 15)
MODEL_FONT = font("Montserrat", "Bold", 17)
STATUS_FONT = font("Montserrat", "Bold", 17)
NOW_FONT = font("Montserrat", "SemiBold", 23)
BRIEF_FONT = font("Montserrat", "SemiBold", 21)
ACCENT_ON_DARK = (255, 115, 51)
SECONDARY_HI = (128, 237, 183)
BAR_HEIGHT = 38
ROW_HEIGHT = 76


def site_art():
    """Le nuvole e le stelle a pixel della home di edi.md, ridisegnate dai loro tracciati SVG."""
    html = (SITE / "index.html").read_text()
    art = {}
    for name, scale in (("hero-cloud-1", 9), ("hero-cloud-2", 8), ("hero-star-1", 3), ("hero-star-2", 3)):
        view_box, body = re.search(rf'<svg viewBox="0 0 (\d+ \d+)"[^>]*class="{name}[^>]*>(.*?)</svg>', html).groups()
        width, height = (int(value) for value in view_box.split())
        image = Image.new("RGBA", (width, height))
        draw = ImageDraw.Draw(image)
        for path, color in re.findall(r'<path d="([^"]+)" style="fill:var\(--([a-z-]+)\)"', body):
            for x, y, w, h in re.findall(r"M(\d+) (\d+)h(\d+)v(\d+)", path):
                x, y, w, h = int(x), int(y), int(w), int(h)
                draw.rectangle([x, y, x + w - 1, y + h - 1], fill=SITE_COLORS[color])
        art[name] = image.resize((width * scale, height * scale), Image.NEAREST)
    return art


SITE_COLORS = {"cloud": CLOUD, "cloud-border": CLOUD_BORDER, "cloud-shade": CLOUD_SHADE, "secondary": SECONDARY, "accent": ACCENT}
ART = site_art()


def paper_background():
    page = Image.new("RGB", CANVAS, PAPER)
    draw = ImageDraw.Draw(page)
    for x in range(31, CANVAS[0], 32):
        draw.line([x, 0, x, CANVAS[1]], fill=GRIDLINE, width=2)
    for y in range(31, CANVAS[1], 32):
        draw.line([0, y, CANVAS[0], y], fill=GRIDLINE, width=2)
    return page


PAGE = paper_background()


def load_log(path):
    records = [json.loads(line) for line in open(path) if line.strip()]
    records.sort(key=lambda record: record["t"])
    first_message = next(record["t"] for record in records if "msg" in record)
    return records, first_message - 0.5


def pacing(times):
    """Le attese lunghe si accorciano: si cerca la durata massima per intervallo che porta al tempo voluto."""
    gaps = [after - before for before, after in zip(times, times[1:])]
    low, high = 0.1, 30.0
    for _ in range(40):
        cap = (low + high) / 2
        total = sum(max(min(gap, cap), gap / MAX_SPEED) for gap in gaps)
        low, high = (cap, high) if total < TARGET_SECONDS else (low, cap)
    return low


def to_english(node):
    if isinstance(node, list):
        return [to_english(item) for item in node if not (isinstance(item, dict) and item.get("n") == "__pycache__")]
    if isinstance(node, dict):
        return {key: to_english(value) for key, value in node.items()}
    return node.replace("file protetto", "protected file") if isinstance(node, str) else node


def presentable(message):
    """Ritocchi di regia: niente attese di permessi né "tocca a te" mentre gli aiutanti stanno ancora lavorando."""
    if message.get("state") in ("end", "waiting"):
        return None
    message = to_english(message)
    session = world.sessions.get(message["sid"])
    if message.get("state") == "done" and session and any(not helper.finished for helper in session.helpers.values()):
        message.update(state="working", activity="waiting for the sub agents")
    path = message.get("path")
    if path and "event" not in message and world.is_file_name(path[-1]):
        message["file"] = True
    renamed = {"runs cd": "runs a command", "asks a helper": "briefs a sub agent",
               "waiting for the helpers": "waiting for the sub agents"}
    if message.get("activity") in renamed:
        message["activity"] = renamed[message["activity"]]
    return message


def folder_contents(nodes, path=()):
    found = {path: {}}
    for node in nodes:
        found[path][node["n"]] = ("folder", node.get("k", "folder"))
        found.update(folder_contents(node.get("c", []), path + (node["n"],)))
        found[path + (node["n"],)].update({name: ("file", category) for name, category in node.get("x", [])})
    return found


def apply_map(streets, snapshot_counter):
    """Dalle foto successive del disco si ricava che cosa è nato e che cosa è stato cancellato."""
    before = folder_contents(world.WORLD_MAP.root) if snapshot_counter[0] else None
    after = folder_contents(streets)
    created, removed = [], []
    if before is not None:
        for path, entries in after.items():
            created += [(path, name, what) for name, what in entries.items() if name not in before.get(path, {})]
        for path, entries in before.items():
            if path in after:
                removed += [(path, name) for name in entries if name not in after[path]]
    for path, name in removed:
        if path:
            world.room_at(path).remove(name, SIM[0])
    world.WORLD_MAP.root = streets
    snapshot_counter[0] += 1
    world.WORLD_MAP.loaded_mtime = snapshot_counter[0]
    for place in list(world.streets.values()) + list(world.rooms.values()):
        place.rebuild_from_map()
    for path, name, (kind, category) in created:
        if path:
            world.room_at(path).create(name, kind, category, SIM[0])
            for session in world.sessions.values():
                world.watch(session, path + (name,))


def announce_new_file(message):
    """Come fa l'hook dal vivo: un file che si sta scrivendo e non esiste ancora è una nascita."""
    path = message.get("path") or []
    if message.get("file") and str(message.get("activity", "")).startswith("writes") and len(path) > 1:
        known = folder_contents(world.WORLD_MAP.root).get(tuple(path[:-1]), {})
        if path[-1] not in known:
            world.room_at(tuple(path[:-1])).create(path[-1], "file", file_category(path[-1]), SIM[0])


def apply_record(record, main_sid, snapshot_counter):
    if "map" in record:
        apply_map(to_english(record["map"]), snapshot_counter)
        return None
    message = presentable(record["msg"])
    if message is None or message.get("sid") != main_sid:
        return None
    announce_new_file(message)
    world.apply_message(message)
    return message


def refresh_species(session, team):
    """Chi cerca sul web o lavora a lungo cambia aspetto subito, non solo quando torna."""
    for helper in session.helpers.values():
        if helper.finished:
            continue
        species = helper_species(helper)
        if helper.helper_id in team:
            team[helper.helper_id]["species"] = species
        creature = world.CAST.creatures.get((session.session_id, helper.helper_id))
        if creature:
            creature.species = species


def scripted_ends(records, main_sid, start):
    """Apertura in strada e chiusura sul file del video appena creato."""
    intro = {"t": start - INTRO_SECONDS, "msg": {"sid": main_sid, "path": ["Desktop"], "project": "disk", "state": "working",
                                                 "activity": "a new session starts"}}
    outro = {"t": records[-1]["t"] + 1.0, "msg": {"sid": main_sid, "path": FINAL_FILE, "file": True, "project": "agent_world",
                                                  "state": "done", "activity": "the teaser is ready"}}
    maps = [record for record in records if "map" in record and record["t"] <= start]
    return maps[-1:] + [intro] + [record for record in records if record not in maps] + [outro]


researchers = set()


def helper_species(helper):
    """Chi ha cercato sul web resta il ricercatore anche quando poi scrive gli appunti."""
    species = world.CAST.species_for(helper, SIM[0]) or "animal"
    if helper.tool_class == "web":
        researchers.add(helper.helper_id)
    if helper.helper_id in researchers and species != world.CAST.config["long"]:
        return world.CAST.config["web"]
    return species


def cut_view(cut, now):
    """Inquadratura di un aiutante che lavora in un'altra stanza."""
    folder, target, species = cut["folder"], cut["target"], cut["species"]
    place = world.room_at(folder)
    spot = place.lot_x(target) if target else world.ROOM_HOME_X
    age = now - cut["started"]
    walk_in = min(1.0, age / 1.1)
    x = spot - world.STAND_BESIDE - (1 - walk_in) * 150
    camera_left = int(min(max(0, spot - world.WIDTH / 2), place.length - world.WIDTH))
    view = place.backdrop(camera_left)
    place.draw_foreground(view, camera_left, target, now)
    draw = ImageDraw.Draw(view)
    sprites = world.CAST.sprites
    sprite = sprites.walk[(species, 1)][int(age * 10) % 8] if walk_in < 1 else sprites.stand[(species, 1)]
    left = x - camera_left
    draw.ellipse([left - 24, world.GROUND_Y, left + 24, world.GROUND_Y + 8], fill=world.THEME["shadow"])
    view.alpha_composite(sprite, (int(left - sprite.width / 2), world.GROUND_Y + 5 - sprite.height))
    pseudo = world.Session("cut", project=cut["role"], activity="sub agent " + cut["doing"], state="working", updated_at=now)
    world.draw_header(view, pseudo, [], now)
    world.draw_breadcrumb(view, world.Avatar(street=folder))
    return view.convert("RGB")


def helper_folder(path):
    if path and world.is_file_name(path[-1]):
        return tuple(path[:-1]), path[-1]
    return tuple(path), None


def panel(draw, box, fill=CLOUD, shadow=INK, offset=8):
    left, top, right, bottom = box
    draw.rectangle([left + offset, top + offset, right + offset, bottom + offset], fill=shadow)
    draw.rectangle(box, fill=fill, outline=INK, width=3)


def chip(draw, right, top, label, fill, color=INK_STRONG):
    width = draw.textlength(label, font=CHIP_FONT) + 20
    draw.rectangle([right - width, top, right, top + 30], fill=fill, outline=INK, width=2)
    draw.text((right - width + 10, top + 4), label, font=CHIP_FONT, fill=color)
    return right - width - 10


def thumbnail(canvas, sprite, center_x, bottom, height_limit, width_limit):
    scale = min(1.0, height_limit / sprite.height, width_limit / sprite.width)
    thumb = sprite.resize((max(1, int(sprite.width * scale)), max(1, int(sprite.height * scale))), Image.NEAREST)
    canvas.paste(thumb, (center_x - thumb.width // 2, bottom - thumb.height), thumb)


def draw_sky(canvas, video_time):
    for name, x, y, drift, period in (("hero-cloud-1", 790, 22, 22, 9.0), ("hero-cloud-2", -46, 128, -18, 12.0),
                                      ("hero-star-2", 668, 104, 6, 7.0), ("hero-star-1", 960, 138, -5, 8.0)):
        sprite = ART[name]
        shift = int(round(math.sin(video_time * 2 * math.pi / period) * drift / 3) * 3)
        canvas.paste(sprite, (x + shift, y), sprite)


def tracked(draw, x, y, text, font, fill, spacing=2):
    """Etichette maiuscole spaziate, come `letter-spacing` nel sito."""
    for letter in text:
        draw.text((x, y), letter, font=font, fill=fill)
        x += draw.textlength(letter, font=font) + spacing
    return x


def tracked_width(draw, text, font, spacing=2):
    return sum(draw.textlength(letter, font=font) + spacing for letter in text) - spacing


def wrapped(draw, text, font, width, max_lines):
    lines, current = [], ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if draw.textlength(candidate, font=font) <= width:
            current = candidate
            continue
        lines.append(current)
        current = word
        if len(lines) == max_lines:
            break
    if len(lines) < max_lines and current:
        lines.append(current)
    if len(lines) == max_lines and " ".join(lines) != " ".join(text.split()):
        lines[-1] = world.fit_text(draw, lines[-1] + " …", font, width)
    return lines


def card(draw, box, title, shadow=8):
    """Come `.player-card`: bordo d'inchiostro, ombra a pixel, barra scura col titolo."""
    left, top, right, bottom = box
    draw.rectangle([left + shadow, top + shadow, right + shadow, bottom + shadow], fill=INK)
    draw.rectangle(box, fill=CLOUD, outline=INK, width=3)
    draw.rectangle([left, top, right, top + BAR_HEIGHT], fill=INK)
    tracked(draw, left + 18, top + 6, title, BAR_FONT, PAPER, spacing=3)


def status_on_bar(draw, right, top, label, color, lit=True):
    width = tracked_width(draw, label, LABEL_FONT)
    tracked(draw, right - 18 - width, top + 11, label, LABEL_FONT, color)
    if lit:
        draw.rectangle([right - 36 - width, top + 14, right - 26 - width, top + 24], fill=color)


def model_tag(draw, x, y, model):
    width = draw.textlength(model, font=MODEL_FONT) + 18
    draw.rectangle([x, y, x + width, y + 26], fill=CLOUD_SHADE, outline=INK, width=2)
    draw.text((x + 9, y + 3), model, font=MODEL_FONT, fill=INK)
    return x + width


def status_pill(draw, right, y, label, done, blink):
    width = draw.textlength(label, font=STATUS_FONT) + 40
    fill, ink, dot = (SECONDARY_SOFT, SECONDARY_DEEP, SECONDARY) if done else (ACCENT_SOFT, INK, ACCENT)
    draw.rectangle([right - width, y, right, y + 26], fill=fill, outline=INK, width=2)
    if done or blink:
        draw.rectangle([right - width + 10, y + 8, right - width + 20, y + 18], fill=dot, outline=INK)
    draw.text((right - width + 28, y + 3), label, font=STATUS_FONT, fill=ink)
    return right - width


def portrait(canvas, draw, sprite, box):
    left, top, right, bottom = box
    draw.rectangle(box, fill=PAPER, outline=INK, width=2)
    thumbnail(canvas, sprite, (left + right) // 2, bottom - 5, bottom - top - 10, right - left - 10)


def compose(scene, session, speed, team, video_time):
    canvas = PAGE.copy()
    draw = ImageDraw.Draw(canvas)
    draw_sky(canvas, video_time)
    draw.text((60, 18), "AGENT WORLD", font=TITLE_FONT, fill=INK)
    badge = "a session building this very video"
    panel(draw, [60, 140, 60 + draw.textlength(badge, font=BADGE_FONT) + 56, 182], offset=4)
    draw.rectangle([76, 155, 87, 166], fill=ACCENT)
    draw.text((100, 146), badge, font=BADGE_FONT, fill=INK)

    left, top = SCENE_POSITION
    panel(draw, [left - 3, top - 3, left + 962, top + 642], offset=10)
    canvas.paste(scene.resize((960, 640), Image.NEAREST), SCENE_POSITION)
    if speed >= 1.8:
        label = f"×{round(speed)}"
        panel(draw, [896, top + 62, 1000, top + 112], fill=ACCENT, offset=5)
        draw.text((948 - draw.textlength(label, font=SPEED_FONT) / 2, top + 66), label, font=SPEED_FONT, fill=INK_STRONG)

    blink = int(video_time * 2) % 2 == 0
    lead, state = AGENTS["lead"], session.state if session else "idle"
    card(draw, [60, 872, 1012, 992], "MAIN AGENT")
    state_colors = {"working": ACCENT_ON_DARK, "done": SECONDARY_HI, "error": (255, 120, 100)}
    status_on_bar(draw, 1012, 872, state.upper(), state_colors.get(state, PAPER), lit=blink or state != "working")
    portrait(canvas, draw, world.SPRITES["stand_right"], [76, 922, 150, 980])
    draw.text((168, 918), lead["name"], font=NAME_FONT, fill=INK)
    model_tag(draw, 182 + draw.textlength(lead["name"], font=NAME_FONT), 926, lead["model"])
    goal_x = tracked(draw, 168, 965, "NOW", LABEL_FONT, ACCENT) + 12
    now = session.activity if session else ""
    draw.text((goal_x, 959), world.fit_text(draw, now, NOW_FONT, 990 - goal_x), font=NOW_FONT, fill=INK)

    members = list(team.items())[:5]
    finished = sum(member["done"] for _, member in members)
    card(draw, [60, 1012, 1012, 1012 + BAR_HEIGHT + 5 * ROW_HEIGHT + 6], "SUB AGENTS")
    summary = f"ORDERS FROM {lead['name'].upper()}" + (f" · {finished}/{len(members)} DONE" if members else "")
    status_on_bar(draw, 1012, 1012, summary, PAPER, lit=False)
    row_top = 1012 + BAR_HEIGHT + 3
    if not members:
        draw.text((90, row_top + 26), f"{lead['name']} has not delegated any work yet.", font=NOW_FONT, fill=MUTED)
    for index, (helper_id, member) in enumerate(members):
        agent = AGENTS[helper_id]
        if index:
            draw.line([76, row_top, 996, row_top], fill=GRIDLINE, width=2)
        fresh = video_time - member["ordered"] < NEW_ORDER_SECONDS and not member["done"]
        if fresh:
            draw.rectangle([63, row_top + 1, 1009, row_top + ROW_HEIGHT - 1], fill=ACCENT_SOFT)
            draw.rectangle([63, row_top + 1, 69, row_top + ROW_HEIGHT - 1], fill=ACCENT)
        portrait(canvas, draw, world.CAST.sprites.stand[(member["species"], 1)], [80, row_top + 9, 144, row_top + 67])
        draw.text((162, row_top + 6), agent["role"], font=ROLE_FONT, fill=INK)
        model_tag(draw, 174 + draw.textlength(agent["role"], font=ROLE_FONT), row_top + 9, agent["model"])
        label = "done" if member["done"] else member["doing"]
        status_pill(draw, 996, row_top + 9, world.fit_text(draw, label, STATUS_FONT, 250), member["done"], blink)
        order_x = tracked(draw, 162, row_top + 46, "ORDER", LABEL_FONT, ACCENT) + 10
        line = world.fit_text(draw, agent["order"], BRIEF_FONT, 996 - order_x)
        draw.text((order_x, row_top + 42), line, font=BRIEF_FONT, fill=MUTED)
        row_top += ROW_HEIGHT
    return canvas


def doing_now(message):
    path = message.get("path") or []
    if message.get("tool_class") == "web":
        return "searching the web"
    if path and world.is_file_name(path[-1]):
        return f"on {path[-1]}"
    return "running a command" if message.get("tool_class") == "shell" else "thinking"


def main(log_path, video_path):
    AGENTS.update(json.loads(Path(log_path).with_suffix("").with_suffix(".agents.json").read_text()))
    records, start = load_log(log_path)
    records = [record for record in records if record["t"] >= start or "map" in record]
    messages = [record for record in records if "msg" in record]
    main_sid = messages[0]["msg"]["sid"]
    cap = pacing([start] + [record["t"] for record in messages])
    records = scripted_ends(records, main_sid, start)
    if "map" in records[0]:
        records[0] = dict(records[0], t=start - INTRO_SECONDS)
    messages = [record for record in records if "msg" in record]
    SIM[0] = start - INTRO_SECONDS
    encoder = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", "1080x1440",
                                "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", video_path],
                               stdin=subprocess.PIPE)
    index, counter, team, cut, last_cut_end, frames, end_at = 0, [0], {}, None, 0.0, 0, None
    video_time, walked_in = 0.0, False
    while True:
        while index < len(records) and records[index]["t"] <= SIM[0]:
            message = apply_record(records[index], main_sid, counter)
            index += 1
            if not message or "helper" not in message:
                continue
            helper = world.sessions[main_sid].helpers.get(message["helper"][:12]) if main_sid in world.sessions else None
            if helper is None:
                continue
            member = team.setdefault(helper.helper_id, {"species": helper_species(helper), "done": False,
                                                        "ordered": video_time, "doing": "starting"})
            member["done"] = helper.finished
            if message["event"] == "helper_activity":
                member["doing"] = doing_now(message)
            if not helper.finished:
                member["species"] = helper_species(helper)
            folder, target = helper_folder(helper.path)
            lead_room = world.sessions[main_sid].avatar.street
            if (message["event"] == "helper_activity" and folder and folder != lead_room and cut is None
                    and video_time - last_cut_end > CUT_COOLDOWN):
                cut = {"folder": folder, "target": target, "species": member["species"], "started": SIM[0], "video": video_time,
                       "role": AGENTS[helper.helper_id]["role"], "doing": member["doing"]}
        if not walked_in and main_sid in world.sessions and frames == 0:
            street = world.street_at(())
            world.sessions[main_sid].avatar.x = (street.lot_x("Desktop") - INTRO_WALK_PIXELS) % street.length
            walked_in = True
        next_message = next((record["t"] for record in records[index:] if "msg" in record), None)
        speed = 1.0
        if next_message is not None and SIM[0] >= start + 0.5:
            previous = max((record["t"] for record in messages if record["t"] <= SIM[0]), default=start)
            speed = max(1.0, min(MAX_SPEED, (next_message - previous) / cap))
        if cut and video_time - cut["video"] > CUT_SECONDS:
            cut, last_cut_end = None, video_time
        dt = speed / FPS
        if main_sid in world.sessions:
            refresh_species(world.sessions[main_sid], team)
        scene = world.render(SIM[0], dt)
        if cut:
            scene = cut_view(cut, SIM[0])
        encoder.stdin.write(compose(scene, world.sessions.get(main_sid), speed, team, video_time).tobytes())
        frames += 1
        video_time += 1 / FPS
        SIM[0] += dt
        if index >= len(records):
            end_at = end_at if end_at is not None else video_time + TAIL_SECONDS
            if video_time >= end_at:
                break
    encoder.stdin.close()
    encoder.wait()
    print(f"video: {video_path} ({frames / FPS:.1f} s, {len(messages)} eventi)")


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
