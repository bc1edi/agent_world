#!/usr/bin/env python3
import sys

from PIL import Image

FRAME_COUNT = 4
HAND_COLUMNS = (14, 28)
HAND_ROWS = (32, 40)
SLEEVE = (38, 37, 30, 255)
SKIN_TONES = {(213, 155, 120, 255), (176, 114, 82, 255), (241, 199, 168, 255)}
LAPTOP_START = (28, 24)
GLYPH_BRIGHT = (44, 201, 126, 255)
GLYPH_DIM = (31, 138, 101, 255)
HAND_OFFSETS = (0, -1, 0, 1)


def type_frame(sprite, step):
    frame = sprite.copy()
    source = sprite.load()
    target = frame.load()
    hand = [(x, y) for x in range(*HAND_COLUMNS) for y in range(*HAND_ROWS) if source[x, y] in SKIN_TONES]
    for x, y in hand:
        target[x, y] = SLEEVE
    for x, y in hand:
        target[x, y + HAND_OFFSETS[step]] = source[x, y]
    swap = {GLYPH_BRIGHT: GLYPH_DIM, GLYPH_DIM: GLYPH_BRIGHT} if step % 2 else {}
    for x in range(LAPTOP_START[0], sprite.width):
        for y in range(LAPTOP_START[1], 44):
            if source[x, y] in swap:
                target[x, y] = swap[source[x, y]]
    return frame


def main(source_path, output_path):
    sprite = Image.open(source_path).convert("RGBA")
    frames = [type_frame(sprite, step) for step in range(FRAME_COUNT)]
    sheet = Image.new("RGBA", (sprite.width * FRAME_COUNT, sprite.height))
    for index, frame in enumerate(frames):
        sheet.paste(frame, (index * sprite.width, 0))
    sheet.save(output_path)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
