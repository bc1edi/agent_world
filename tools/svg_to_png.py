#!/usr/bin/env python3
import re
import sys

from PIL import Image

RUN_PATTERN = re.compile(r"M(\d+) (\d+)h(\d+)v1h-\d+z")


def rasterize(svg_text):
    width, height = map(int, re.search(r'viewBox="0 0 (\d+) (\d+)"', svg_text).groups())
    image = Image.new("RGBA", (width, height))
    pixels = image.load()
    for tag in re.findall(r"<path [^>]*>", svg_text):
        fill = re.search(r'fill="(#[0-9a-fA-F]{6})"', tag)
        data = re.search(r' d="([^"]+)"', tag)
        if not fill or not data:
            continue
        color = tuple(int(fill.group(1)[i:i + 2], 16) for i in (1, 3, 5)) + (255,)
        for x, y, run in RUN_PATTERN.findall(data.group(1)):
            for offset in range(int(run)):
                pixels[int(x) + offset, int(y)] = color
    return image


if __name__ == "__main__":
    rasterize(open(sys.argv[1]).read()).save(sys.argv[2])
