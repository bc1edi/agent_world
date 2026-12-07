#!/usr/bin/env python3
import math
import sys

from PIL import Image

HIP_ROW = 54
LEG_SPLIT_COLUMN = 17
FRAME_COUNT = 8
SWING_PIXELS = 5
FOOT_LIFT_PIXELS = 2
PELVIS_ROW = 46
HEAD_ROW = 24
LAPTOP_ARM_COLUMN = 26
LAPTOP_ARM_ROWS = (24, 44)


def split_layers(sprite):
    names = ("head", "torso", "pelvis", "arm", "left_leg", "right_leg")
    layers = {name: Image.new("RGBA", sprite.size) for name in names}
    source = sprite.load()
    for y in range(sprite.height):
        for x in range(sprite.width):
            pixel = source[x, y]
            if pixel[3] == 0:
                continue
            if y >= HIP_ROW:
                name = "left_leg" if x < LEG_SPLIT_COLUMN else "right_leg"
            elif x >= LAPTOP_ARM_COLUMN and LAPTOP_ARM_ROWS[0] <= y < LAPTOP_ARM_ROWS[1]:
                name = "arm"
            elif y >= PELVIS_ROW:
                name = "pelvis"
            else:
                name = "head" if y < HEAD_ROW else "torso"
            layers[name].putpixel((x, y), pixel)
    return layers


def swing_leg(leg, swing, lift, height):
    swung = Image.new("RGBA", (leg.width + 2 * SWING_PIXELS, leg.height))
    source = leg.load()
    leg_length = height - HIP_ROW
    for y in range(HIP_ROW, height):
        progress = (y - HIP_ROW) / leg_length
        shift = round(swing * progress)
        lifted_y = y - round(lift * progress ** 2)
        for x in range(leg.width):
            pixel = source[x, y]
            if pixel[3]:
                swung.putpixel((x + SWING_PIXELS + shift, lifted_y), pixel)
    return swung


def walk_frame(sprite, phase):
    layers = split_layers(sprite)
    angle = 2 * math.pi * phase / FRAME_COUNT
    left_swing = SWING_PIXELS * math.sin(angle)
    right_swing = -left_swing
    left_lift = FOOT_LIFT_PIXELS * max(0.0, math.cos(angle))
    right_lift = FOOT_LIFT_PIXELS * max(0.0, -math.cos(angle))
    body_drop = 1 if abs(math.cos(angle)) > 0.7 else 0
    head_drop = max(body_drop, 1 if abs(math.cos(angle - math.pi / 4)) > 0.7 else 0)
    hip_sway = round(math.sin(angle))
    arm_lift = round(math.sin(2 * angle))

    frame = Image.new("RGBA", (sprite.width + 2 * SWING_PIXELS, sprite.height + 1))
    frame.alpha_composite(swing_leg(layers["right_leg"], right_swing, right_lift, sprite.height), (0, 0))
    frame.alpha_composite(swing_leg(layers["left_leg"], left_swing, left_lift, sprite.height), (0, 0))
    frame.alpha_composite(layers["pelvis"], (SWING_PIXELS + hip_sway, body_drop))
    frame.alpha_composite(layers["torso"], (SWING_PIXELS - hip_sway // 2 if hip_sway else SWING_PIXELS, body_drop))
    frame.alpha_composite(layers["head"], (SWING_PIXELS, head_drop))
    frame.alpha_composite(layers["arm"], (SWING_PIXELS, body_drop + arm_lift))
    return frame


def main(source_path, output_path):
    sprite = Image.open(source_path).convert("RGBA")
    frames = [walk_frame(sprite, phase) for phase in range(FRAME_COUNT)]
    sheet = Image.new("RGBA", (frames[0].width * FRAME_COUNT, frames[0].height))
    for index, frame in enumerate(frames):
        sheet.alpha_composite(frame, (index * frame.width, 0))
    sheet.save(output_path)
    print(output_path, sheet.size, "frame", frames[0].size)


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
