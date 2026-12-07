#!/usr/bin/env python3
"""Hand-crafted pixel art cast generator matching Edi's exact style & palette."""
import math
import sys
from pathlib import Path
from PIL import Image

FRAME_COUNT = 8
OUTPUT = Path(__file__).resolve().parent.parent / "pi" / "sprites"

# === STRICT EDI-HARMONIZED PALETTE ===
# Core Edi greys
OUTLINE = (20, 19, 14, 255)      # '#' 1px silhouette & seam outline
DARK    = (38, 37, 30, 255)      # 'd' near-black shadow / trousers / dark hair
MID     = (58, 56, 47, 255)      # 'm' charcoal midtone
LIGHT_G = (84, 80, 68, 255)      # 'h' charcoal highlight (from Edi)

# Skin (exact Edi skin tones)
SKIN_SH = (176, 114, 82, 255)    # 'S'
SKIN    = (213, 155, 120, 255)   # 's'
SKIN_HI = (241, 199, 168, 255)   # 'l' (also Edi sneaker midsole)
SKIN_SP = (253, 226, 202, 255)   # 'L'

# Orange (exact Edi sneaker/accent tones + deep shadow)
ORG_DK  = (138, 40, 0, 255)      # '0' deep orange far shadow
ORG_SH  = (184, 54, 0, 255)      # 'O' orange shadow
ORG     = (245, 78, 0, 255)      # 'o' orange base
ORG_HI  = (255, 115, 51, 255)    # 'p' orange highlight

# Green (exact Edi laptop tones + darker step)
GRN_DK  = (20, 96, 70, 255)      # 'e' deep green shadow
GRN_SH  = (31, 138, 101, 255)    # 'g' emerald shadow / jacket base
GRN     = (44, 201, 126, 255)    # 'G' vivid green base / jacket highlight
GRN_HI  = (128, 237, 183, 255)   # 'k' green highlight (exact Edi)

# Blue-green (teal steps anchored on Edi's (31,138,101))
TEAL_SH = (20, 96, 80, 255)      # 'T' blue-green shadow
TEAL    = (31, 138, 101, 255)    # 'B' blue-green base (exact Edi)
TEAL_HI = (64, 192, 152, 255)    # 'b' blue-green highlight

# Paper white (exact Edi whites + shadow steps)
WHT_DK  = (178, 176, 168, 255)   # 'u' deep white shadow
WHT_SH  = (214, 212, 204, 255)   # 'v' paper-white shadow
WHT     = (247, 247, 244, 255)   # 'w' paper-white base
WHT_HI  = (255, 255, 255, 255)   # 'W' pure white highlight

# Lavender-grey steel (muted steps for Robot)
LAV_DK  = (82, 79, 98, 255)      # 'z' far-limb steel shadow
LAV_SH  = (108, 104, 126, 255)   # 'r' robot shadow
LAV     = (146, 142, 166, 255)   # 'R' robot base
LAV_HI  = (188, 185, 206, 255)   # 'q' robot highlight bevel

# Accent glow cyan — ONLY for eyes and screens
CYAN    = (0, 255, 240, 255)     # 'c'

CMAP = {
    '#': OUTLINE,
    'd': DARK,
    'm': MID,
    'h': LIGHT_G,
    'S': SKIN_SH,
    's': SKIN,
    'l': SKIN_HI,
    'L': SKIN_SP,
    '0': ORG_DK,
    'O': ORG_SH,
    'o': ORG,
    'p': ORG_HI,
    'e': GRN_DK,
    'g': GRN_SH,
    'G': GRN,
    'k': GRN_HI,
    'T': TEAL_SH,
    'B': TEAL,
    'b': TEAL_HI,
    'u': WHT_DK,
    'v': WHT_SH,
    'w': WHT,
    'W': WHT_HI,
    'z': LAV_DK,
    'r': LAV_SH,
    'R': LAV,
    'q': LAV_HI,
    'c': CYAN,
}

ALLOWED_RGB = {rgba[:3] for rgba in CMAP.values()}


class PixelCanvas:
    """Hard-edge pixel-art canvas (strictly alpha 0 or 255, no AA)."""

    def __init__(self, width, height):
        self.width = width
        self.height = height
        self.image = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        self.px = self.image.load()

    def put(self, x, y, color):
        ix, iy = int(round(x)), int(round(y))
        if 0 <= ix < self.width and 0 <= iy < self.height:
            self.px[ix, iy] = color

    def get(self, x, y):
        if 0 <= x < self.width and 0 <= y < self.height:
            return self.px[x, y]
        return (0, 0, 0, 0)

    def stamp(self, art, ox, oy, cmap=CMAP, flip_x=False):
        lines = [line for line in art.splitlines() if line.strip() != ""]
        for dy, line in enumerate(lines):
            row = line[::-1] if flip_x else line
            for dx, ch in enumerate(row):
                if ch in ('.', ' '):
                    continue
                self.put(ox + dx, oy + dy, cmap[ch])

    def composite(self, other, ox=0, oy=0):
        opx = other.px
        for y in range(other.height):
            ty = oy + y
            if ty < 0 or ty >= self.height:
                continue
            for x in range(other.width):
                c = opx[x, y]
                if c[3] == 255:
                    tx = ox + x
                    if 0 <= tx < self.width:
                        self.px[tx, ty] = c

    def add_outline(self, color=OUTLINE, skip_top_of=None):
        """Add crisp 1px 4-connected outline around opaque pixels.
        If `skip_top_of` is given as (cx, cy, r), omit outline pixels inside that
        top joint cap so limbs can blend organically into a torso when desired."""
        src = [
            [self.px[x, y][3] == 255 for x in range(self.width)]
            for y in range(self.height)
        ]
        for y in range(self.height):
            for x in range(self.width):
                if src[y][x]:
                    continue
                if skip_top_of is not None:
                    jx, jy, jr = skip_top_of
                    if y <= jy and math.hypot(x - jx, y - jy) <= jr:
                        continue
                if (
                    (x > 0 and src[y][x - 1])
                    or (x + 1 < self.width and src[y][x + 1])
                    or (y > 0 and src[y - 1][x])
                    or (y + 1 < self.height and src[y + 1][x])
                ):
                    self.px[x, y] = color

    def draw_capsule(self, pts, radii, c_hi, c_mid, c_sh, outline=True,
                     sock_t=None, sock_colors=None, open_root=False):
        """
        Draw a crisp pixel-exact articulated limb along polyline `pts`
        with interpolated radii `radii`, directional top-left 3-tone shading,
        optional lower-limb band (`sock_t`, `sock_colors`), and crisp 1px outline.
        """
        layer = PixelCanvas(self.width, self.height)
        seg_lens = []
        total_len = 0.0
        for i in range(len(pts) - 1):
            dx = pts[i + 1][0] - pts[i][0]
            dy = pts[i + 1][1] - pts[i][1]
            L = math.hypot(dx, dy)
            seg_lens.append(L)
            total_len += L
        total_len = max(total_len, 1e-6)

        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        rmax = max(radii) + 2
        x0 = max(0, int(math.floor(min(xs) - rmax)))
        x1 = min(self.width - 1, int(math.ceil(max(xs) + rmax)))
        y0 = max(0, int(math.floor(min(ys) - rmax)))
        y1 = min(self.height - 1, int(math.ceil(max(ys) + rmax)))

        lx, ly = -0.7071, -0.7071  # Light from above-left

        for y in range(y0, y1 + 1):
            for x in range(x0, x1 + 1):
                best_ratio = 999.0
                best_dot = 0.0
                best_prog = 0.0
                cum = 0.0
                for i in range(len(pts) - 1):
                    ax, ay = pts[i]
                    bx, by = pts[i + 1]
                    vx, vy = bx - ax, by - ay
                    L2 = vx * vx + vy * vy
                    if L2 < 1e-6:
                        t = 0.0
                    else:
                        t = max(0.0, min(1.0, ((x - ax) * vx + (y - ay) * vy) / L2))
                    cx = ax + t * vx
                    cy = ay + t * vy
                    dx = x - cx
                    dy = y - cy
                    dist = math.hypot(dx, dy)
                    r = radii[i] + t * (radii[i + 1] - radii[i])
                    if r <= 0:
                        cum += seg_lens[i]
                        continue
                    ratio = dist / r
                    if ratio < best_ratio:
                        best_ratio = ratio
                        if dist > 1e-4:
                            best_dot = (dx / dist) * lx + (dy / dist) * ly
                        else:
                            best_dot = 0.0
                        best_prog = (cum + t * seg_lens[i]) / total_len
                    cum += seg_lens[i]

                if best_ratio <= 1.0:
                    hi, mid, sh = c_hi, c_mid, c_sh
                    if sock_t is not None and best_prog >= sock_t:
                        hi, mid, sh = sock_colors
                    if best_dot > 0.35 and best_ratio > 0.30:
                        col = hi
                    elif best_dot < -0.25 and best_ratio > 0.25:
                        col = sh
                    else:
                        col = mid
                    layer.px[x, y] = col

        if outline:
            skip = (pts[0][0], pts[0][1] - 0.5, radii[0] + 1.5) if open_root else None
            layer.add_outline(OUTLINE, skip_top_of=skip)
        self.composite(layer)


# =====================================================================
# 1. BIRD (Explore) — 48 x 46 px
# Small round bird, blue-green body, paper-white belly, orange beak &
# legs, flaps its wings while hopping.
# =====================================================================

BIRD_BODY = """
.....................##.............
...................##b##............
.................##bb#bb##..........
...............##bbbbbbBBB##........
..............#bbbbBBBBBBBBB#.......
.............#bbbBBBBBBBBBBBB#......
............#bbbBBBBBBBBBBBBBB#.....
............#bbBBBBBB#W#BBBBBB#.....
............#bbBBBBBB###BBBBBB#.....
............#bbBBBBBBBBBBBBBBB###...
............#bbBBBBBBBBBBBBBB#ppp##.
............#bbBBBBBBBBBBBBBB#poooo#
...........#bbbBBBBBBBBBBBBBB######.
....####..#bbbBBBBBBBBBBBBBBB#OOO#..
...#bbbb##bbbBBBBBBBBBBBBBBWW####...
..#bbbBBbbbbBBBBBBBBBBBBBBWWww#.....
.#bbBBBBBBBBBBBBBBBBBBBBBWWwww#.....
.#TTBBBBBBBBBBBBBBBBBBBBWWwwww#.....
..#TTTBBBBBBBBBBBBBBBBBWWwwwww#.....
...#TTTBBBBBBBBBBBBBBBWWwwwwww#.....
....###TTTBBBBBBBBBBBWWwwwwwww#.....
.......#TTTBBBBBBBBBWWwwwwwwwv#.....
........#TTTBBBBBBBWWwwwwwwwwv#.....
.........#TTTBBBBBWWwwwwwwwwv#......
..........#TTTBBBWWwwwwwwwwvv#......
...........##TTTWwwwwwwwwwvv#.......
.............##Twwwwwwwwwvv#........
...............#wwwwwwwvv##.........
................##vvvvv##...........
..................#####.............
"""

BIRD_WING_FOLD = """
.......#######.......
.....##bbbbbbb##.....
....#bbBBBBBBBBB#....
...#bbBBBBBBBBBBB#...
..#bBBTBBBBBBBBBB#...
.#bBBTTBBBBBBBBB#....
.#TTTBBBBBBBBBB#.....
..###TTBBBBBB##......
.....########........
"""

BIRD_WING_UP = """
...####..............
..#bbbb##............
..#bbBBBB##..........
...#bBBBBBB##........
....#bBBBBBBB##......
.....#bBBBBBBBB#.....
......#bBTBBBBBB#....
.......#TTBBBBBB#....
........#TTBBBBB#....
.........##TTBB#.....
...........####......
"""

BIRD_WING_MID = """
..#####..............
.#bbbbb###...........
#bbBBBBBBB###........
#bBTBBBBBBBBB##......
.#TTBBBBBBBBBBB#.....
..##TTBBBBBBBBB#.....
....###TTBBBB##......
.......######........
"""

BIRD_WING_DOWN = """
..........######.....
........##bbbbbb##...
.......#bbBBBBBBBB#..
......#bbBBBBBBBBB#..
.....#bBBBBBBBBBBB#..
....#bBTBBBBBBBBBB#..
...#bBTTBBBBBBBBB#...
..#bBTTBBBBBBBB##....
..#TTTBBBBBBB##......
..#TTBBBBBB##........
...###BBB##..........
......###............
"""

BIRD_FOOT_NEAR = """
..##....
.#po#...
.#po#...
.#oO####
#pooooo#
########
"""

BIRD_FOOT_FAR = """
..##....
.#oO#...
.#oO#...
.#OO####
#OOOOOO#
########
"""

BIRD_FOOT_TUCKED = """
...##...
..#po#..
.#oO#...
#poO##..
#pooo#..
.#####..
"""


def bird(phase, moving=True):
    """48 x 46 px small round blue-green bird hopping & flapping."""
    canvas = PixelCanvas(48, 46)
    if not moving:
        body_dy = 0
        wing_kind = "fold"
        airborne = 0
        foot_sep = (17, 25)
    else:
        hop_table = [
            # (body_dy, wing_kind, airborne_lift, (far_foot_x, near_foot_x))
            (0,  "fold", 0, (17, 25)),   # 0: Contact A (grounded on y=45)
            (1,  "up",   0, (18, 24)),   # 1: Crouch & wings up (grounded)
            (-4, "down", 4, (16, 22)),   # 2: Hop peak & strong downstroke
            (-2, "mid",  2, (19, 25)),   # 3: Descent & wing flare
            (0,  "fold", 0, (19, 24)),   # 4: Contact B (grounded on y=45)
            (1,  "up",   0, (18, 25)),   # 5: Crouch & wings up (grounded)
            (-4, "down", 4, (16, 22)),   # 6: Hop peak & strong downstroke
            (-2, "mid",  2, (19, 25)),   # 7: Descent & wing flare
        ]
        body_dy, wing_kind, airborne, foot_sep = hop_table[phase]

    bx = 6
    by = 8 + body_dy
    far_x, near_x = foot_sep

    # Slender crisp orange bird legs (behind body)
    if airborne == 0:
        leg_top_y = by + 27
        # Slim 2px-wide vertical shins with 1px outline
        for lx, c1, c2, foot_art in (
            (far_x, ORG, ORG_SH, BIRD_FOOT_FAR),
            (near_x, ORG_HI, ORG, BIRD_FOOT_NEAR),
        ):
            for y in range(leg_top_y, 42):
                canvas.put(lx + 1, y, OUTLINE)
                canvas.put(lx + 2, y, c1)
                canvas.put(lx + 3, y, c2)
                canvas.put(lx + 4, y, OUTLINE)
            canvas.stamp(foot_art, lx, 40)
    else:
        fy = 40 - airborne
        canvas.stamp(BIRD_FOOT_TUCKED, far_x, fy - 1)
        canvas.stamp(BIRD_FOOT_TUCKED, near_x, fy)

    # Round body + head + pointed orange beak + feathered tail
    canvas.stamp(BIRD_BODY, bx, by)

    # Flapping feathered wing
    if wing_kind == "fold":
        canvas.stamp(BIRD_WING_FOLD, bx + 6, by + 16)
    elif wing_kind == "up":
        canvas.stamp(BIRD_WING_UP, bx + 5, by + 4)
    elif wing_kind == "mid":
        canvas.stamp(BIRD_WING_MID, bx + 4, by + 13)
    elif wing_kind == "down":
        canvas.stamp(BIRD_WING_DOWN, bx + 5, by + 17)

    return canvas.image


# =====================================================================
# 2. FOX / ANIMAL (other tasks) — 56 x 38 px
# Orange fox, paper-white chest and tail tip, four-leg diagonal gait.
# =====================================================================

FOX_TAIL_MID = """
....###..............
...#WWw##............
..#WWwwww##..........
..#Wwwwwvvp##........
..#wwvvppoooo##......
...#vvpoooooooo##....
....#pooooooooooo#...
.....#oooooooooooO#..
......#oOOOOOOOOOO#..
.......###OOOOOOOO#..
..........#########..
"""

FOX_TAIL_UP = """
...###...............
..#WWw##.............
.#WWwwww##...........
.#Wwwwwvvp##.........
.#wwvvppoooo##.......
..#vvpoooooooo##.....
...#pooooooooooo#....
....#ooooooooooOO#...
.....##OOOOOOOOOO#...
.......###OOOOOOO#...
..........########...
"""

FOX_TAIL_DOWN = """
.....###.............
....#WWw##...........
...#WWwwww##.........
...#Wwwwvvpp##.......
....#vvppooooo##.....
.....#pooooooooo##...
......#ooooooooooo#..
.......#oOOOOOOOOO#..
........##OOOOOOOO#..
..........#########..
"""

FOX_BODY = """
........#############......
.....###ppppppppppooo##....
...##pppooooooooooooooo#...
..#ppoooooooooooooooooW#...
..#ooooooooooooooooooWWw#..
.#ooooooooooooooooooWWww#..
.#ooooOOOOOOOOOOOOoWwwww#..
..#OOOOOOOOOOOOOOoWwwwwv#..
...##OOOOOOOOOO##Wwwwwv#...
.....##########..#wwwv#....
..................####.....
"""

FOX_HEAD = """
....##....##........
...#d#...#d#........
..#dO#..#dw#........
..#OO#.#pww#........
..#Oo###pvw#........
..#oopppooO#........
.#ppooooooO#........
.#pooooo#Wo###......
.#pooooo###oop###...
.#oWWoooooooWww##...
..#WWwwwwwwwwv##....
...#Wwwwwvvv##......
....#########.......
"""


def animal(phase, moving=True):
    """56 x 38 px orange fox with four-leg diagonal gait."""
    canvas = PixelCanvas(56, 38)

    if not moving:
        dy = 0
        tail_kind = "mid"
        # Distinct 4-leg stance so every leg reads clearly!
        fb = (-2, 0)
        ff = (2, 0)
        nb = (2, 0)
        nf = (-1, 0)
    else:
        gait_table = [
            # dy, tail, FB(dx,lift), FF(dx,lift), NB(dx,lift), NF(dx,lift)
            (0,  "mid",  (-4, 0), (-3, 0), (3, 0),  (4, 0)),   # 0: Contact A (NF fwd, FB back)
            (1,  "down", (-1, 0), (0, 2),  (0, 2),  (1, 0)),   # 1: Down A
            (0,  "mid",  (2, 0),  (3, 3),  (-3, 3), (-2, 0)),  # 2: Passing A
            (-1, "up",   (4, 1),  (4, 1),  (-4, 1), (-4, 0)),  # 3: Reach A
            (0,  "mid",  (3, 0),  (4, 0),  (-4, 0), (-3, 0)),  # 4: Contact B (FF fwd, NB back)
            (1,  "down", (0, 2),  (1, 0),  (-1, 0), (0, 2)),   # 5: Down B
            (0,  "mid",  (-3, 3), (-2, 0), (2, 0),  (3, 3)),   # 6: Passing B
            (-1, "up",   (-4, 1), (-4, 0), (4, 1),  (4, 1)),   # 7: Reach B
        ]
        dy, tail_kind, fb, ff, nb, nf = gait_table[phase]

    ground_y = 36  # 1px outline under paw reaches y=37 (bottom edge)
    body_x = 15
    body_y = 16 + dy
    head_x = 34
    head_y = 6 + dy

    hip_x, hip_y = body_x + 5, body_y + 7
    sh_x, sh_y = body_x + 20, body_y + 7

    def draw_fox_leg(px, py, dx, lift, far=False, is_back=False):
        fx = px + dx
        fy = ground_y - lift
        knee_x = (px + fx) * 0.5 + (-2.0 if is_back else (1.0 if lift > 0 else -0.5))
        knee_y = (py + fy) * 0.5 - lift * 0.35
        if far:
            c_hi, c_mid, c_sh = ORG, ORG_SH, ORG_DK
            sock = (MID, DARK, DARK)
        else:
            c_hi, c_mid, c_sh = ORG_HI, ORG, ORG_SH
            sock = (LIGHT_G, MID, DARK)
        pts = [(px, py), (knee_x, knee_y), (fx, fy), (fx + 1.5, fy)]
        radii = [2.3 if is_back else 1.9, 1.5, 1.3, 1.2]
        canvas.draw_capsule(pts, radii, c_hi, c_mid, c_sh, outline=True,
                            sock_t=0.58, sock_colors=sock, open_root=not far)

    # 1. Bushy tail behind body
    if tail_kind == "up":
        canvas.stamp(FOX_TAIL_UP, 1, 9 + dy)
    elif tail_kind == "down":
        canvas.stamp(FOX_TAIL_DOWN, 1, 13 + dy)
    else:
        canvas.stamp(FOX_TAIL_MID, 1, 11 + dy)

    # 2. Far legs (behind torso)
    draw_fox_leg(hip_x + 1, hip_y, fb[0], fb[1], far=True, is_back=True)
    draw_fox_leg(sh_x + 1, sh_y, ff[0], ff[1], far=True, is_back=False)

    # 3. Torso
    canvas.stamp(FOX_BODY, body_x, body_y)

    # 4. Near legs (merged organically at top hip/shoulder!)
    draw_fox_leg(hip_x - 1, hip_y + 1, nb[0], nb[1], far=False, is_back=True)
    draw_fox_leg(sh_x - 1, sh_y + 1, nf[0], nf[1], far=False, is_back=False)

    # 5. Fox Head
    canvas.stamp(FOX_HEAD, head_x, head_y)

    return canvas.image


# =====================================================================
# 3. ROBOT (Plan) — 48 x 70 px
# Lavender-grey boxy robot, dark visor with two cyan eyes, orange
# antenna ball and orange chest panel, stiff walk.
# =====================================================================

ROBOT_HEAD = """
.........####...........
........#ppoO#..........
........#oooO#..........
.........#OO#...........
..........##............
..........#m#...........
..........#m#...........
...###############......
..#qqqqqqqqqqqqqqR#.....
.#qqRRRRRRRRRRRRRRR#....
.#qRR############RR#....
##qR#dmmmmmmmmmm#RR#....
#d#R#dd#ccc##cc##RR#....
#m#R#dd#ccc##cc##RR#....
#d#R#dd#ccc##cc##rR#....
##qR#dddddddddddd#r#....
.#qR##############r#....
.#qRRRRRRRRRRRRRrr#.....
..#rrrrrrrrrrrrrr#......
...##############.......
......#dmdmmd#..........
......########..........
"""

ROBOT_TORSO = """
..#################.....
.#qqqqqqqqqqqqqqqqR#....
.#qRRRRRRRRRRRRRRRR#....
.#qR#rRRRRRRRRRr#RR#....
.#qRRR##########RRR#....
.#qRRR#pppppppp#RRR#....
.#qRRR#poooooOO#RRR#....
.#qRRR#po#dd#OO#RRR#....
.#qRRR#poooooOO#RRR#....
.#qRRR#po#mm#OO#RRR#....
.#qRRR#oOOOOOOO#RRR#....
.#qRRR##########RRR#....
.#qRRRRRRRRRRRRRrrR#....
.#qR#rRRRRRRRRRr#rr#....
.#qRRRRRRRRRRRRRrrr#....
.#qRRRRRRRRRRRRrrrr#....
..#rrrrrrrrrrrrrrr#.....
...###############......
.....#dmmdmmmd#.........
.....#dddddddd#.........
......########..........
"""

ROBOT_BOOT_NEAR = """
..#######...
.#qqRRRRr#..
.#qRR####o#.
.#qR#ppooo#.
.#rR#ooooO#.
.#dd#ddddd#.
.##########.
"""

ROBOT_BOOT_FAR = """
..#######...
.#rrzzzzz#..
.#rzz####O#.
.#rz#ooOOO#.
.#zz#OOOO0#.
.#dd#ddddd#.
.##########.
"""

ROBOT_HAND_NEAR = """
.####.
#poO#.
#qRr#.
#q#r#.
#d#d#.
.#.#..
"""

ROBOT_HAND_FAR = """
.####.
#oO0#.
#rzz#.
#r#z#.
#d#d#.
.#.#..
"""


def robot(phase, moving=True):
    """48 x 70 px lavender-grey boxy companion robot with stiff walk."""
    canvas = PixelCanvas(48, 70)

    if not moving:
        dy = 0
        nl_dx, nl_lift = -4, 0
        fl_dx, fl_lift = 4, 0
        na_dx, fa_dx = -1, 1
    else:
        # Symmetrical stiff mechanical 8-frame walk; Frame 0 & 4 = Contact poses
        stiff_table = [
            # dy, nl_dx, nl_lift, fl_dx, fl_lift, na_dx, fa_dx
            (0,   6, 0, -6, 0, -6,  6),   # 0: Contact A (near leg fwd, far leg back)
            (1,   3, 0, -3, 2, -4,  4),   # 1: Down A
            (0,   0, 0,  0, 3,  0,  0),   # 2: Passing A
            (-1, -3, 0,  4, 2,  4, -4),   # 3: Push-off A
            (0,  -6, 0,  6, 0,  6, -6),   # 4: Contact B (far leg fwd, near leg back)
            (1,  -3, 2,  3, 0,  4, -4),   # 5: Down B
            (0,   0, 3,  0, 0,  0,  0),   # 6: Passing B
            (-1,  4, 2, -3, 0, -4,  4),   # 7: Push-off B
        ]
        dy, nl_dx, nl_lift, fl_dx, fl_lift, na_dx, fa_dx = stiff_table[phase]

    cx = 23
    hip_y = 44 + dy
    ground_y = 63  # boot height 7px -> 63 + 6 = 69 (bottom edge!)
    sh_y = 29 + dy

    def draw_robot_leg(hx, target_dx, lift, far=False):
        fx = cx + target_dx
        fy = ground_y - lift
        kx = (hx + fx) * 0.5 + (1.5 if lift > 0 else 0.4)
        ky = (hip_y + fy) * 0.5
        if far:
            c_hi, c_mid, c_sh = LAV, LAV_SH, LAV_DK
        else:
            c_hi, c_mid, c_sh = LAV_HI, LAV, LAV_SH
        canvas.draw_capsule(
            [(hx, hip_y), (kx, ky), (fx, fy + 1)],
            [2.6, 2.3, 2.2], c_hi, c_mid, c_sh, outline=True
        )
        canvas.put(kx - 1, ky, DARK)
        canvas.put(kx, ky, DARK)
        canvas.put(kx + 1, ky, DARK)
        boot = ROBOT_BOOT_FAR if far else ROBOT_BOOT_NEAR
        canvas.stamp(boot, int(round(fx - 4)), int(round(fy)))

    def draw_robot_arm(sx, dx, far=False):
        ex = sx + dx * 0.45 - 0.5
        ey = sh_y + 8
        hx = sx + dx
        hy = sh_y + 15 - abs(dx) * 0.25
        if far:
            c_hi, c_mid, c_sh = LAV, LAV_SH, LAV_DK
        else:
            c_hi, c_mid, c_sh = LAV_HI, LAV, LAV_SH
        canvas.draw_capsule(
            [(sx, sh_y), (ex, ey), (hx, hy)],
            [2.3, 2.0, 1.9], c_hi, c_mid, c_sh, outline=True
        )
        canvas.put(ex, ey, DARK)
        hand = ROBOT_HAND_FAR if far else ROBOT_HAND_NEAR
        canvas.stamp(hand, int(round(hx - 2)), int(round(hy)))

    # 1. Far arm
    draw_robot_arm(cx + 8, fa_dx, far=True)

    # 2. Far leg (hx near center so stride is symmetric!)
    draw_robot_leg(cx + 2, fl_dx, fl_lift, far=True)

    # 3. Near leg
    draw_robot_leg(cx - 2, nl_dx, nl_lift, far=False)

    # 4. Torso (~68px total height!)
    canvas.stamp(ROBOT_TORSO, cx - 10, 25 + dy)

    # 5. Head (antenna top at y=3 + dy)
    canvas.stamp(ROBOT_HEAD, cx - 11, 3 + dy)

    # 6. Near arm
    draw_robot_arm(cx - 8, na_dx, far=False)

    return canvas.image


# =====================================================================
# 4. ALIEN (web research) — 46 x 64 px
# Green skin, big head, large black almond eyes with a cyan glint,
# two antennae with orange tips, orange jumpsuit.
# =====================================================================

# Turned clearly 3/4 facing RIGHT (matching Edi's 3/4 angle!)
ALIEN_HEAD = """
....####..........####....
...#ppoO#........#ppoO#...
...#oooO#........#oooO#...
....##O#..........#O##....
......#G#........#g#......
.......#G#......#g#.......
........#G######g#........
......##kkGGGGGGGG##......
....##kkkGGGGGGGGGGG##....
...#kkkGGGGGGGGGGGGGGG#...
..#kkGGGGGGGGGGGGGGGGGG#..
..#kGGGGGGGGGGGGGGGGGGG#..
.#kkGGGGGGGGGGGGGGGGGGGG#.
.#kGGGG#####GGGGGG###GGG#.
.#kGGGG#ccc##GGGG##cc#GG#.
.#kGGGGG##cc#GGGG#cc##GG#.
.#gGGGGGG####GGGG####GGG#.
..#gGGGGGG##GGGGGG##GGG#..
..#gGGGGGGGGGGGGGGGGGGg#..
...#ggGGGGGGGGGGGGGGGg#...
....#ggGGGGGGGG#GGGGg#....
.....##ggGGGGGGGGgg##.....
.......###gggggg###.......
..........######..........
"""

ALIEN_TORSO = """
....########....
...#dmmwwmmd#...
..#ppppppppoo#..
.#ppooooooooOO#.
.#poooo#moooOO#.
.#poooo#moooOO#.
.#poooo#moooOO#.
.#poooo#moooOO#.
.#poooo#moooOO#.
.#ooooo#moooOO#.
.#ddddd#w#dddd#.
.#mmmmd###dmmm#.
.#oOOOOOOOOOOO#.
.#OOOOOOOOOOOO#.
..#OOOOOOOOOO#..
...##########...
"""

ALIEN_BOOT_NEAR = """
.#######.
#mmdddm#.
#mddddm#.
#oOOOOo#.
########.
"""

ALIEN_BOOT_FAR = """
.#######.
#dddddd#.
#dddddd#.
#OOOOO0#.
########.
"""

ALIEN_HAND_NEAR = """
.###.
#kGg#
#Gg#.
.##..
"""

ALIEN_HAND_FAR = """
.###.
#Gge#
#ge#.
.##..
"""


def alien(phase, moving=True):
    """46 x 64 px green alien in orange jumpsuit, 3/4 facing right."""
    canvas = PixelCanvas(46, 64)

    if not moving:
        dy = 0
        head_dx = 0
        nl_dx, nl_lift = -4, 0
        fl_dx, fl_lift = 4, 0
        na_dx, fa_dx = -1, 1
    else:
        walk_table = [
            # dy, head_dx, nl_dx, nl_lift, fl_dx, fl_lift, na_dx, fa_dx
            (0,   0,  6, 0, -6, 0, -6,  6),   # 0: Contact A
            (1,   0,  3, 0, -3, 2, -4,  4),   # 1: Down A
            (0,   0,  0, 0,  1, 4,  0,  0),   # 2: Passing A
            (-1,  1, -3, 0,  4, 2,  4, -4),   # 3: High A
            (0,   0, -6, 0,  6, 0,  6, -6),   # 4: Contact B
            (1,   0, -3, 2,  3, 0,  4, -4),   # 5: Down B
            (0,   0,  1, 4,  0, 0,  0,  0),   # 6: Passing B
            (-1,  1,  4, 2, -3, 0, -4,  4),   # 7: High B
        ]
        dy, head_dx, nl_dx, nl_lift, fl_dx, fl_lift, na_dx, fa_dx = walk_table[phase]

    cx = 22
    hip_y = 42 + dy
    ground_y = 59  # boot height 5px -> 59 + 4 = 63 (bottom edge!)
    sh_y = 30 + dy

    def draw_alien_leg(hx, target_dx, lift, far=False):
        fx = cx + target_dx
        fy = ground_y - lift
        kx = (hx + fx) * 0.5 + (2.0 if lift > 0 else 0.8)
        ky = (hip_y + fy) * 0.5 - lift * 0.2
        if far:
            c_hi, c_mid, c_sh = ORG, ORG_SH, ORG_DK
        else:
            c_hi, c_mid, c_sh = ORG_HI, ORG, ORG_SH
        canvas.draw_capsule(
            [(hx, hip_y), (kx, ky), (fx, fy + 1)],
            [2.1, 1.8, 1.7], c_hi, c_mid, c_sh, outline=True
        )
        boot = ALIEN_BOOT_FAR if far else ALIEN_BOOT_NEAR
        canvas.stamp(boot, int(round(fx - 3)), int(round(fy)))

    def draw_alien_arm(sx, dx, far=False):
        ex = sx + dx * 0.4 - 0.8
        ey = sh_y + 6.5
        hx = sx + dx
        hy = sh_y + 12.5 - abs(dx) * 0.2
        if far:
            c_hi, c_mid, c_sh = ORG, ORG_SH, ORG_DK
        else:
            c_hi, c_mid, c_sh = ORG_HI, ORG, ORG_SH
        canvas.draw_capsule(
            [(sx, sh_y), (ex, ey), (hx, hy)],
            [1.7, 1.5, 1.4], c_hi, c_mid, c_sh, outline=True
        )
        hand = ALIEN_HAND_FAR if far else ALIEN_HAND_NEAR
        canvas.stamp(hand, int(round(hx - 2)), int(round(hy - 1)))

    # 1. Far arm
    draw_alien_arm(cx + 6, fa_dx, far=True)

    # 2. Far leg (symmetric around cx)
    draw_alien_leg(cx + 1, fl_dx, fl_lift, far=True)

    # 3. Near leg
    draw_alien_leg(cx - 2, nl_dx, nl_lift, far=False)

    # 4. Jumpsuit Torso
    canvas.stamp(ALIEN_TORSO, cx - 8, 28 + dy)

    # 5. Big Alien Head (~61px total height!)
    canvas.stamp(ALIEN_HEAD, cx - 12 + head_dx, 4 + dy)

    # 6. Near arm
    draw_alien_arm(cx - 6, na_dx, far=False)

    return canvas.image


# =====================================================================
# 5. PERSON (generic helper) — 50 x 78 px
# Ordinary person, short dark hair, green jacket, dark trousers, orange
# sneakers like Edi's, relaxed arm swing. NO hoodie, NO laptop.
# =====================================================================

# Proportions matched directly to Edi (Head 19px, Torso 25px, Legs 25px, Shoes 8px = 77px!)
PERSON_HEAD = """
....###########....
..##hhmmmmddddd##..
.#hhhmmmmmddddddd#.
.#hhmmmmdddddddddd#
.#hmmmdd########dd#
.#mmdd##llllllss##.
.#md#s#lssssssssS#.
.#md#s#ss##sss##d#.
.#d#ls#s#WWss#WW##.
..##ls#s#W#ss#W###.
...#Ss#sssssssssS#.
....###ssssssssS#..
......#sssSssss#...
......#ssssssss#...
.......##ssss##....
........##ss##.....
.........#sS#......
.........####......
"""

PERSON_TORSO = """
....##############....
..##GGGg#wwww#ggGG##..
.#GGGGgg#WWww#ggggge#.
.#GGGggg#WWww#ggggge#.
.#GGgggg#WWww#ggggge#.
.#GGgggg#WWww#ggggge#.
.#GGgggg#WWww#ggggge#.
.#Gggggg#WWww#ggggge#.
.#Gggggg#WWww#ggggge#.
.#Gggggg#WWww#ggggge#.
.#Gggggg#WWwv#ggggge#.
.#Gggggg#Wwwv#ggggge#.
.#Gggggg#Wwwv#ggggge#.
.#Gggggg#Wwwv#ggggge#.
.#Gggg###Wwwv#ggggge#.
.#Gggg#g#Wwwv#ggggge#.
.#Gggg#g#Wwwv#ggggge#.
.#Gggggg#Wwwv#ggggge#.
.#Gggggg#Wwwv#ggggge#.
.#gggggg#wwvv#ggggge#.
.#eeeeee######eeeeee#.
.#dddddddddddddddddd#.
..##################..
"""

# Edi-style orange sneakers! (13x8 px)
PERSON_SHOE_NEAR = """
..#####......
.#pooO#......
.#poooWW##...
.#ooooWWoW#..
.#OOoooooWW#.
.#llwWWWWWW#.
.#lllllllll#.
..##########.
"""

PERSON_SHOE_FAR = """
..#####......
.#oOO0#......
.#oOOOvv##...
.#OOOOvvOv#..
.#00OOOOOvv#.
.#SSvwwwwvv#.
.#SSSSSSSSS#.
..##########.
"""

PERSON_HAND_NEAR = """
.####.
#llsS#
#lssS#
.#SS#.
..##..
"""

PERSON_HAND_FAR = """
.####.
#ssSS#
#sSSS#
.#SS#.
..##..
"""


def person(phase, moving=True):
    """50 x 78 px ordinary friendly helper with green jacket & orange sneakers."""
    canvas = PixelCanvas(50, 78)

    if not moving:
        dy = 0
        nl_dx, nl_lift = -6, 0
        fl_dx, fl_lift = 6, 0
        na_dx, fa_dx = -1, 2
    else:
        walk_table = [
            # dy, nl_dx, nl_lift, fl_dx, fl_lift, na_dx, fa_dx
            (0,   7, 0, -7, 0, -7,  7),   # 0: Contact A
            (1,   4, 0, -4, 2, -4,  4),   # 1: Down A
            (0,   0, 0,  1, 4,  0,  0),   # 2: Passing A
            (-1, -4, 0,  5, 2,  4, -4),   # 3: High A
            (0,  -7, 0,  7, 0,  7, -7),   # 4: Contact B
            (1,  -4, 2,  4, 0,  4, -4),   # 5: Down B
            (0,   1, 4,  0, 0,  0,  0),   # 6: Passing B
            (-1,  5, 2, -4, 0, -4,  4),   # 7: High B
        ]
        dy, nl_dx, nl_lift, fl_dx, fl_lift, na_dx, fa_dx = walk_table[phase]

    cx = 23
    hip_y = 43 + dy
    ground_y = 70  # shoe height 8px -> 70 + 7 = 77 (bottom edge!)
    sh_y = 22 + dy

    def draw_person_leg(hx, target_dx, lift, far=False):
        fx = cx + target_dx
        fy = ground_y - lift
        kx = (hx + fx) * 0.5 + (3.0 if lift > 0 else 1.2)
        ky = (hip_y + fy) * 0.5 - lift * 0.25
        if far:
            c_hi, c_mid, c_sh = MID, DARK, DARK
        else:
            c_hi, c_mid, c_sh = LIGHT_G, MID, DARK
        canvas.draw_capsule(
            [(hx, hip_y), (kx, ky), (fx, fy + 2)],
            [3.2, 2.7, 2.4], c_hi, c_mid, c_sh, outline=True
        )
        shoe = PERSON_SHOE_FAR if far else PERSON_SHOE_NEAR
        canvas.stamp(shoe, int(round(fx - 4)), int(round(fy)))

    def draw_person_arm(sx, dx, far=False):
        ex = sx + dx * 0.45 - 1.2
        ey = sh_y + 10
        hx = sx + dx
        hy = sh_y + 20 - abs(dx) * 0.22
        if far:
            c_hi, c_mid, c_sh = GRN_SH, GRN_DK, GRN_DK
        else:
            c_hi, c_mid, c_sh = GRN, GRN_SH, GRN_DK
        canvas.draw_capsule(
            [(sx, sh_y), (ex, ey), (hx, hy)],
            [2.7, 2.3, 2.1], c_hi, c_mid, c_sh, outline=True,
            sock_t=0.82, sock_colors=(MID, DARK, DARK)
        )
        hand = PERSON_HAND_FAR if far else PERSON_HAND_NEAR
        canvas.stamp(hand, int(round(hx - 2)), int(round(hy - 1)))

    # 1. Far arm
    draw_person_arm(cx + 7, fa_dx, far=True)

    # 2. Far leg
    draw_person_leg(cx + 2, fl_dx, fl_lift, far=True)

    # 3. Near leg
    draw_person_leg(cx - 2, nl_dx, nl_lift, far=False)

    # 4. Green Jacket Torso (y=20..42, 23px tall)
    canvas.stamp(PERSON_TORSO, cx - 11, 20 + dy)

    # 5. Short-haired Head (y=2..19, 18px tall -> total height 76px!)
    canvas.stamp(PERSON_HEAD, cx - 9, 2 + dy)

    # 6. Near arm
    draw_person_arm(cx - 7, na_dx, far=False)

    return canvas.image


# =====================================================================
# 6. DINOSAUR (long tasks) — 92 x 64 px
# Friendly green dinosaur with orange back spikes, paper-white belly,
# swaying tail.
# =====================================================================

# Tail seamlessly overlaps body (open right side merges cleanly into green body!)
DINO_TAIL_MID = """
.........................###......
........................#poO#.....
................###....#pooo#.....
...............#poO#..##kkkk......
........##....#pooo###kkkGGG......
.......#pO#..##kkkGGGGGGGGGG......
...####poO###kkGGGGGGGGGGGGG......
..#kkGGGGGGGGGGGGGGGGGGGGGGG......
.#kGGGGGGGGGGGGGGGGGGGGGGGGG......
.#gGGGGGGGGGGGGGGGGGGGGGGggg......
..##gggGGGGGGGGGGGGGGGgggggg......
....####gggggggggggggggggggg......
........######gggggggggggggg......
..............##############......
"""

DINO_TAIL_UP = """
.........................###......
................###.....#poO#.....
...............#poO#...#pooo#.....
.......##.....#pooo#..##kkkk......
......#pO#...##kkkG###kkkGGG......
..####poO####kkGGGGGGGGGGGGG......
.#kkGGGGGGGGGGGGGGGGGGGGGGGG......
.#kGGGGGGGGGGGGGGGGGGGGGGGGG......
..#gGGGGGGGGGGGGGGGGGGGGgggg......
...###ggggGGGGGGGGGGGggggggg......
......#####ggggggggggggggggg......
...........######ggggggggggg......
.................###########......
"""

DINO_TAIL_DOWN = """
.........................###......
........................#poO#.....
.......................#pooo#.....
................###...##kkkk......
...............#poO###kkkGGG......
........##....#poooGGGGGGGGG......
.......#pO#..##kkGGGGGGGGGGG......
...####poO###kGGGGGGGGGGGGGG......
..#kkGGGGGGGGGGGGGGGGGGGGGGG......
.#kGGGGGGGGGGGGGGGGGGGGGGggg......
.#gGGGGGGGGGGGGGGGGGGggggggg......
..###ggggggggggggggggggggggg......
.....########ggggggggggggggg......
.............###############......
"""

# Unified seamless Neck + Head + Torso + Spikes + Belly (ZERO floating gaps!)
DINO_CORE = """
..............................................##############..........
............................................##kkkkkGGGGGGGGG##........
...........................................#kkkGGGGGGGGGGGGGGG##......
..........................................#kkGGGGGGGGGGGGGGGGGGG#.....
........................................###kGGGGGG###GGGGGGGGGGGG#....
.......................................#po##GGGG##W#W#GGGGGGGGGGGG#...
......................................#pooo#GGGG#WW##GGGGGGGGGGG#G#...
.......................................##oo#GGGG#WW###GGGGGGGGGGGGG#..
........................................#kk#GGGG#####GGGGGGGGGGGGGGG#.
.......................................#kkG#GGGGGGGGGGGGGGGGGGGGGGGG#.
......................................#p#kGGGGGGGGGGGGGGGGGGGGGGGGGG#.
.....................................#po#kGGGGGGGGGGGGGGGGGG#########.
....................................#poO#GGGGGGGGGGGGGGGGG##ggggggg#..
.....................................###kGGGGGGGGGGGGGGGgg#########...
......................................#kGGGGGGGGGGGGGGggW#............
.....................................#kkGGGGGGGGGGGGggWWw#............
....................................#p#GGGGGGGGGGGGgWWwww#............
...................................#po#GGGGGGGGGGGgWWwwww#............
.................###..............#poO#GGGGGGGGGGgWWwwwwv#............
................#poO#..............###kGGGGGGGGGgWWwwwwv#.............
.........###...#pooo#...............#kGGGGGGGGGgWWwwwwv#..............
........#poO#..#pooo#..............#kGGGGGGGGGgWWwwwwv#...............
..###..#pooo#.##kkkk###...........#kkGGGGGGGGgWWwwwwv#................
.#poO#.#pooo##kkkGGGGGG###......##kkGGGGGGGGgWWwwwwv#.................
.#pooo##kkkGGGGGGGGGGGGGGG######kkkGGGGGGGGgWWwwwwv#..................
..#kkkGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGgWWwwwwv#...................
..kkkGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGgWWwwwwwv#...................
..kkGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGWWwwwwwwwv#...................
..kGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGWWwwwwwwwv#...................
..GGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGWWwwwwwwwwv#...................
..GGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGWWwwwwwwwwwv#...................
..gGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGWWwwwwwwwwwvv#...................
..gGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGWWwwwwvwwwwwvv#...................
..ggGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGGWWwwwwwwwwwwwvv#...................
...#ggGGGGGGGGGGGGGGGGGGGGGGGGGGGGWwwwwwwwwwwwwvv#....................
....#gggGGGGGGGGGGGGGGGGGGGGGGGGGWWwwwwwwwwwwwvvv#....................
.....#ggggGGGGGGGGGGGGGGGGGGGGGGWwwwwvwwwwwwwvvv#.....................
......##gggggggggggggggggggggggWwwwwwwwwwwwwvv##......................
........###gggggggggggggggggggWwwwwwwwwvvv####........................
...........###################vvvvvvvvv###............................
..............................#########...............................
"""

DINO_ARM_NEAR = """
.###.....
#kGG##...
#GGGGGG#.
.#ggG#W#.
..###W#..
"""

DINO_ARM_FAR = """
.###.....
#Ggg##...
#gggggg#.
.#eeg#w#.
..###w#..
"""

DINO_FOOT_NEAR = """
..########....
.#kGGGGGGg##..
.#GGGGGGGGgW#.
.#gGGGGGGg#W#.
.#gggggg#W##..
.###########..
"""

DINO_FOOT_FAR = """
..########....
.#Ggggggge##..
.#ggggggggeW#.
.#egggggge#w#.
.#eeeeee#w##..
.###########..
"""


# =====================================================================
# 6. DINOSAUR (long tasks) — 92 x 64 px, ridisegnato: corpo tondo, collo curvo,
# pancia chiara morbida, cosce robuste e coda che si assottiglia.
# =====================================================================
import numpy as _np
from PIL import ImageDraw as _ImageDraw

_DINO_W, _DINO_H, _DINO_GROUND = 92, 64, 63


def _dino_mask(painter):
    image = Image.new("L", (_DINO_W, _DINO_H), 0)
    painter(_ImageDraw.Draw(image))
    return _np.array(image) > 0


def _dino_layer(mask, base, high, shade, outline=True):
    """Riempie la forma con luce dall'alto, ombra in basso e contorno di 1 px."""
    pixels = _np.zeros((_DINO_H, _DINO_W, 4), _np.uint8)
    pixels[mask] = base
    up = _np.zeros_like(mask)
    up[1:] = mask[:-1]
    down = _np.zeros_like(mask)
    down[:-1] = mask[1:]
    pixels[mask & ~up] = high
    lower = mask & ~_np.roll(down, -1, axis=0) & down
    pixels[mask & ~down] = shade
    pixels[lower] = shade
    if outline:
        grown = mask.copy()
        grown[1:] |= mask[:-1]
        grown[:-1] |= mask[1:]
        grown[:, 1:] |= mask[:, :-1]
        grown[:, :-1] |= mask[:, 1:]
        pixels[grown & ~mask] = OUTLINE
    return Image.fromarray(pixels, "RGBA")


def _dino_leg(draw, hip_x, hip_y, foot_x, lift):
    foot_y = _DINO_GROUND - 3 - lift
    draw.ellipse([hip_x - 7, hip_y - 8, hip_x + 7, hip_y + 8], fill=255)
    knee_x = (hip_x + foot_x) / 2 + 2
    draw.line([(hip_x, hip_y + 4), (knee_x, hip_y + 10), (foot_x, foot_y)], fill=255, width=7, joint="curve")
    draw.rounded_rectangle([foot_x - 5, foot_y - 1, foot_x + 6, foot_y + 3], radius=1, fill=255)


def dinosaur(phase, moving=True):
    """92 x 64 px friendly green dinosaur with orange back spikes & swaying tail."""
    steps = [(0, 7, 0, -7, 0), (1, 4, 0, -4, 2), (0, 0, 0, 1, 4), (-1, -4, 0, 5, 2),
             (0, -7, 0, 7, 0), (1, -4, 2, 4, 0), (0, 1, 4, 0, 0), (-1, 5, 2, -4, 0)]
    dy, near_dx, near_lift, far_dx, far_lift = steps[phase] if moving else (0, -4, 0, 4, 0)
    sway = (0, 1, 2, 1, 0, -1, -2, -1)[phase] if moving else 0
    hip_x, hip_y = 40, 43 + dy

    def body(draw):
        draw.ellipse([22, 25 + dy, 64, 50 + dy], fill=255)
        draw.polygon([(27, 29 + dy), (14, 34 + dy + sway // 2), (4, 40 + dy + sway), (2, 42 + dy + sway),
                      (6, 44 + dy + sway), (16, 45 + dy + sway // 2), (28, 47 + dy)], fill=255)
        draw.polygon([(52, 29 + dy), (60, 18 + dy), (66, 11 + dy), (75, 12 + dy), (71, 22 + dy),
                      (66, 33 + dy), (62, 40 + dy)], fill=255)
        draw.rounded_rectangle([63, 4 + dy, 86, 18 + dy], radius=6, fill=255)
        draw.rounded_rectangle([74, 9 + dy, 89, 19 + dy], radius=4, fill=255)

    body_mask = _dino_mask(body)
    belly_mask = body_mask & _dino_mask(lambda d: d.ellipse([46, 22 + dy, 80, 58 + dy], fill=255)) \
        & _dino_mask(lambda d: d.polygon([(40, 64), (56, 26 + dy), (68, 20 + dy), (92, 20 + dy), (92, 64)], fill=255))
    belly_mask[:16 + dy] = False

    canvas = Image.new("RGBA", (_DINO_W, _DINO_H))
    far = _dino_mask(lambda d: _dino_leg(d, hip_x + 6, hip_y, hip_x + 8 + far_dx, far_lift))
    canvas.alpha_composite(_dino_layer(far, GRN_SH, GRN, GRN_DK))
    canvas.alpha_composite(_dino_layer(body_mask, GRN, GRN_HI, GRN_SH))
    canvas.alpha_composite(_dino_layer(belly_mask, WHT, WHT_HI, WHT_SH, outline=False))
    draw = _ImageDraw.Draw(canvas)
    for index, x in enumerate((10, 18, 26, 34, 42, 50, 56)):
        top = {10: 37, 18: 32, 26: 27, 34: 24, 42: 23, 50: 24, 56: 21}[x] + dy
        top += (sway if x < 24 else 0) // 2
        size = 2 if x in (10, 56) else 3
        draw.polygon([(x - size, top + 2), (x, top - size), (x + size, top + 2)], fill=ORG, outline=OUTLINE)
        draw.point((x, top - size + 1), fill=ORG_HI)
    for x, y in ((62, 16), (65, 10)):
        draw.polygon([(x - 2, y + 2 + dy), (x - 3, y - 1 + dy), (x + 1, y + dy)], fill=ORG, outline=OUTLINE)
    draw.rectangle([72, 8 + dy, 75, 11 + dy], fill=WHT_HI, outline=OUTLINE)
    draw.rectangle([74, 9 + dy, 75, 10 + dy], fill=OUTLINE)
    draw.line([(78, 16 + dy), (88, 16 + dy)], fill=GRN_DK)
    draw.point((86, 12 + dy), fill=GRN_DK)
    draw.point((85, 13 + dy), fill=(255, 150, 120, 255))
    canvas.alpha_composite(_dino_layer(
        _dino_mask(lambda d: _dino_leg(d, hip_x, hip_y, hip_x + 2 + near_dx, near_lift)), GRN, GRN_HI, GRN_SH))
    arm = _dino_mask(lambda d: d.line([(64, 33 + dy), (69, 36 + dy), (71, 34 + dy)], fill=255, width=3))
    canvas.alpha_composite(_dino_layer(arm, GRN, GRN_HI, GRN_SH))
    return canvas


SPECIES = {
    "bird": bird,
    "robot": robot,
    "alien": alien,
    "person": person,
    "dinosaur": dinosaur,
    "animal": animal,
}


def build_sheet(builder):
    frames = [builder(phase, moving=True) for phase in range(FRAME_COUNT)]
    sheet = Image.new("RGBA", (frames[0].width * FRAME_COUNT, frames[0].height), (0, 0, 0, 0))
    for i, frame in enumerate(frames):
        sheet.paste(frame, (i * frame.width, 0))
    return sheet


def main():
    names = sys.argv[1:] or list(SPECIES)
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name in names:
        walk = build_sheet(SPECIES[name])
        stand = SPECIES[name](0, moving=False)
        walk.save(OUTPUT / f"cast-{name}-walk.png")
        stand.save(OUTPUT / f"cast-{name}-stand.png")
        print(name, "stand:", stand.size, "walk:", walk.size)


if __name__ == "__main__":
    main()
