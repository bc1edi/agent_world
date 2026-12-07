#!/usr/bin/env python3
"""Copertina del reel, costruita sul modello di quella ufficiale di edi.md (reel/build_cover.py).

Uso: make_cover.py uscita.png
"""
import os
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
SITE = Path(os.environ.get("EDIMD_SITE", Path.home() / "Scrivania/FAKTOTUM_project/edi.md"))
sys.dont_write_bytecode = True
sys.path.insert(0, str(SITE / "reel"))
from build_cover import HTML  # noqa: E402

FLOOR_Y = 1468
AGENT_SCALE = 3
SUB_AGENTS = [("bird", 48, 46, 110), ("robot", 48, 70, 200), ("alien", 46, 64, 285), ("person", 50, 78, 366),
              ("dinosaur", 92, 64, 872)]


def sub_agents():
    tags = []
    for species, width, height, center_x in SUB_AGENTS:
        shown_width, shown_height = width * AGENT_SCALE, height * AGENT_SCALE
        source = (ROOT / "pi/sprites" / f"cast-{species}-stand.png").as_uri()
        tags.append(f'<img src="{source}" style="position:absolute;z-index:7;image-rendering:pixelated;'
                    f'left:{center_x - shown_width // 2}px;top:{FLOOR_Y - shown_height + 2}px;width:{shown_width}px;">')
    return "\n".join(tags)


def replace_once(html, old, new):
    if html.count(old) != 1:
        raise SystemExit(f"il modello di copertina è cambiato, non trovo: {old}")
    return html.replace(old, new)


def cover_html():
    html = HTML
    for old, new in (
        ("<span>vibecoder · orchestrator</span>", "<span>one lead agent · five sub agents</span>"),
        ('<span class="title-line1">VIBE FIRST</span>', '<span class="title-line1">HOW AGENTS</span>'),
        ('<span class="title-line2">CODE <span class="accent-word">FOLLOWS</span></span>',
         '<span class="title-line2" style="font-size:106px">BUILT THIS <span class="accent-word">REEL</span></span>'),
        ('style="left:-82px; top:1295px; width:255px;', 'style="left:-82px; top:1560px; width:255px;'),
        ('<div class="edi-wrap">', sub_agents() + '\n<div class="edi-wrap">'),
    ):
        html = replace_once(html, old, new)
    return html.replace("../fonts/", (SITE / "fonts").as_uri() + "/").replace("../assets/", (SITE / "assets").as_uri() + "/")


def main(output):
    with tempfile.TemporaryDirectory() as folder:
        page_path = Path(folder) / "cover.html"
        page_path.write_text(cover_html(), encoding="utf-8")
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
            page.goto(page_path.as_uri(), wait_until="networkidle")
            page.evaluate("() => document.fonts.ready")
            page.wait_for_timeout(200)
            page.screenshot(path=output, type="png")
            browser.close()
    print(output)


if __name__ == "__main__":
    main(sys.argv[1])
