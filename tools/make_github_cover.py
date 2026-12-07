#!/usr/bin/env python3
"""Genera la copertina / social preview GitHub (1280x640, 2:1) per il repo agent_world.

Uso: make_github_cover.py [uscita.png]
Predefinito: clips/github-cover.png
"""
import os
import sys
import tempfile
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SITE = Path(os.environ.get("EDIMD_SITE", Path.home() / "Scrivania/FAKTOTUM_project/edi.md"))


def render_live_screen(out_path):
    """Genera un vero fotogramma 480x320 dal motore di pi/world.py con stanza, ologramma, creature solide e coriandoli."""
    os.environ.update({
        "AGENT_WORLD_PROFILE": "claude",
        "AGENT_WORLD_THEME": "light",
        "AGENT_WORLD_WEATHER": "clear",
        "AGENT_WORLD_MAP": "/nonexistent/map.json",
        "AGENT_WORLD_LOCATION": "/nonexistent/location.json",
    })
    sys.path.insert(0, str(ROOT / "pc"))
    sys.path.insert(0, str(ROOT / "pi"))
    sim = [100.0]
    orig_time = time.time
    time.time = lambda: sim[0]
    try:
        import world  # noqa: E402
        world.UI = world.UI_TEXTS["en"]

        streets = [
            {
                "n": "projects",
                "k": "folder",
                "m": 100,
                "f": 0,
                "x": [],
                "c": [
                    {
                        "n": "agent_world",
                        "k": "folder",
                        "m": 100,
                        "f": 0,
                        "c": [
                            {"n": "hooks", "k": "folder", "c": [], "m": 100, "x": [["world_notify.py", "code"]], "f": 0},
                            {"n": "pi", "k": "folder", "c": [], "m": 100, "x": [["world.py", "code"]], "f": 0},
                            {"n": "tools", "k": "folder", "c": [], "m": 100, "x": [["render.py", "code"]], "f": 0},
                        ],
                        "x": [
                            ["README.md", "doc"],
                            ["world.py", "code"],
                            ["cast.py", "code"],
                        ],
                    }
                ],
            }
        ]
        world.WORLD_MAP.root = streets
        world.WORLD_MAP.loaded_mtime = 1
        for place in list(world.streets.values()) + list(world.rooms.values()):
            place.rebuild_from_map()

        # Edi entra nella stanza agent_world e lavora su world.py
        world.apply_message({
            "sid": "gh-cover",
            "project": "agent_world",
            "path": ["projects", "agent_world", "world.py"],
            "file": True,
            "activity": "edits world.py",
            "state": "working",
            "action": "edit",
        })
        session = world.sessions["gh-cover"]
        room_path = ("projects", "agent_world")
        room = world.room_at(room_path)
        session.avatar.street = room_path
        session.avatar.x = room.lot_x("world.py") - world.STAND_BESIDE
        session.avatar.target_x = session.avatar.x
        session.avatar.facing = 1
        session.avatar.moving = False

        # Due sub agent nella stanza (robot + uccello)
        for hid, kind in (("plan-1", "Plan"), ("exp-1", "Explore")):
            world.apply_message({
                "sid": "gh-cover",
                "event": "helper_start",
                "helper": hid,
                "kind": kind,
                "tool_class": "files",
                "project": "agent_world",
                "path": ["projects", "agent_world", "world.py"],
            })

        # Avanza 3.5 s così Edi, robot e uccello sono completamente solidi
        for _ in range(105):
            sim[0] += 1 / 30
            frame = world.render(sim[0], 1 / 30)

        # Ora crea un nuovo file ologramma (sprites.png) e lancia coriandoli test passati
        room.create("sprites.png", "file", "image", sim[0])
        world.apply_message({
            "sid": "gh-cover",
            "event": "signal",
            "signals": ["tests_ok"],
            "project": "agent_world",
            "path": ["projects", "agent_world"],
        })

        for _ in range(28):
            sim[0] += 1 / 30
            frame = world.render(sim[0], 1 / 30)

        frame.convert("RGB").save(out_path)
    finally:
        time.time = orig_time


def parade_html():
    """Edi + tutti i 6 personaggi del cast allineati a scala intera esatta 2x sulla stessa linea di terra."""
    scale = 2
    floor_y = 602
    # (filename, w, h, center_x, z)
    items = [
        ("edi-stand.png", 45, 86, 622, 9),
        ("cast-bird-stand.png", 48, 46, 718, 8),
        ("cast-robot-stand.png", 48, 70, 796, 8),
        ("cast-alien-stand.png", 46, 64, 874, 8),
        ("cast-person-stand.png", 50, 78, 954, 8),
        ("cast-dinosaur-stand.png", 92, 64, 1068, 8),
        ("cast-animal-stand.png", 56, 38, 1188, 8),
    ]
    tags = []
    for filename, w, h, cx, z in items:
        sw, sh = w * scale, h * scale
        src = (ROOT / "pi/sprites" / filename).as_uri()
        tags.append(
            f'<img src="{src}" alt="{filename}" style="position:absolute;z-index:{z};image-rendering:pixelated;'
            f'left:{cx - sw // 2}px;top:{floor_y - sh}px;width:{sw}px;height:{sh}px;">'
        )
    return "\n".join(tags)


def build_html(screen_uri):
    fonts_uri = (SITE / "fonts").as_uri() + "/"
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<style>
  @font-face {{
    font-family: "Pixelify Sans";
    font-weight: 400 700;
    font-display: block;
    src: url("{fonts_uri}PixelifySans.woff2") format("woff2");
  }}
  @font-face {{
    font-family: "Montserrat";
    font-weight: 400 800;
    font-display: block;
    src: url("{fonts_uri}Montserrat.woff2") format("woff2");
  }}

  * {{ box-sizing: border-box; margin: 0; padding: 0; }}

  html, body {{
    width: 1280px;
    height: 640px;
    overflow: hidden;
    background: #f7f7f4;
  }}

  .cover {{
    position: relative;
    width: 1280px;
    height: 640px;
    overflow: hidden;
    background-color: #f7f7f4;
    background-image:
      linear-gradient(to right, #e6e5e0 2px, transparent 2px),
      linear-gradient(to bottom, #e6e5e0 2px, transparent 2px);
    background-size: 32px 32px;
    background-position: -1px -1px;
  }}

  .glow {{
    position: absolute;
    left: 960px;
    top: 300px;
    width: 720px;
    height: 540px;
    transform: translate(-50%, -50%);
    background: radial-gradient(circle, rgba(255, 241, 230, 0.85) 0%, rgba(247, 247, 244, 0) 70%);
    pointer-events: none;
  }}

  .cloud, .star {{
    position: absolute;
    pointer-events: none;
  }}

  /* ── LEFT COLUMN: TYPOGRAPHY & TAGLINE ── */
  .left {{
    position: absolute;
    left: 60px;
    top: 46px;
    width: 550px;
    z-index: 6;
  }}

  .pill {{
    display: inline-flex;
    align-items: center;
    gap: 10px;
    padding: 7px 16px;
    background: #ffffff;
    border: 3px solid #14130e;
    box-shadow: 4px 4px 0 #14130e;
    font-family: "Montserrat", sans-serif;
    font-size: 14px;
    font-weight: 800;
    color: #26251e;
    letter-spacing: 0.05em;
    text-transform: uppercase;
  }}

  .pill__dot {{
    width: 10px;
    height: 10px;
    background: #2cc97e;
    border: 2px solid #14130e;
  }}

  .title {{
    margin-top: 22px;
    font-family: "Pixelify Sans", monospace;
    font-weight: 700;
    line-height: 0.88;
    letter-spacing: -0.02em;
  }}

  .title__l1 {{
    display: block;
    font-size: 118px;
    color: #14130e;
    text-shadow: 5px 5px 0 rgba(245, 78, 0, 0.16);
  }}

  .title__l2 {{
    display: block;
    font-size: 118px;
    color: #f54e00;
    text-shadow: 5px 5px 0 rgba(20, 19, 14, 0.12);
  }}

  .bar {{
    margin-top: 20px;
    width: 118px;
    height: 8px;
    background: #f54e00;
    border: 2.5px solid #14130e;
    box-shadow: 3px 3px 0 #14130e;
  }}

  .subtitle {{
    margin-top: 20px;
    font-family: "Montserrat", sans-serif;
    font-size: 22px;
    font-weight: 600;
    line-height: 1.42;
    color: #26251e;
    max-width: 500px;
  }}

  .chips {{
    margin-top: 24px;
    display: flex;
    flex-wrap: wrap;
    gap: 10px;
    max-width: 500px;
  }}

  .chip {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    padding: 6px 13px;
    background: #ffffff;
    border: 2.5px solid #14130e;
    box-shadow: 3px 3px 0 #14130e;
    font-family: "Montserrat", sans-serif;
    font-size: 14px;
    font-weight: 700;
    color: #26251e;
  }}

  .chip__sq {{
    width: 8px;
    height: 8px;
    border: 1.5px solid #14130e;
  }}

  .footer {{
    position: absolute;
    left: 60px;
    bottom: 26px;
    display: flex;
    align-items: center;
    gap: 11px;
    z-index: 6;
  }}

  .footer__logo {{
    width: 26px;
    height: 26px;
  }}

  .footer__repo {{
    font-family: "Montserrat", sans-serif;
    font-size: 16px;
    font-weight: 800;
    color: #14130e;
    letter-spacing: 0.01em;
  }}

  .footer__sep {{
    color: #9a978f;
    font-family: "Montserrat", sans-serif;
    font-weight: 700;
  }}

  .footer__meta {{
    font-family: "Montserrat", sans-serif;
    font-size: 14px;
    font-weight: 700;
    color: #5a5852;
  }}

  /* ── RIGHT COLUMN: 3.5" TFT SCREEN CARD ── */
  .screen-card {{
    position: absolute;
    right: 52px;
    top: 38px;
    width: 504px;
    background: #14130e;
    border: 4px solid #14130e;
    box-shadow: 10px 10px 0 #14130e;
    z-index: 7;
  }}

  .screen-bar {{
    height: 36px;
    padding: 0 14px;
    display: flex;
    align-items: center;
    justify-content: space-between;
    background: #26251e;
    border-bottom: 3px solid #14130e;
  }}

  .screen-bar__title {{
    font-family: "Montserrat", sans-serif;
    font-size: 13px;
    font-weight: 800;
    color: #f7f7f4;
    letter-spacing: 0.08em;
  }}

  .screen-bar__live {{
    display: inline-flex;
    align-items: center;
    gap: 7px;
    font-family: "Montserrat", sans-serif;
    font-size: 12px;
    font-weight: 800;
    color: #80edb7;
    letter-spacing: 0.08em;
  }}

  .screen-bar__dot {{
    width: 8px;
    height: 8px;
    background: #2cc97e;
  }}

  .screen-frame {{
    padding: 8px;
    background: #14130e;
  }}

  .screen-img {{
    display: block;
    width: 480px;
    height: 320px;
    image-rendering: pixelated;
  }}

  /* Shared floor line for Edi + full 2x cast */
  .floor {{
    position: absolute;
    left: 568px;
    right: 36px;
    top: 602px;
    border-bottom: 3px dashed rgba(38, 37, 30, 0.34);
    z-index: 4;
  }}

  .edi-shadow {{
    position: absolute;
    left: 582px;
    top: 598px;
    width: 72px;
    height: 8px;
    background: rgba(20, 19, 14, 0.16);
    z-index: 5;
  }}

  .cast-label {{
    position: absolute;
    right: 40px;
    top: 610px;
    font-family: "Montserrat", sans-serif;
    font-size: 11px;
    font-weight: 700;
    color: #5a5852;
    letter-spacing: 0.07em;
    text-transform: uppercase;
    z-index: 6;
  }}
</style>
</head>
<body>
  <div class="cover">
    <div class="glow"></div>

    <!-- Subtle pixel clouds -->
    <svg viewBox="0 0 26 10" shape-rendering="crispEdges" class="cloud" style="left:508px; top:32px; width:152px;">
      <path d="M9 0h6v1h-6zM7 1h2v1h-2zM15 1h2v1h-2zM6 2h1v1h-1zM17 2h1v1h-1zM19 2h3v1h-3zM3 3h3v1h-3zM18 3h1v1h-1zM22 3h1v1h-1zM2 4h1v1h-1zM23 4h1v1h-1zM1 5h1v1h-1zM24 5h1v1h-1zM0 6h1v1h-1zM25 6h1v1h-1zM0 7h1v1h-1zM25 7h1v1h-1zM1 8h1v1h-1zM24 8h1v1h-1zM2 9h22v1h-22z" fill="#d8d6ce"/>
      <path d="M9 1h6v1h-6zM7 2h10v1h-10zM6 3h12v1h-12zM19 3h3v1h-3zM3 4h20v1h-20zM2 5h22v1h-22zM2 6h22v1h-22z" fill="#ffffff"/>
      <path d="M1 6h1v1h-1zM24 6h1v1h-1zM1 7h24v1h-24zM2 8h22v1h-22z" fill="#efeee8"/>
    </svg>

    <svg viewBox="0 0 18 8" shape-rendering="crispEdges" class="cloud" style="left:560px; top:264px; width:108px;">
      <path d="M5 0h4v1h-4zM3 1h2v1h-2zM9 1h2v1h-2zM12 1h2v1h-2zM2 2h1v1h-1zM11 2h1v1h-1zM14 2h1v1h-1zM1 3h1v1h-1zM15 3h2v1h-2zM0 4h1v1h-1zM17 4h1v1h-1zM0 5h1v1h-1zM17 5h1v1h-1zM1 6h1v1h-1zM16 6h1v1h-1zM2 7h14v1h-14z" fill="#d8d6ce"/>
      <path d="M5 1h4v1h-4zM3 2h8v1h-8zM12 2h2v1h-2zM2 3h13v1h-13zM2 4h14v1h-14z" fill="#ffffff"/>
      <path d="M1 4h1v1h-1zM16 4h1v1h-1zM1 5h16v1h-16zM2 6h14v1h-14z" fill="#efeee8"/>
    </svg>

    <!-- Pixel flowers / stars (clear of TFT bezel) -->
    <svg viewBox="0 0 27 27" shape-rendering="crispEdges" class="star" style="left:656px; top:140px; width:46px; transform:rotate(-10deg);">
      <path d="M11 1h5v1h-5zM10 2h1v1h-1zM16 2h1v1h-1zM9 3h1v1h-1zM17 3h1v1h-1zM8 4h1v1h-1zM18 4h1v1h-1zM8 5h1v1h-1zM18 5h1v1h-1zM4 6h5v1h-5zM18 6h5v1h-5zM3 7h1v1h-1zM9 7h1v1h-1zM17 7h1v1h-1zM23 7h1v1h-1zM2 8h1v1h-1zM9 8h1v1h-1zM17 8h1v1h-1zM24 8h1v1h-1zM1 9h1v1h-1zM10 9h1v1h-1zM16 9h1v1h-1zM25 9h1v1h-1zM1 10h1v1h-1zM10 10h1v1h-1zM16 10h1v1h-1zM25 10h1v1h-1zM1 11h1v1h-1zM25 11h1v1h-1zM1 12h1v1h-1zM25 12h1v1h-1zM1 13h1v1h-1zM25 13h1v1h-1zM2 14h1v1h-1zM9 14h2v1h-2zM16 14h2v1h-2zM24 14h1v1h-1zM3 15h1v1h-1zM6 15h3v1h-3zM18 15h3v1h-3zM23 15h1v1h-1zM4 16h2v1h-2zM21 16h2v1h-2zM4 17h1v1h-1zM13 17h1v1h-1zM22 17h1v1h-1zM4 18h1v1h-1zM13 18h1v1h-1zM22 18h1v1h-1zM4 19h1v1h-1zM13 19h1v1h-1zM22 19h1v1h-1zM4 20h1v1h-1zM13 20h1v1h-1zM22 20h1v1h-1zM4 21h1v1h-1zM13 21h1v1h-1zM22 21h1v1h-1zM5 22h1v1h-1zM13 22h1v1h-1zM21 22h1v1h-1zM6 23h1v1h-1zM12 23h1v1h-1zM14 23h1v1h-1zM20 23h1v1h-1zM7 24h5v1h-5zM15 24h5v1h-5z" fill="#2cc97e"/>
      <path d="M13 10h1v1h-1zM11 11h5v1h-5zM11 12h1v1h-1zM15 12h1v1h-1zM10 13h2v1h-2zM15 13h2v1h-2zM11 14h1v1h-1zM15 14h1v1h-1zM11 15h5v1h-5zM13 16h1v1h-1z" fill="#f54e00"/>
    </svg>

    <svg viewBox="0 0 27 27" shape-rendering="crispEdges" class="star" style="left:-42px; bottom:-36px; width:120px; transform:rotate(14deg); opacity:0.5;">
      <path d="M11 1h5v1h-5zM10 2h1v1h-1zM16 2h1v1h-1zM9 3h1v1h-1zM17 3h1v1h-1zM8 4h1v1h-1zM18 4h1v1h-1zM8 5h1v1h-1zM18 5h1v1h-1zM4 6h5v1h-5zM18 6h5v1h-5zM3 7h1v1h-1zM9 7h1v1h-1zM17 7h1v1h-1zM23 7h1v1h-1zM2 8h1v1h-1zM9 8h1v1h-1zM17 8h1v1h-1zM24 8h1v1h-1zM1 9h1v1h-1zM10 9h1v1h-1zM16 9h1v1h-1zM25 9h1v1h-1zM1 10h1v1h-1zM10 10h1v1h-1zM13 10h1v1h-1zM16 10h1v1h-1zM25 10h1v1h-1zM1 11h1v1h-1zM11 11h5v1h-5zM25 11h1v1h-1zM1 12h1v1h-1zM11 12h1v1h-1zM15 12h1v1h-1zM25 12h1v1h-1zM1 13h1v1h-1zM10 13h2v1h-2zM15 13h2v1h-2zM25 13h1v1h-1zM2 14h1v1h-1zM9 14h2v1h-2zM11 14h1v1h-1zM15 14h1v1h-1zM16 14h2v1h-2zM24 14h1v1h-1zM3 15h1v1h-1zM6 15h3v1h-3zM11 15h5v1h-5zM18 15h3v1h-3zM23 15h1v1h-1zM4 16h2v1h-2zM13 16h1v1h-1zM21 16h2v1h-2zM4 17h1v1h-1zM13 17h1v1h-1zM22 17h1v1h-1zM4 18h1v1h-1zM13 18h1v1h-1zM22 18h1v1h-1zM4 19h1v1h-1zM13 19h1v1h-1zM22 19h1v1h-1zM4 20h1v1h-1zM13 20h1v1h-1zM22 20h1v1h-1zM4 21h1v1h-1zM13 21h1v1h-1zM22 21h1v1h-1zM5 22h1v1h-1zM13 22h1v1h-1zM21 22h1v1h-1zM6 23h1v1h-1zM12 23h1v1h-1zM14 23h1v1h-1zM20 23h1v1h-1zM7 24h5v1h-5zM15 24h5v1h-5z" fill="#2cc97e"/>
    </svg>

    <!-- LEFT COLUMN -->
    <div class="left">
      <div class="pill">
        <span class="pill__dot"></span>
        <span>Raspberry Pi · 3.5&quot; TFT · Open Source</span>
      </div>

      <div class="title">
        <span class="title__l1">AGENT</span>
        <span class="title__l2">WORLD</span>
      </div>

      <div class="bar"></div>

      <p class="subtitle">
        A tiny pixel-art city on your desk that mirrors your coding agents in real time.
      </p>

      <div class="chips">
        <span class="chip"><span class="chip__sq" style="background:#f54e00"></span>folders = rooms</span>
        <span class="chip"><span class="chip__sq" style="background:#2cc97e"></span>files = furniture</span>
        <span class="chip"><span class="chip__sq" style="background:#00fff0"></span>sub agents = creatures</span>
      </div>
    </div>

    <div class="footer">
      <svg viewBox="0 0 120 120" shape-rendering="crispEdges" class="footer__logo">
        <rect x="80" y="0" width="40" height="40" fill="#c73a00"/>
        <rect x="0" y="80" width="40" height="40" fill="#c73a00"/>
        <rect x="0" y="0" width="90" height="90" fill="#f54e00"/>
        <rect x="30" y="30" width="90" height="90" fill="#26251e"/>
        <rect x="20" y="20" width="80" height="80" fill="#ffffff"/>
        <rect x="40" y="40" width="40" height="10" fill="#f54e00"/>
        <rect x="40" y="70" width="60" height="10" fill="#26251e"/>
      </svg>
      <span class="footer__repo">bc1edi/agent_world</span>
      <span class="footer__sep">·</span>
      <span class="footer__meta">MIT · Python · Zero AI calls</span>
    </div>

    <!-- RIGHT COLUMN: LIVE 480x320 TFT FRAME -->
    <div class="screen-card">
      <div class="screen-bar">
        <span class="screen-bar__title">3.5&quot; SPI DISPLAY · 480×320</span>
        <span class="screen-bar__live"><span class="screen-bar__dot"></span>LIVE HOOKS</span>
      </div>
      <div class="screen-frame">
        <img src="{screen_uri}" alt="Agent World live room" class="screen-img">
      </div>
    </div>

    <!-- EDI + FULL 2x SUB AGENT CAST ON ONE SHARED FLOOR -->
    <div class="floor"></div>
    <div class="edi-shadow"></div>
    {parade_html()}
    <div class="cast-label">protagonist &amp; sub agent cast</div>
  </div>
</body>
</html>
"""


def main():
    output = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "clips/github-cover.png"
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as folder:
        screen_path = Path(folder) / "screen.png"
        render_live_screen(screen_path)
        page_path = Path(folder) / "github_cover.html"
        page_path.write_text(build_html(screen_path.as_uri()), encoding="utf-8")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1280, "height": 640}, device_scale_factor=1)
            page.goto(page_path.as_uri(), wait_until="networkidle")
            page.evaluate("() => document.fonts.ready")
            page.wait_for_timeout(200)
            page.screenshot(path=str(output), type="png")
            browser.close()
    print(output)


if __name__ == "__main__":
    main()
