#!/usr/bin/env python3
"""Generate the v0.1.0 YouTube tutorial & demo visual assets pack."""
import math
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "docs" / "v0.1-build-log" / "visuals"
MAP_PATH = ROOT / "tools" / "demo_map.json"

# Configure environment BEFORE importing pi/world.py.
# Leave AGENT_WORLD_THEME unset so world.py prebuilds both "light" and "dark" bundles.
os.environ.pop("AGENT_WORLD_THEME", None)
os.environ.update({
    "AGENT_WORLD_PROFILE": "multi",
    "AGENT_WORLD_MAP": str(MAP_PATH),
    "AGENT_WORLD_LOCATION": "/nonexistent/location.json",
    "AGENT_WORLD_WEATHER": "clear",
    "AGENT_WORLD_DEBUG": "0",
})
sys.path.insert(0, str(ROOT / "pi"))

# Patch time.time() to a deterministic simulation clock aligned with demo_map.json timestamps.
BASE_TIME = 1765120000.0
SIM = [BASE_TIME]
time.time = lambda: SIM[0]

from PIL import Image, ImageDraw, ImageFont  # noqa: E402
import cast as cast_mod  # noqa: E402
import world  # noqa: E402

# Lock theme switching to explicit activate_theme() calls.
world.THEME_FIXED = True
world.WEATHER.coordinates = None

WIDTH, HEIGHT = world.WIDTH, world.HEIGHT  # 480x320
FONT_BOLD = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 13)
FONT_BANNER = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18)
FONT_PILL = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 10)


def reset_world(theme="light", weather="clear", t=BASE_TIME):
    """Reset simulation clock, sessions, effects, transitions, and theme."""
    SIM[0] = float(t)
    with world.sessions_lock:
        world.sessions.clear()
    world.TOASTS._toasts.clear()
    world.DOORS.clear()
    world.TRANSITIONS.cancel()
    world.JUICE.clear()
    world.CAMERA.reset()
    world._GREETING_COOLDOWNS.clear()
    world._VIEW_STATE.update({
        "mode": None,
        "map_submode": None,
        "focused_id": None,
        "focused_agent": None,
        "camera_owner": None,
    })
    if world.CAST is not None:
        world.CAST.creatures.clear()
    if world.PASSERS is not None:
        world.PASSERS.present.clear()
        world.PASSERS.leaving.clear()
    if world.CROWD is not None:
        world.CROWD.shift.clear()
        world.CROWD.phase.clear()

    if world.THEME_NAME != theme:
        world.activate_theme(theme)
    world.WEATHER.condition = weather
    world.refresh_map(SIM[0])


def find_thunder_peak_time(base=BASE_TIME):
    """Find a timestamp near `base` where lightning flash_strength is near peak."""
    for offset_ms in range(0, 12000, 20):
        t = base + offset_ms / 1000.0
        if world.WEATHER_FX.flash_strength(t) >= 0.90:
            return t
    return base


def place_session(
    sid,
    agent="claude",
    model="",
    street=(),
    target_file=None,
    project="agent-world",
    activity="working",
    state="working",
    action="",
    interaction="",
    x=None,
    facing=1,
    born_age=10.0,
    updated_age=0.0,
    trail=None,
    signals=None,
):
    """Create and precisely place a session inside `world.sessions`."""
    goal = tuple(street) + ((target_file,) if target_file else ())
    msg = {
        "sid": sid,
        "agent": agent,
        "model": model,
        "path": list(goal),
        "file": bool(target_file),
        "project": project,
        "activity": activity,
        "state": state,
    }
    if action:
        msg["action"] = action
    if interaction:
        msg["interaction"] = interaction

    world.apply_message(msg)
    # Clear the join toast so static screenshots stay clean unless signals push one.
    world.TOASTS._toasts.clear()

    with world.sessions_lock:
        session = world.sessions[sid]
        session.born_at = SIM[0] - born_age
        session.updated_at = SIM[0] - updated_age
        session.avatar.street = tuple(street)
        place = world.room_at(street) if street else world.street_at(())
        if x is not None:
            session.avatar.x = float(x)
        elif target_file and street:
            session.avatar.x = float(place.lot_x(target_file) - world.STAND_BESIDE)
        elif street:
            session.avatar.x = float(world.ROOM_HOME_X)
        else:
            session.avatar.x = float(world.LOT_WIDTH // 2)
        session.avatar.facing = facing
        session.avatar.moving = False
        session.avatar.enter_left = -1.0
        session.avatar.walk_in_target = None
        session.avatar.pending_transition = False
        session.avatar.camera_center = float(max(WIDTH // 2, min(place.length - WIDTH // 2, session.avatar.x)))
        if trail is not None:
            session.trail = [tuple(p) for p in trail]

    if signals:
        world.apply_message({"sid": sid, "event": "signal", "signals": list(signals)})

    return world.sessions[sid]


def draw_corner_pill(frame, text, accent=(245, 78, 0), pos=(8, 28)):
    """Draw a crisp compact label pill onto a 480x320 frame."""
    draw = ImageDraw.Draw(frame)
    tw = draw.textlength(text, font=FONT_PILL)
    x0, y0 = pos
    x1, y1 = int(x0 + tw + 18), y0 + 16
    draw.rounded_rectangle([x0, y0, x1, y1], radius=4, fill=(20, 19, 14), outline=accent, width=1)
    draw.ellipse([x0 + 5, y0 + 5, x0 + 10, y0 + 10], fill=accent)
    draw.text((x0 + 13, y0 + 2), text, font=FONT_PILL, fill=(247, 247, 244))


def compose_labeled_grid(tiles, cols, rows, header_h=28, bg=(14, 15, 22)):
    """Compose (image, title, accent) tiles into a crisp cols x rows grid with dark header strips."""
    tile_w, tile_h = WIDTH, HEIGHT
    cell_h = header_h + tile_h
    canvas = Image.new("RGB", (cols * tile_w, rows * cell_h), bg)
    draw = ImageDraw.Draw(canvas)

    for idx, (img, title, accent) in enumerate(tiles):
        col = idx % cols
        row = idx // cols
        x0 = col * tile_w
        y0 = row * cell_h
        draw.rectangle([x0, y0, x0 + tile_w - 1, y0 + header_h - 1], fill=(20, 19, 14))
        draw.rectangle([x0, y0 + header_h - 2, x0 + tile_w - 1, y0 + header_h - 1], fill=accent)
        draw.ellipse([x0 + 10, y0 + 9, x0 + 18, y0 + 17], fill=accent)
        draw.text((x0 + 24, y0 + 6), title, font=FONT_BOLD, fill=(247, 247, 244))
        canvas.paste(img, (x0, y0 + header_h))
        if col > 0:
            draw.line([x0, y0, x0, y0 + cell_h - 1], fill=(42, 44, 58), width=1)

    return canvas


def compose_tight_grid(tiles, cols, rows):
    """Compose 480x320 images into an exact (cols*480) x (rows*320) sheet."""
    canvas = Image.new("RGB", (cols * WIDTH, rows * HEIGHT))
    for idx, img in enumerate(tiles):
        x0 = (idx % cols) * WIDTH
        y0 = (idx // cols) * HEIGHT
        canvas.paste(img, (x0, y0))
    return canvas


# ---------------------------------------------------------------------------
# 1 & 2. Room Archetypes (Day & Night Rain/Thunder)
# ---------------------------------------------------------------------------

ARCHETYPE_SPECS = [
    ("1. DEV LAB (project + core)", ("agent-world", "pi"), "world.py", "edit", (245, 78, 0)),
    ("2. GALLERY", ("gallery",), "poster-01.png", "read", (150, 90, 220)),
    ("3. CINEMA", ("cinema",), "teaser-v01.mp4", "read", (255, 200, 0)),
    ("4. LIBRARY", ("library",), "design-doc.md", "read", (31, 138, 101)),
    ("5. AUDIO LAB (music)", ("music",), "synthwave-loop.wav", "work", (20, 150, 190)),
    ("6. MARKET (Downloads)", ("Downloads",), "sprites-pack.zip", "read", (245, 78, 0)),
    ("7. 3D STUDIO", ("studio-3d",), "enclosure.blend", "edit", (44, 201, 126)),
    ("8. DEPOT (warehouse)", ("agent-world", "node_modules"), "bundle.tar.gz", "search", (230, 160, 20)),
    ("9. VAULT", ("vault",), "file protetto", "wait", (234, 174, 18)),
    ("10. LOFT (folder + F4 skylight)", ("workspace", "deep-lab", "level-3", "attic"), "experiment.py", "edit", (90, 130, 180)),
]


def render_archetypes_sheet(night=False):
    thunder_t = find_thunder_peak_time(BASE_TIME + 2.0) if night else BASE_TIME
    tiles = []
    for idx, (label, path, fname, interaction, accent) in enumerate(ARCHETYPE_SPECS):
        is_thunder = night and idx == 0
        weather = "thunder" if is_thunder else ("rain" if night else "clear")
        t = thunder_t if is_thunder else (BASE_TIME + 1.4 + idx * 0.25)
        reset_world(theme="dark" if night else "light", weather=weather, t=t)

        state = "waiting" if interaction == "wait" else "working"
        action = "edit" if interaction == "edit" else ""
        sess = place_session(
            f"arch_{idx}",
            agent="claude",
            model="sonnet-4",
            street=path,
            target_file=fname,
            project="/".join(path),
            activity=f"{interaction} {fname}",
            state=state,
            action=action,
            interaction=interaction,
            x=148,
            facing=1,
        )
        # Keep camera_left=0 so EXIT door, primary window, skylight, and furniture are framed together.
        sess.avatar.camera_center = 340.0 if interaction == "search" else WIDTH / 2.0
        world.CAMERA.center = sess.avatar.camera_center
        world.CAMERA.travel = 0.0
        frame = world.render(SIM[0], 0.05)

        title = "1. DEV LAB (night + thunder flash)" if is_thunder else (f"{label} · night rain" if night else label)
        tiles.append((frame, title, accent))

    return compose_labeled_grid(tiles, cols=5, rows=2)


# ---------------------------------------------------------------------------
# 3. Multi-Agent Cast Showcase (2x2 -> 960x640)
# ---------------------------------------------------------------------------

def render_multi_agent_cast():
    tiles = []

    # Tile 1: Street view with Claude, Gemini, Codex, OpenCode side-by-side
    reset_world(theme="light", weather="clear", t=BASE_TIME + 2.0)
    street_team = [
        ("s_cld", "claude", "sonnet-4", "agent-world", 62, 1),
        ("s_gem", "gemini", "2.5-pro", "gallery", 160, 1),
        ("s_cdx", "codex", "gpt-5", "cinema", 258, -1),
        ("s_opc", "opencode", "opencode", "library", 358, -1),
    ]
    for sid, ag, mod, proj, xpos, face in street_team:
        place_session(
            sid, agent=ag, model=mod, street=(), target_file=None,
            project=proj, activity="collaborating on street", state="working",
            x=xpos, facing=face, updated_age=0.1 if sid == "s_cld" else 0.5,
        )
    # Keep s_cld focused and camera_left=0 so all 4 agents stay centered in 0..480
    for _ in range(4):
        SIM[0] += 0.05
        world.sessions["s_cld"].avatar.camera_center = 240.0
        world.CAMERA.center = 240.0
        frame1 = world.render(SIM[0], 0.05)
    draw_corner_pill(frame1, "STREET · 4 AGENTS (CLD, GEM, CDX, OPC)", accent=(232, 108, 62))
    tiles.append(frame1)

    # Tile 2: Dev Lab (agent-world/pi) with 5 agents + accessories + HUD
    reset_world(theme="light", weather="clear", t=BASE_TIME + 3.0)
    prev_max_passers = cast_mod.MAX_PASSERS
    cast_mod.MAX_PASSERS = 4
    try:
        lab_team = [
            ("l_cld", "claude", "sonnet-4", "world.py", "edit", "edit", 140, 1),
            ("l_gem", "gemini", "2.5-pro", "rooms.py", "read", "", 212, 1),
            ("l_ocw", "openclaw", "claw", "citymap.py", "search", "", 282, -1),
            ("l_hrm", "hermes", "hermes-3", "agents.py", "think", "think", 352, -1),
            ("l_loc", "local", "qwen3:32b", "hud.py", "shell", "", 422, -1),
        ]
        for idx, (sid, ag, mod, fname, inter, act, xpos, face) in enumerate(lab_team):
            place_session(
                sid, agent=ag, model=mod, street=("agent-world", "pi"),
                target_file=fname, project="agent-world/pi",
                activity=f"{inter} {fname}", state="working", action=act, interaction=inter,
                x=xpos, facing=face, updated_age=0.05 if idx == 0 else 0.2 + idx * 0.05,
            )
        world.sessions["l_cld"].avatar.camera_center = 240.0
        world.CAMERA.center = 240.0
        for _ in range(3):
            SIM[0] += 0.05
            # Pin x so Crowd spreads cleanly without agents walking to target slots
            for sid, _, _, _, _, _, xpos, _ in lab_team:
                world.sessions[sid].avatar.x = float(xpos)
            frame2 = world.render(SIM[0], 0.05)
    finally:
        cast_mod.MAX_PASSERS = prev_max_passers
    draw_corner_pill(frame2, "DEV LAB · 5 AGENTS + HUD", accent=(20, 184, 166), pos=(8, 46))
    tiles.append(frame2)

    # Tile 3: Subagent cast (bird, robot, alien, dinosaur) with briefing spark & hologram materialization
    reset_world(theme="dark", weather="clear", t=BASE_TIME + 4.0)
    lead = place_session(
        "sub_lead", agent="claude", model="sonnet-4", street=(),
        target_file="agent-world", project="agent-world",
        activity="briefing 4 subagents", state="working", action="think",
        x=68, facing=1,
    )
    lead.avatar.camera_center = 240.0
    world.CAMERA.center = 240.0

    helpers_spec = [
        ("h1", "Explore", "", ["agent-world", "pi"], 0.0),
        ("h2", "Plan", "", ["agent-world", "adapters"], 0.0),
        ("h3", "other", "web", ["agent-world", "docs"], 0.0),
        ("h4", "general-purpose", "", ["agent-world", "tests"], 120.0),  # > 90s -> dinosaur
    ]
    for hid, kind, tool_cls, hpath, age_offset in helpers_spec:
        world.apply_message({
            "sid": "sub_lead",
            "event": "helper_start",
            "helper": hid,
            "kind": kind,
            "tool_class": tool_cls,
            "path": hpath,
        })
        if age_offset > 0:
            lead.helpers[hid].started_at = SIM[0] - age_offset

    # Prime CAST once, then position all 4 hologram creatures across the street with a fresh briefing spark
    world.render(SIM[0], 0.05)
    positions_ages = [
        (("sub_lead", "h1"), 154.0, 1.15),
        (("sub_lead", "h2"), 226.0, 0.90),
        (("sub_lead", "h3"), 302.0, 0.65),
        (("sub_lead", "h4"), 384.0, 0.52),
    ]
    for ckey, cx, b_age in positions_ages:
        c = world.CAST.creatures[ckey]
        c.x = cx
        c.born_age = b_age
        c.visible = True
        c.moving = False
        c.mode = "out"
        c.facing = -1 if cx > 280 else 1
    world.CROWD.shift.clear()
    world.JUICE.clear()
    world.JUICE.emit_briefing_spark(76.0, 384.0, world.GROUND_Y - 42, (255, 200, 0))
    SIM[0] += 0.14
    lead.avatar.x = 68.0
    frame3 = world.render(SIM[0], 0.04)
    draw_corner_pill(frame3, "SUBAGENT CAST · HOLOGRAMS + SPARK", accent=(110, 220, 245))
    tiles.append(frame3)

    # Tile 4: Night street with rain puddle reflections, drones, fireworks + COMMIT ✓ toast
    reset_world(theme="dark", weather="rain", t=BASE_TIME + 5.0)
    night_lead = place_session(
        "n_cld", agent="claude", model="sonnet-4", street=(),
        target_file="agent-world", project="agent-world",
        activity="git commit -m 'v0.1.0'", state="done",
        x=180, facing=1,
    )
    night_lead.avatar.camera_center = 240.0
    world.CAMERA.center = 240.0
    world.apply_message({"sid": "n_cld", "event": "signal", "signals": ["commit"]})
    # Advance 0.65s so toast is fully slid in and all 3 fireworks bursts are active
    for _ in range(13):
        SIM[0] += 0.05
        night_lead.avatar.x = 180.0
        frame4 = world.render(SIM[0], 0.05)
    draw_corner_pill(frame4, "NIGHT RAIN · DRONES + FIREWORKS", accent=(44, 201, 126))
    tiles.append(frame4)

    return compose_tight_grid(tiles, cols=2, rows=2)


# ---------------------------------------------------------------------------
# 4. Interactions Sheet (4x2 -> 1920x640)
# ---------------------------------------------------------------------------

INTERACTION_SPECS = [
    ("1. READ", ("library",), "design-doc.md", "working", "", "read", (110, 220, 245), "light"),
    ("2. EDIT", ("agent-world", "pi"), "world.py", "working", "edit", "edit", (245, 78, 0), "light"),
    ("3. SEARCH", ("agent-world", "pi"), "rooms.py", "working", "", "search", (110, 220, 245), "dark"),
    ("4. SHELL", ("agent-world", "adapters"), "claude.py", "working", "", "shell", (44, 201, 126), "dark"),
    ("5. WEB", ("gallery",), "poster-01.png", "working", "", "web", (110, 220, 245), "light"),
    ("6. THINK", ("studio-3d",), "enclosure.blend", "working", "think", "think", (124, 92, 250), "light"),
    ("7. WAIT", ("music",), "synthwave-loop.wav", "waiting", "", "wait", (255, 200, 0), "dark"),
    ("8. ERROR", ("agent-world", "tests"), "test_v01_suite.py", "error", "", "error", (180, 35, 24), "dark"),
]


def render_interactions_sheet():
    tiles = []
    for idx, (label, path, fname, state, action, interaction, accent, theme) in enumerate(INTERACTION_SPECS):
        # Choose a timestamp where search's radar sweep sits near center (~x=240)
        if interaction == "search":
            k = round((BASE_TIME + 6.0) * 2.2 / math.pi)
            t_use = (k * math.pi + 0.15) / 2.2
        else:
            t_use = BASE_TIME + 6.0 + idx * 0.35
        reset_world(theme=theme, weather="clear", t=t_use)
        sess = place_session(
            f"int_{idx}",
            agent="claude",
            model="sonnet-4",
            street=path,
            target_file=fname,
            project="/".join(path),
            activity=f"{interaction}: {fname}",
            state=state,
            action=action,
            interaction=interaction,
            x=148,
            facing=1,
        )
        sess.avatar.camera_center = 340.0 if interaction == "search" else WIDTH / 2.0
        world.CAMERA.center = sess.avatar.camera_center
        if interaction == "error":
            # Advance 0.35s so smoke plumes + warning badge are lively, without shake offset clipping
            SIM[0] += 0.35
            world.CAMERA.shake_left = 0.0
        else:
            world.CAMERA.shake_left = 0.0
        frame = world.render(SIM[0], 0.05)
        draw_corner_pill(frame, f"{label} · {fname}", accent=accent)
        tiles.append(frame)

    return compose_tight_grid(tiles, cols=4, rows=2)


# ---------------------------------------------------------------------------
# 5. City Map Flat vs Isometric (Day & Night, 2x2 -> 960x640)
# ---------------------------------------------------------------------------

def render_citymap_flat_vs_iso():
    t = BASE_TIME + 10.0
    agents_spec = [
        ("m_cld", "claude", "sonnet-4", ("agent-world", "pi"), [("library",), ("workspace",), ("agent-world",)]),
        ("m_gem", "gemini", "2.5-pro", ("agent-world", "adapters"), [("gallery",), ("studio-3d",), ("agent-world",)]),
        ("m_cdx", "codex", "gpt-5", ("agent-world", "tests"), [("Downloads",), ("cinema",), ("agent-world",)]),
        ("m_loc", "local", "qwen3:32b", ("agent-world", "assets"), [("music",), ("vault",), ("agent-world",)]),
    ]

    def _render_map_tile(theme, iso, title, subtitle):
        reset_world(theme=theme, weather="clear", t=t)
        for sid, ag, mod, path, trail in agents_spec:
            place_session(sid, agent=ag, model=mod, street=path, project="agent-world", state="working", trail=trail)
        map_agents = world._build_map_agents(list(world.sessions.values()), SIM[0])
        view = (
            world.CITY_VIEW.render_iso(("agent-world",), SIM[0], agents=map_agents)
            if iso
            else world.CITY_VIEW.render_flat(("agent-world",), SIM[0], agents=map_agents)
        )
        world.draw_map_header(ImageDraw.Draw(view), SIM[0], title=title, subtitle=subtitle)
        return view.convert("RGB")

    tiles = [
        _render_map_tile("light", False, "FLAT VIEW · DAY", "· old ◂ river ▸ new"),
        _render_map_tile("light", True, "ISOMETRIC · DAY", "· agent-world"),
        _render_map_tile("dark", False, "FLAT VIEW · NIGHT", "· old ◂ river ▸ new"),
        _render_map_tile("dark", True, "ISOMETRIC · NIGHT", "· agent-world"),
    ]
    return compose_tight_grid(tiles, cols=2, rows=2)


# ---------------------------------------------------------------------------
# 6. Before / After Comparison (2 cols x 3 rows + Top Banner)
# ---------------------------------------------------------------------------

def render_before_after():
    banner_h = 44
    canvas = Image.new("RGB", (WIDTH * 2, banner_h + HEIGHT * 3), (20, 19, 14))
    draw = ImageDraw.Draw(canvas)

    # Top title banner
    draw.rectangle([0, 0, WIDTH - 1, banner_h - 1], fill=(38, 37, 30))
    draw.rectangle([WIDTH, 0, WIDTH * 2 - 1, banner_h - 1], fill=(20, 32, 42))
    draw.line([WIDTH, 0, WIDTH, banner_h + HEIGHT * 3], fill=(245, 78, 0), width=2)
    draw.line([0, banner_h - 2, WIDTH * 2, banner_h - 2], fill=(245, 78, 0), width=2)

    left_title = "v0.0 (BEFORE)"
    right_title = "v0.1 (AFTER)"
    lw = draw.textlength(left_title, font=FONT_BANNER)
    rw = draw.textlength(right_title, font=FONT_BANNER)
    draw.text(((WIDTH - lw) / 2, 11), left_title, font=FONT_BANNER, fill=(214, 212, 204))
    draw.text((WIDTH + (WIDTH - rw) / 2, 11), right_title, font=FONT_BANNER, fill=(128, 237, 183))

    # Row 1: Project Room
    v00_proj = Image.open(OUT_DIR / "v00_baseline_room_project.png").convert("RGB")
    reset_world(theme="light", weather="clear", t=BASE_TIME + 12.2)
    s1 = place_session(
        "ba_proj", agent="claude", model="sonnet-4",
        street=("agent-world", "pi"), target_file="world.py",
        project="agent-world/pi", activity="edit world.py",
        state="working", action="edit", interaction="edit", x=148, facing=1,
    )
    s1.avatar.camera_center = WIDTH / 2.0
    world.CAMERA.center = WIDTH / 2.0
    v01_proj = world.render(SIM[0], 0.05)

    # Row 2: Cinema Room
    v00_cin = Image.open(OUT_DIR / "v00_baseline_room_cinema.png").convert("RGB")
    reset_world(theme="light", weather="clear", t=BASE_TIME + 13.0)
    s2 = place_session(
        "ba_cin", agent="claude", model="sonnet-4",
        street=("cinema",), target_file="teaser-v01.mp4",
        project="cinema", activity="preview teaser-v01.mp4",
        state="working", interaction="read", x=148, facing=1,
    )
    s2.avatar.camera_center = WIDTH / 2.0
    world.CAMERA.center = WIDTH / 2.0
    v01_cin = world.render(SIM[0], 0.05)

    # Row 3: City Map
    v00_map = Image.open(OUT_DIR / "v00_baseline_map.png").convert("RGB")
    reset_world(theme="light", weather="clear", t=BASE_TIME + 14.0)
    for sid, ag, mod, path, trail in (
        ("ba_c", "claude", "sonnet-4", ("agent-world", "pi"), [("library",), ("agent-world",)]),
        ("ba_g", "gemini", "2.5-pro", ("agent-world", "adapters"), [("gallery",), ("agent-world",)]),
        ("ba_x", "codex", "gpt-5", ("agent-world", "tests"), [("cinema",), ("agent-world",)]),
        ("ba_l", "local", "qwen3:32b", ("agent-world", "assets"), [("music",), ("agent-world",)]),
    ):
        place_session(sid, agent=ag, model=mod, street=path, project="agent-world", state="working", trail=trail)
    map_agents = world._build_map_agents(list(world.sessions.values()), SIM[0])
    v01_map = world.CITY_VIEW.render_iso(("agent-world",), SIM[0], agents=map_agents)
    world.draw_map_header(ImageDraw.Draw(v01_map), SIM[0], title="ISOMETRIC · agent-world", subtitle="")
    v01_map = v01_map.convert("RGB")

    rows = [
        (v00_proj, v01_proj, "PROJECT ROOM -> DEV LAB"),
        (v00_cin, v01_cin, "CINEMA ROOM -> VELVET THEATER"),
        (v00_map, v01_map, "FLAT MAP -> 2.5D ISOMETRIC"),
    ]
    for r_idx, (left_img, right_img, row_tag) in enumerate(rows):
        y = banner_h + r_idx * HEIGHT
        canvas.paste(left_img, (0, y))
        canvas.paste(right_img, (WIDTH, y))
        pill_pos = (WIDTH + 8, y + 48) if r_idx == 2 else (WIDTH + 8, y + 28)
        draw_corner_pill(canvas, row_tag, accent=(245, 78, 0), pos=pill_pos)
        if r_idx > 0:
            draw.line([0, y, WIDTH * 2, y], fill=(42, 44, 58), width=2)

    return canvas


# ---------------------------------------------------------------------------
# 7. Choreographed Transitions Video (320 frames @ 20 FPS -> 960x640 MP4)
# ---------------------------------------------------------------------------

def render_demo_transitions_mp4(out_path):
    """Pipe 320 raw RGB24 frames (480x320 @ 20 FPS) straight to ffmpeg -> 960x640 H.264."""
    fps = 20
    dt = 1.0 / fps
    total_frames = 320

    # Start at BASE_TIME + 7.0 so when we reach frame ~255 (+12.75s -> BASE_TIME + 19.75s... wait):
    # At BASE_TIME + 22..39 (% 60 in 22..39, % 40 in 22..39), idle_view == "map" and render_idle == "iso"!
    # With t0 = BASE_TIME + 10.0: frame 260 is t = BASE_TIME + 23.0 -> 23 % 60 = 23 (<40) and 23 % 40 = 23 (>=22) -> "iso"!
    reset_world(theme="light", weather="clear", t=BASE_TIME + 10.0)

    # Setup Claude + Gemini walking on the street toward agent-world
    claude = place_session(
        "v_cld", agent="claude", model="sonnet-4",
        street=(), target_file="agent-world", project="agent-world",
        activity="entering agent-world", state="working", x=92.0, facing=1,
    )
    gemini = place_session(
        "v_gem", agent="gemini", model="2.5-pro",
        street=(), target_file="gallery", project="gallery",
        activity="reviewing gallery", state="working", x=142.0, facing=1,
    )
    claude.avatar.camera_center = 160.0
    world.CAMERA.center = 160.0

    cmd = [
        "ffmpeg",
        "-y",
        "-f", "rawvideo",
        "-pix_fmt", "rgb24",
        "-s", f"{WIDTH}x{HEIGHT}",
        "-r", str(fps),
        "-i", "-",
        "-vf", f"scale={WIDTH * 2}:{HEIGHT * 2}:flags=neighbor",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-crf", "18",
        "-movflags", "+faststart",
        str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    frames_written = 0

    def emit(n=1):
        nonlocal frames_written
        for _ in range(n):
            if frames_written >= total_frames:
                return
            SIM[0] += dt
            img = world.render(SIM[0], dt)
            proc.stdin.write(img.tobytes())
            frames_written += 1

    try:
        # Stage 1 (~55 frames): Street walk (Claude + Gemini) -> open agent-world door -> shutter into agent-world
        # Keep Claude focused so camera follows him
        for _ in range(55):
            claude.updated_at = SIM[0]
            emit(1)
            if claude.avatar.street == ("agent-world",) and not world.TRANSITIONS.active:
                break
        # Pad remaining of stage 1 if needed up to ~48 frames
        while frames_written < 48:
            claude.updated_at = SIM[0]
            emit(1)

        # Stage 2 (~58 frames): Inside agent-world -> fast walk / iris into pi Dev Lab
        # Position Claude slightly closer to pi door if needed or let him walk into pi
        world.apply_message({
            "sid": "v_cld", "agent": "claude", "model": "sonnet-4",
            "path": ["agent-world", "pi"], "file": False,
            "project": "agent-world/pi", "activity": "entering pi Dev Lab",
            "state": "working",
        })
        # Let him walk smoothly toward pi (x=610) and enter
        for _ in range(72):
            claude.updated_at = SIM[0]
            emit(1)
            if claude.avatar.street == ("agent-world", "pi") and not world.TRANSITIONS.active:
                break

        # Stage 3 (~44 frames): Edit world.py in Dev Lab (code scroll + COMMIT ✓ fireworks)
        world.apply_message({
            "sid": "v_cld", "agent": "claude", "model": "sonnet-4",
            "path": ["agent-world", "pi", "world.py"], "file": True,
            "project": "agent-world/pi", "activity": "editing world.py",
            "state": "working", "action": "edit", "interaction": "edit",
        })
        for _ in range(24):
            claude.updated_at = SIM[0]
            emit(1)
        world.apply_message({"sid": "v_cld", "event": "signal", "signals": ["commit"]})
        world.apply_message({
            "sid": "v_cld", "agent": "claude", "model": "sonnet-4",
            "path": ["agent-world", "pi", "world.py"], "file": True,
            "project": "agent-world/pi", "activity": "committed v0.1.0",
            "state": "done",
        })
        emit(28)

        # Stage 4 (~24 frames): Elevator transition F2 -> F3 into agent-world/pi/profiles
        def _to_f3():
            claude.avatar.start_transition(("agent-world", "pi", "profiles"), world.ROOM_HOME_X, SIM[0])
            claude.goal = ("agent-world", "pi", "profiles")
            claude.goal_is_file = False
            claude.state = "working"
            claude.action = ""
            claude.interaction = "work"
            claude.project = "pi/profiles"
            claude.activity = "inspecting multi.json"
            world.CAMERA.reset()

        world.TRANSITIONS.start(
            "elevator",
            accent=world.resolve_room_style(("agent-world", "pi", "profiles"), world.WORLD_MAP).accent_color,
            label="F2 → F3",
            on_midpoint=_to_f3,
        )
        emit(24)

        # Stage 5 (~48 frames): Fast travel (teleport) to cinema door -> curtain door opening
        cinema_door_x = world.street_at(()).lot_x("cinema")
        landing = cinema_door_x - 86
        world.apply_message({
            "sid": "v_cld", "agent": "claude", "model": "sonnet-4",
            "path": ["cinema"], "file": False,
            "project": "cinema", "activity": "opening cinema curtain",
            "state": "working",
        })
        # Override midpoint once to land outside cinema door and walk through its curtain door!
        def _to_cinema_curb():
            claude.avatar.start_transition((), landing, SIM[0])
            claude.goal = ("cinema",)
            claude.goal_is_file = False
            claude.avatar.facing = 1
            world.CAMERA.reset()

        world.TRANSITIONS.start("teleport", accent=world.NEON_CYAN, on_midpoint=_to_cinema_curb)
        for _ in range(52):
            claude.updated_at = SIM[0]
            emit(1)
            if claude.avatar.street == ("cinema",) and not world.TRANSITIONS.active:
                break

        # Stage 6 (~36 frames): Night + rain switch outside cinema with curtain glow & wet reflections
        def _night_rain_curb():
            world.activate_theme("dark")
            world.WEATHER.condition = "rain"
            claude.avatar.start_transition((), cinema_door_x - 36, SIM[0])
            claude.goal = ("cinema",)
            claude.goal_is_file = False
            claude.avatar.facing = 1
            claude.state = "working"
            claude.activity = "night rain patrol"
            world.CAMERA.reset()
            world.DOORS.open_door(((), "cinema"), style="curtain", light_color=(255, 190, 80), is_exit=False, hold=2.0)

        world.TRANSITIONS.start("iris", center_x=WIDTH / 2.0, center_y=HEIGHT / 2.0, accent=world.WARNING, on_midpoint=_night_rain_curb)
        # Keep Claude near cinema door looking at glowing curtain door in night rain
        for _ in range(34):
            claude.updated_at = SIM[0]
            claude.avatar.x = cinema_door_x - 36
            claude.avatar.street = ()
            claude.goal = ()
            emit(1)

        # Stage 7 (remaining frames up to 320): Focus wipe to IsometricView City Map with multi-agent pins!
        # Put active sessions into resting state so world.render() triggers focus wipe into IsometricView!
        place_session("v_cdx", agent="codex", model="gpt-5", street=("agent-world", "tests"),
                      project="agent-world", state="done", updated_age=100.0,
                      trail=[("cinema",), ("agent-world",)])
        place_session("v_loc", agent="local", model="qwen3:32b", street=("agent-world", "adapters"),
                      project="agent-world", state="done", updated_age=100.0,
                      trail=[("music",), ("agent-world",)])
        claude.goal = ("agent-world", "pi")
        claude.avatar.street = ("agent-world", "pi")
        claude.trail = [("cinema",), ("agent-world",)]
        claude.state = "done"
        claude.updated_at = SIM[0] - 100.0
        gemini.goal = ("agent-world", "assets")
        gemini.avatar.street = ("agent-world", "assets")
        gemini.trail = [("gallery",), ("agent-world",)]
        gemini.state = "done"
        gemini.updated_at = SIM[0] - 100.0

        # Ensure SIM[0] lands inside the IsometricView window (% 60 < 40 and % 40 >= 22)
        rem = SIM[0] % 40.0
        if rem < 22.0:
            SIM[0] += (22.5 - rem)
        while frames_written < total_frames:
            emit(1)

    finally:
        proc.stdin.close()
        stderr = proc.stderr.read().decode("utf-8", errors="replace")
        ret = proc.wait()
        if ret != 0:
            raise RuntimeError(f"ffmpeg failed ({ret}): {stderr}")

    return frames_written


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    outputs = {}

    img1 = render_archetypes_sheet(night=False)
    p1 = OUT_DIR / "v01_room_archetypes_day.png"
    img1.save(p1)
    outputs[p1.name] = (img1.size, p1.stat().st_size)

    img2 = render_archetypes_sheet(night=True)
    p2 = OUT_DIR / "v01_room_archetypes_night_rain.png"
    img2.save(p2)
    outputs[p2.name] = (img2.size, p2.stat().st_size)

    img3 = render_multi_agent_cast()
    p3 = OUT_DIR / "v01_multi_agent_cast.png"
    img3.save(p3)
    outputs[p3.name] = (img3.size, p3.stat().st_size)

    img4 = render_interactions_sheet()
    p4 = OUT_DIR / "v01_interactions_sheet.png"
    img4.save(p4)
    outputs[p4.name] = (img4.size, p4.stat().st_size)

    img5 = render_citymap_flat_vs_iso()
    p5 = OUT_DIR / "v01_citymap_flat_vs_iso.png"
    img5.save(p5)
    outputs[p5.name] = (img5.size, p5.stat().st_size)

    img6 = render_before_after()
    p6 = OUT_DIR / "v01_before_after.png"
    img6.save(p6)
    outputs[p6.name] = (img6.size, p6.stat().st_size)

    p7 = OUT_DIR / "v01_demo_transitions.mp4"
    frames = render_demo_transitions_mp4(p7)
    outputs[p7.name] = (f"{frames} frames", p7.stat().st_size)

    for name, (info, size) in outputs.items():
        print(f"OK {name}: {info}, {size} bytes")


if __name__ == "__main__":
    main()
