#!/usr/bin/env python3
import os
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BASE = Path(os.environ.get("CAST_BASE", Path(__file__).resolve().parent.parent / "pi"))
SPECIES = ["bird", "robot", "alien", "person", "dinosaur", "animal"]
LABELS = {"bird": "uccello · Explore", "robot": "robot · Plan", "alien": "alieno · web",
          "person": "persona · aiutante", "dinosaur": "dinosauro · lungo", "animal": "volpe · altro"}
PAPER = (68, 43, 97)
INK = (252, 252, 252)


def frames_of(name):
    sheet = Image.open(BASE / "sprites" / f"cast-{name}-walk.png").convert("RGBA")
    width = sheet.width // 8
    return [sheet.crop((i * width, 0, (i + 1) * width, sheet.height)) for i in range(8)]


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else "cast.png"
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 11)
    edi = Image.open(BASE / "sprites" / "edi-stand.png").convert("RGBA")
    rows = [frames_of(name) for name in SPECIES]
    cell_width = max(frame.width for row in rows for frame in row) + 4
    row_height = 96
    sheet = Image.new("RGB", (cell_width * 8 + 130, row_height * len(SPECIES) + 96), PAPER)
    draw = ImageDraw.Draw(sheet)
    for index, (name, row) in enumerate(zip(SPECIES, rows)):
        base_y = 96 + index * row_height + row_height - 6
        draw.text((4, base_y - 14), LABELS[name], font=font, fill=INK)
        for step, frame in enumerate(row):
            left = 130 + step * cell_width + (cell_width - frame.width) // 2
            sheet.paste(frame, (left, base_y - frame.height), frame)
        draw.line([(130, base_y + 1), (sheet.width, base_y + 1)], fill=(210, 210, 200))
    sheet.paste(edi, (60, 6), edi)
    draw.text((4, 80), "Edi (riferimento)", font=font, fill=INK)
    sheet = sheet.resize((sheet.width * 2, sheet.height * 2), Image.NEAREST)
    sheet.save(out)
    print(out, sheet.size)


if __name__ == "__main__":
    main()
